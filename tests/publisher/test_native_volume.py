from dataclasses import replace
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from fastapi.testclient import TestClient

from execution import native_volume, native_volume_archive, sandbox
from execution.runtime_data import RestoreInput
from publisher.api import create_app
from publisher.config import Settings
from publisher.login_contract import ISSUER
from publisher.store import PREVIEW_SCOPE, PREVIEW_DATA_SCOPE, NATIVE_VOLUME_DRIVER


class VolumeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.settings = Settings(self.root/'controller', personal_previews=True,
                                 personal_production=True, legacy_vm_accounting=True)
        self.store = create_app(self.settings).state.store
        with self.store.connection() as db:
            self.project = self.store.enroll_cli_identity(db, ISSUER, 'volume-canary')
            self.other = self.store.enroll_cli_identity(db, ISSUER, 'volume-other')
            self.account = db.execute('SELECT account_id FROM projects WHERE id=?',(self.project,)).fetchone()[0]
        self.base = '/v1/projects/'+self.project

    def client(self, scopes, *, selection=None):
        if selection is None:
            selection = (self.project,)
        settings = replace(self.settings, native_volume_projects=selection)
        with self.store.connection() as db:
            token = self.store.mint_token(db, {'account_id':self.account,'id':None}, name='native-volume-test',
                scopes=scopes, project_ids=[self.project], expires=9999999999)['token']
        client = TestClient(create_app(settings), headers={'Authorization':'Bearer '+token})
        self.addCleanup(client.close)
        return client

    def test_volume_permissions_stage_and_retained_release_delete(self):
        preview = self.client([PREVIEW_SCOPE, PREVIEW_DATA_SCOPE])
        deploy = self.client([PREVIEW_SCOPE])
        disabled = self.client([PREVIEW_SCOPE, PREVIEW_DATA_SCOPE], selection=False)
        create = self.base+'/volumes'
        self.assertEqual(422, disabled.post(create,json={'stage':'preview'}).status_code)
        self.assertEqual(403, deploy.post(create,json={'stage':'preview'}).status_code)
        self.assertEqual(404, preview.post(create,json={'stage':'production'}).status_code)
        response = preview.post(create,json={'stage':'preview'})
        self.assertEqual(202, response.status_code, response.text)
        rid = response.json()['id']
        self.assertEqual(409, preview.post(create,json={'stage':'preview'}).status_code)
        with self.store.connection() as db:
            db.execute("UPDATE data_resources SET state='ready' WHERE id=?", (rid,))
            db.execute("UPDATE jobs SET state='completed' WHERE resource_id=?", (rid,))
            self.assertEqual(NATIVE_VOLUME_DRIVER, db.execute("SELECT runtime_driver FROM data_resources WHERE id=?", (rid,)).fetchone()[0])
            self.assertEqual(0, db.execute('SELECT count(*) FROM legacy_vm_reservations').fetchone()[0])
        self.assertEqual({'scope':'dedicated volume','gib':1}, preview.get('/v1/data/'+rid).json()['disk_limit'])
        prod = self.client(['deployments:write','storage:write'])
        self.assertEqual(409, prod.post(self.base+'/deployments',
                         json={'runtime':'image','target':'production','volume_id':rid}).status_code)
        valid = deploy.post(self.base+'/deployments',json={'runtime':'image','target':'preview','volume_id':rid})
        self.assertEqual(201, valid.status_code, valid.text)
        self.assertEqual('gvisor', valid.json()['runtime_driver'])
        with self.store.connection() as db:
            env = db.execute('SELECT environment FROM deployments WHERE id=?',(valid.json()['id'],)).fetchone()[0]
        self.assertEqual('/data', self.store.unseal(env)['PAAS_DATA_DIR'])
        self.assertEqual(409, preview.delete('/v1/data/'+rid+'?destroy_data=true').status_code)

    def test_all_personal_projects_can_create_volumes_without_an_allowlist(self):
        native_volume.permitted({'native_volume_projects': True}, self.other)
        for selected in (False, [self.other]):
            with self.assertRaisesRegex(ValueError, 'not enabled'):
                native_volume.permitted({'native_volume_projects': selected}, self.project)

        client = self.client([PREVIEW_SCOPE, PREVIEW_DATA_SCOPE], selection=True)
        caps = client.get(self.base+'/capabilities').json()['persistent_volume']
        self.assertTrue(caps['enabled'])
        self.assertTrue(caps['authorized'])
        self.assertTrue(caps['production_enabled'])
        response = client.post(self.base+'/volumes',json={'stage':'preview'})
        self.assertEqual(202, response.status_code, response.text)
        rid = response.json()['id']
        with self.store.connection() as db:
            db.execute("UPDATE data_resources SET state='ready' WHERE id=?", (rid,))
        response = client.post(self.base+'/deployments',json={'runtime':'image','target':'preview','volume_id':rid})
        self.assertEqual(201, response.status_code, response.text)
        self.assertEqual('gvisor', response.json()['runtime_driver'])

    def test_container_has_one_fixed_writable_mount_and_read_only_root(self):
        connection = Mock()
        connection.getresponse.return_value = Mock(status=201)
        storage = native_volume.VolumeStorage(self.root,'c'*24,self.account,self.project,'preview')
        with patch.object(sandbox,'DockerSocket',return_value=connection):
            sandbox.create('test','sha256:test',3000,23000,256,.1,{}, {}, volume=storage)
        config = json.loads(connection.request.call_args.args[2])['HostConfig']
        self.assertTrue(config['ReadonlyRootfs'])
        self.assertEqual([{'Type':'bind','Source':str(storage.data),'Target':'/data','ReadOnly':False,
                           'BindOptions':{'NonRecursive':True,'Propagation':'rprivate'}}],config['Mounts'])

    def test_parking_removes_the_old_container_not_its_image_or_volume(self):
        receipt = self.root/'writer.json'
        holder = ('c'*24,receipt,{'wake':True,'wake_ready':True},{'Id':'old-container','State':{'Running':True}})
        with patch.object(sandbox,'docker') as command, patch.object(sandbox.sandbox_wake,'configure') as configure:
            native_volume.park(self.root,{},holder)
        self.assertFalse(json.loads(receipt.read_text())['wake_ready'])
        configure.assert_called_once()
        self.assertEqual([('stop','--time','5','old-container'),('rm','-f','old-container')],
                         [call.args for call in command.call_args_list])

    def test_snapshot_archives_only_regular_owned_files(self):
        source = self.root/'files'
        source.mkdir()
        (source/'uploads').mkdir()
        (source/'uploads/photo').write_bytes(b'image')
        output = io.BytesIO()
        native_volume_archive.archive_files(source,'volumes/test',output)
        with zipfile.ZipFile(output) as archive:
            self.assertEqual(['volumes/test/','volumes/test/uploads/','volumes/test/uploads/photo'],archive.namelist())
            self.assertEqual(b'image',archive.read('volumes/test/uploads/photo'))
        (source/'outside').symlink_to(self.root/'controller/master.key')
        with self.assertRaisesRegex(ValueError,'link or special'):
            native_volume_archive.archive_files(source,'volumes/test',io.BytesIO())

    def test_failed_snapshot_unpauses_only_the_writer_it_paused(self):
        storage = native_volume.VolumeStorage(self.root,'c'*24,self.account,self.project,'preview')
        storage.directory.mkdir(parents=True)
        container = {'Id':'writer', 'State':{'StartedAt':'time-1','Paused':False,'Running':True}}
        holder = ('d'*24, None, {}, container)
        request = {'operation':'e'*24}

        def lifecycle(action, name):
            self.assertEqual('writer',name)
            container['State']['Paused'] = action == 'pause'

        with (patch.object(native_volume_archive,'volume',return_value=storage),
              patch.object(native_volume,'attached',return_value=holder),
              patch.object(sandbox,'docker',side_effect=lifecycle) as calls,
              patch.object(native_volume_archive,'archive_files',side_effect=OSError('snapshot stopped'))):
            with self.assertRaisesRegex(OSError,'snapshot stopped'):
                native_volume_archive.dump(self.root,{},request,io.BytesIO())
        self.assertEqual([('pause','writer'),('unpause','writer')],[call.args for call in calls.call_args_list])
        self.assertFalse((storage.directory/'snapshot.json').exists())

    def test_aborting_a_failed_switch_does_not_park_the_other_writer(self):
        rid, candidate, old, operation = ('c'*24, 'd'*24, 'e'*24, 'f'*24)
        records = self.root/'sandboxes'
        records.mkdir()
        (records/(candidate+'.json')).write_text(json.dumps({
            'account_id':self.account, 'project_id':self.project, 'volume_id':rid,
            'volume_stage':'preview', 'volume_previous':old, 'volume_switch':operation,
        }))
        body = {'account_id':self.account,'project_id':self.project,'action':'volume-abort','volume_switch':operation}
        with (patch.object(native_volume,'binding'),
              patch.object(native_volume,'attached',return_value=(old,None,{},{})),
              patch.object(native_volume,'park') as park):
            result = sandbox.operation(self.root,{},candidate,body,Mock())
            self.assertEqual({'previous':old},result)
            park.assert_not_called()

    def test_restore_rejects_path_escape_before_writing(self):
        stage = self.root/'stage'
        stage.mkdir()
        record = json.dumps({'name':'../escape','directory':False,'size':1}).encode()
        wire = struct.pack('!I',len(record))+record+b'x'+b'\0'*4
        with self.assertRaisesRegex(ValueError,'Unsafe volume path'):
            native_volume_archive.restore_entries(RestoreInput(io.BytesIO(wire),len(wire)),stage)
        self.assertEqual([],list(stage.iterdir()))
        self.assertFalse((self.root/'escape').exists())
