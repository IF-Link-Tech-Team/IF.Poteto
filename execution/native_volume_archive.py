"""Portable file snapshots of a quiesced, bounded application volume."""
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import signal
import stat
import struct
import sys
import zipfile

from execution import native_volume, sandbox
from execution.database_storage import atomic_json
from execution.native_database import checked
from execution.runtime_data import RestoreInput, export_copy

LIMIT = 1024**3
MAX_ENTRIES = 20000


def volume(root, config, request):
    return native_volume.binding(root, config, request['resource_id'], request['account_id'],
                                 request['project_id'], request['stage'])


def relative(name):
    path = PurePosixPath(name)
    if (not name or len(name) > 240 or path.is_absolute() or path.as_posix() != name
            or name == '.' or '..' in path.parts or '\\' in name or any(ord(c) < 32 for c in name)):
        raise ValueError('Unsafe volume path')
    return path


def archive_files(base, prefix, output):
    remaining, count = [LIMIT], 0
    with zipfile.ZipFile(output, 'w', strict_timestamps=False) as archive:
        archive.writestr(prefix+'/', b'')
        def fail(error):
            raise error
        for folder, directories, files, descriptor in os.fwalk(base, follow_symlinks=False, onerror=fail):
            # Use the directory fd from fwalk, not a tenant-controlled symlink.
            parent = Path(folder).relative_to(base)
            for name in sorted(directories + files):
                entry = relative((parent/name).as_posix()).as_posix()
                count += 1
                if count > MAX_ENTRIES:
                    raise ValueError('Volume snapshot entry limit exceeded')
                info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    archive.writestr(prefix+'/'+entry+'/', b'')
                elif stat.S_ISREG(info.st_mode):
                    with os.fdopen(os.open(name, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK, dir_fd=descriptor), 'rb') as source:
                        observed = os.fstat(source.fileno())
                        if not stat.S_ISREG(observed.st_mode) or observed.st_ino != info.st_ino or observed.st_dev != info.st_dev:
                            raise ValueError('Volume entry changed during snapshot')
                        member = zipfile.ZipInfo(prefix+'/'+entry)
                        member.create_system = 3
                        member.external_attr = (stat.S_IFREG | (0o700 if info.st_mode & stat.S_IXUSR else 0o600)) << 16
                        with archive.open(member, 'w', force_zip64=True) as target:
                            export_copy(source, target, remaining)
                else:
                    raise ValueError('Volume contains a link or special file; snapshot refused')


def finish(root, config, request):
    value = volume(root, config, request)
    marker = value.directory / 'snapshot.json'
    if not marker.exists():
        return
    record = json.loads(marker.read_text())
    if record['operation'] != checked(request['operation']):
        raise ValueError('Another volume snapshot still owns the writer pause')
    holder = native_volume.attached(root, value)
    if holder:
        container = holder[3]
        if container['Id'] == record['container'] and container['State']['StartedAt'] == record['started'] and container['State']['Paused']:
            sandbox.docker('unpause', container['Id'])
    marker.unlink()


def dump(root, config, request, output):
    value = volume(root, config, request)
    marker = value.directory / 'snapshot.json'
    finish(root, config, request)
    holder = native_volume.attached(root, value)
    try:
        if holder:
            container = holder[3]
            # Do not snapshot an already paused container we do not own.
            if not container['State']['Running'] or container['State']['Paused']:
                raise ValueError('Wake the volume writer before snapshotting, or remove its release')
            atomic_json(marker, {'operation':checked(request['operation']),'container':container['Id'],
                                 'started':container['State']['StartedAt']})
            sandbox.docker('pause', container['Id'])
            if not native_volume.attached(root, value)[3]['State']['Paused']:
                raise ValueError('The volume writer did not pause')
        archive_files(value.data, 'volumes/'+value.owner['resource_id'], output)
        if holder:
            current = native_volume.attached(root, value)
            if not current or current[3]['Id'] != container['Id'] or not current[3]['State']['Paused']:
                raise ValueError('Volume writer changed during snapshot')
    finally:
        if marker.exists():
            finish(root, config, request)


def restore_entries(incoming, stage):
    count = 0
    while length := struct.unpack('!I', incoming.read(4))[0]:
        count += 1
        if count > MAX_ENTRIES or length > 2048:
            raise ValueError('Volume restore entry limit exceeded')
        entry = json.loads(incoming.read(length))
        target = stage.joinpath(*relative(entry['name']).parts)
        size = entry['size']
        if type(size) is not int or size < 0 or type(entry['directory']) is not bool:
            raise ValueError('Invalid volume restore entry')
        if entry['directory']:
            if size:
                raise ValueError('Invalid volume directory size')
            target.mkdir(mode=0o700)
        else:
            with target.open('xb') as output:
                incoming.copy(output, size)
            target.chmod(0o700 if entry.get('executable') else 0o600)
        os.chown(target, 10001, 10001)
    incoming.finish()


def restore(root, config, request, source):
    value = volume(root, config, request)
    operation = checked(request['operation'])
    if value.definition_record().get('import_id') != operation or native_volume.attached(root, value):
        raise ValueError('Restore requires a new unattached volume owned by this import')
    incoming = RestoreInput(source, request['size'])
    marker = value.directory / 'restore.json'
    stage = value.mountpoint / ('restore-'+operation)
    if marker.exists():
        record = json.loads(marker.read_text())
        if record['operation'] != operation:
            raise ValueError('Volume restore is owned by another operation')
        if value.data.stat().st_ino == record['inode']:
            incoming.copy(None, incoming.remaining)
            incoming.finish()
            return {'restored': True}
        if not stage.is_dir() or stage.stat().st_ino != record['inode']:
            raise ValueError('Prepared restore directory is missing')
        incoming.copy(None, incoming.remaining)
        incoming.finish()
    else:
        if any(value.data.iterdir()):
            raise ValueError('Restore requires an empty volume')
        if stage.exists():
            shutil.rmtree(stage)
        stage.mkdir(mode=0o700)
        restore_entries(incoming, stage)
        os.chown(stage, 10001, 10001)
        atomic_json(marker, {'operation':operation,'inode':stage.stat().st_ino})
    # Replace the original empty directory atomically on the same filesystem.
    stage.replace(value.data)
    return {'restored': True}


def main():
    from execution.host import ROOT
    action = sys.argv[1]
    config = json.loads((ROOT/'config.json').read_text())
    def interrupted(*_):
        raise InterruptedError('Volume archive supervisor stopped')
    signal.signal(signal.SIGTERM, interrupted)
    if action in {'finish-dump', 'finish-restore'}:
        request = dict(zip(('account_id','project_id','resource_id','operation'), map(checked, sys.argv[2:6])))
        request['stage'] = sys.argv[6]
        if action == 'finish-dump':
            finish(ROOT, config, request)
        return
    request = json.loads(sys.stdin.buffer.readline(8192))
    if action == 'dump':
        dump(ROOT, config, request, sys.stdout.buffer)
    elif action == 'restore':
        print(json.dumps(restore(ROOT, config, request, sys.stdin.buffer)))
    else:
        raise SystemExit('Unsupported volume archive operation')


if __name__ == '__main__':
    main()
