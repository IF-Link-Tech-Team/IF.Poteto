"""Hard-bounded project volumes for the personal sandbox lane."""
import json
import os
from pathlib import Path

from execution.database_storage import DatabaseStorage, atomic_json
from execution.native_database import checked

SIZE_MIB = 1024


class VolumeStorage(DatabaseStorage):
    namespace = 'native-volumes'
    provisioning_files = ('volume.json',)

    def __init__(self, root, resource, account, project, stage):
        super().__init__(root, resource, account, project, limit_mib=SIZE_MIB)
        if stage not in {'preview', 'production'}:
            raise ValueError('Invalid volume stage')
        self.owner['stage'] = stage
        self.definition = self.directory / 'volume.json'
        self.data = self.mountpoint / 'files'

    def definition_record(self):
        if self.directory.is_symlink() or self.definition.is_symlink():
            raise ValueError('Volume paths must not be links')
        record = json.loads(self.definition.read_text())
        if any(record.get(key) != value for key, value in self.owner.items()):
            raise ValueError('Volume ownership or stage does not match')
        return record

    def ensure(self, *, admit, import_id=None):
        if import_id is not None:
            checked(import_id)
        if not self.definition.exists():
            if self.directory.is_symlink() or self.directory.exists() and any(self.directory.iterdir()):
                raise ValueError('Refusing to adopt an unowned volume directory')
            admit(SIZE_MIB * 1024**2)
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            atomic_json(self.definition, self.owner | {'import_id': import_id, 'phase': 'creating'})
        else:
            definition = self.definition_record()
            if definition.get('import_id') != import_id:
                raise ValueError('Volume creation operation does not match')
            if not self.image.exists():
                if definition['phase'] != 'creating':
                    raise ValueError('Volume filesystem is missing; restore the volume instead')
                admit(SIZE_MIB * 1024**2)
        # The shared storage provider will not create an empty filesystem if a
        # prepared receipt exists but its image was lost.
        definition = self.definition_record()
        self.prepare()
        if definition['phase'] == 'creating':
            # UID 10001 is not an operator; provision its workspace before binding.
            self.data.mkdir(mode=0o700, exist_ok=True)
            os.chown(self.data, 10001, 10001)
            atomic_json(self.definition, definition | {'phase': 'ready'})
        return {'ready': True, 'driver': 'native-volume', 'storage_bytes': self.owner['bytes']}


def permitted(config, project):
    allowed = config.get('native_volume_projects', [])
    if allowed is not True and (not isinstance(allowed, list) or project not in allowed):
        raise ValueError('Persistent volumes are not enabled for this project')


def binding(root, config, resource, account, project, stage):
    permitted(config, project)
    volume = VolumeStorage(root, resource, account, project, stage)
    if volume.definition_record()['phase'] != 'ready':
        raise ValueError('Persistent volume is not ready')
    record = volume.record()
    volume.validate_image(record)
    if not volume.mounted(record):
        raise ValueError('Persistent volume is not mounted; recover its existing filesystem')
    if volume.data.is_symlink() or not volume.data.is_dir():
        raise ValueError('Persistent volume data directory is missing')
    return volume


def records(root):
    for path in (Path(root) / VolumeStorage.namespace).glob('*/volume.json'):
        data = json.loads(path.read_text())
        yield VolumeStorage(root, checked(path.parent.name), data['account_id'], data['project_id'], data['stage'])


def attached(root, volume):
    """There can be only one Docker container with the volume, even asleep."""
    from execution import sandbox
    rid = volume.owner['resource_id']
    containers = sandbox.docker('ps', '-aq', '--filter', 'label=poteto.sandbox.volume='+rid).split()
    if len(containers) > 1:
        raise ValueError('Persistent volume has multiple containers; operator recovery required')
    if not containers:
        return None
    container = json.loads(sandbox.docker('container', 'inspect', containers[0]))[0]
    release = checked(container['Config']['Labels'].get('poteto.sandbox.release'))
    sandbox.owned(container['Config']['Labels'], sandbox.labels(release, volume.owner['account_id'],
                  volume.owner['project_id']) | {'poteto.sandbox.volume': rid})
    receipt_path = Path(root) / 'sandboxes' / (release + '.json')
    receipt = json.loads(receipt_path.read_text())
    if (receipt.get('volume_id'), receipt.get('account_id'), receipt.get('project_id'),
            receipt.get('volume_stage')) != (rid, volume.owner['account_id'], volume.owner['project_id'],
                                             volume.owner['stage']):
        raise ValueError('Persistent volume holder does not match its receipt')
    matches = [m for m in container['Mounts'] if m.get('Destination') == '/data']
    if len(matches) != 1 or matches[0].get('Source') != str(volume.data) or not matches[0].get('RW'):
        raise ValueError('Persistent volume holder does not own the expected mount')
    return release, receipt_path, receipt, container


def park(root, config, holder):
    from execution import sandbox, sandbox_wake
    _, path, receipt, container = holder
    if receipt.get('wake'):
        receipt['wake_ready'] = False
        sandbox.save(path, receipt)
        sandbox_wake.configure(root, config, sandbox.docker)
    # A stale wake request can race with stop, but cannot start a removed
    # container. Never create a second writable container before rm succeeds.
    if container['State']['Running']:
        sandbox.docker('stop', '--time', '5', container['Id'], timeout=20)
    sandbox.docker('rm', '-f', container['Id'], timeout=30)


def operation(root, config, resource_id, body, *, admit):
    volume = VolumeStorage(root, resource_id, body.get('account_id'), body.get('project_id'), body.get('stage'))
    action = body.get('action')
    if action == 'ensure':
        permitted(config, volume.owner['project_id'])
        return volume.ensure(admit=admit, import_id=body.get('import_id'))
    if action == 'delete':
        if not volume.directory.exists():
            return {'deleted': True}
        volume.definition_record()
        if any(json.loads(p.read_text()).get('volume_id') == resource_id for p in (Path(root)/'sandboxes').glob('*.json')):
            raise ValueError('Remove all attached or retained releases before deleting the volume')
        if attached(root, volume):
            raise ValueError('Volume is still attached')
        if volume.metadata.exists():
            volume.destroy()
        elif volume.image.exists() or volume.mountpoint.exists():
            raise ValueError('Persistent volume has no filesystem ownership receipt')
        for name in ('restore.json', 'snapshot.json'):
            (volume.directory/name).unlink(missing_ok=True)
        volume.definition.unlink()
        volume.directory.rmdir()
        return {'deleted': True}
    raise ValueError('Unsupported native volume operation')


def recover(root):
    for volume in records(root):
        if volume.definition_record()['phase'] == 'ready':
            volume.validate_image(volume.record())
            volume.prepare()


if __name__ == '__main__':
    from execution.host import ROOT
    recover(ROOT)
