"""Trusted Dokploy adapter. User archives never supply Compose or Docker options."""
import http.client
import ipaddress
import json
import shutil
import socket
import ssl
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path
from publisher.config import valid_domain
from publisher.container_logs import capture
from publisher import static_artifacts
from publisher.store import ARTIFACT_DRIVER, SANDBOX_DRIVER, Problem


class BackendError(RuntimeError):
    pass


class OriginHTTPSConnection(http.client.HTTPSConnection):
    """Connect to a fixed origin while verifying the application hostname."""

    def __init__(self, host, address, context, *, port=443, timeout=8):
        super().__init__(host, port=port, timeout=timeout, context=context)
        self.address = address
        self.origin_context = context

    def connect(self):
        raw = socket.create_connection((self.address, self.port), self.timeout, self.source_address)
        try:
            self.sock = self.origin_context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class Dokploy:
    def __init__(self, config, settings):
        self.config = config
        self.settings = settings
        self.store = None
        self.releases = Path(config.get("releases", "/var/lib/paas-publisher/releases"))
        self.releases.mkdir(exist_ok=True, parents=True, mode=0o755)

    def api(self, name, data=None, query=None):
        url = self.config["url"].rstrip("/") + "/api/" + name
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"x-api-key": self.config["api_key"], "Content-Type": "application/json"}
        request = urllib.request.Request(url, None if data is None else json.dumps(data).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
                return json.loads(body) if body else None
        except Exception as error:
            # Never copy upstream bodies, which may include environment secrets, into logs.
            raise BackendError(f"Dokploy {name} failed ({type(error).__name__})") from None

    @staticmethod
    def docker(*args, timeout=60):
        result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
        if result.returncode:
            raise BackendError(f"Docker {args[0]} failed")
        return result.stdout

    def target(self, deployment_id):
        if self.store is None:
            return None
        with self.store.connection() as db:
            row = db.execute('SELECT * FROM execution_targets WHERE deployment_id=?', (deployment_id,)).fetchone()
        return dict(row) if row else None

    def execution_client(self):
        from publisher.executor import ExecutionClient
        return ExecutionClient(json.loads(Path('/etc/paas-publisher/executor.json').read_text()))

    def find_container(self, deployment_id):
        target = self.target(deployment_id)
        if target:
            return self.execution_client().action(target['account_id'], deployment_id, 'inspect')['container']
        ids = self.docker("ps", "-aq", "--filter", "label=paas.publisher.release=" + deployment_id).split()
        if not ids:
            return None
        if len(ids) != 1:
            raise BackendError("Release has an unexpected number of containers")
        return json.loads(self.docker("inspect", ids[0]))[0]

    def runtime_logs(self, deployment):
        if deployment.get('runtime_driver') == ARTIFACT_DRIVER:
            return 'Static artifact release: no application process or runtime logs.'
        if deployment.get('runtime_driver') == SANDBOX_DRIVER:
            return self.sandbox_action(deployment, 'logs')['log']
        target=self.target(deployment['id'])
        if target:
            return self.execution_client().action(target['account_id'],deployment['id'],'logs')['log']
        current=self.find_container(deployment['id'])
        if not current:raise BackendError('Release container not found')
        try:return capture(current['Id'])
        except RuntimeError:raise BackendError('Runtime log collection failed') from None

    def prepare_static(self, deployment, source):
        config = json.loads(deployment["config"])
        output = (source / config["output_directory"]).resolve()
        if not output.is_relative_to(source.resolve()) or not (output / "index.html").is_file():
            raise BackendError("Static output_directory must contain index.html")
        directory = self.releases / deployment["id"]
        directory.mkdir(exist_ok=True, mode=0o755)
        nginx = directory / "nginx.conf"
        nginx.write_text(Path(__file__).with_name('static-nginx.conf').read_text())
        nginx.chmod(0o644)
        return {"image": "nginx:1.28-alpine", "user": "101:101", "read_only": True,
                "healthcheck": {"test": ["CMD", "wget", "-q", "-O", "/dev/null", "-T", "2", "http://127.0.0.1:8080/"],
                                "interval": "2s", "timeout": "3s", "start_period": "2s", "retries": 30},
                "volumes": [{"type": "bind", "source": str(output), "target": "/usr/share/nginx/html", "read_only": True},
                            {"type": "bind", "source": str(nginx), "target": "/etc/nginx/nginx.conf", "read_only": True}]}, 8080

    def render(self, deployment, service, port):
        release_id = deployment["id"]
        router = "pub-" + release_id
        config = json.loads(deployment["config"])
        host = self.hostname(deployment)
        labels = {"paas.publisher.release": release_id, "paas.publisher.project": deployment["project_id"],
                  'paas.publisher.resource':'','paas.publisher.kind':'application','paas.publisher.migration':'',
                  "traefik.enable": "true", "traefik.docker.network": "dokploy-network",
                  f"traefik.http.routers.{router}.rule": f"Host(`{host}`)",
                  f"traefik.http.routers.{router}.entrypoints": "web",
                  f"traefik.http.routers.{router}.middlewares": router,
                  f"traefik.http.middlewares.{router}.headers.customresponseheaders.X-Paas-Deployment": release_id,
                  f"traefik.http.services.{router}.loadbalancer.server.port": str(port)}
        if self.target(release_id):
            labels |= {'traefik.enable': 'false', 'paas.publisher.host': host, 'paas.publisher.port': str(port),
                       'sablier.enable': str(config['sleep']).lower(), 'sablier.group': router}
        if config["sleep"]:
            labels |= {"sablier.enable": "true", "sablier.group": router, "traefik.docker.allownonrunning": "true"}
        service |= {"restart": "unless-stopped", "mem_limit": f"{config['memory_mb']}m", "cpus": config["cpus"],
                    "pids_limit": 128, "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
                    "tmpfs": ["/tmp:rw,noexec,nosuid,size=67108864"], "networks": ["edge"], "labels": labels,
                    "logging": {"driver": "json-file", "options": {"max-size": "5m", "max-file": "2"}}}
        return {"services": {"app": service}, "networks": {"edge": {"external": True, "name": "dokploy-network"}}}

    def create_release(self, deployment, definition):
        target = self.target(deployment['id'])
        return self.create_compose('pub-' + deployment['id'], definition, target['server_id'] if target else None)

    def hostname(self, deployment, production=False):
        return self.settings.hostname(deployment['project_id'],None if production else deployment['id'],
                                      domain=deployment['app_domain'])

    def create_compose(self, name, definition, server_id=None):
        # Look up the stable name before creation, including recovery after a process crash.
        candidates = self.api("project.one", query={"projectId": self.config["project_id"]})
        composes = []
        for env in candidates.get("environments", []):
            composes.extend(env.get("compose", []))
        existing = next((c for c in composes if c.get("name") == name), None)
        if existing:
            compose_id = existing["composeId"]
        else:
            parameters = {"name": name, "appName": name, "environmentId": self.config["environment_id"], "composeType": "docker-compose"}
            if server_id:
                parameters['serverId'] = server_id
            created = self.api("compose.create", parameters)
            compose_id = created["composeId"]
        parameters = {"composeId": compose_id, "sourceType": "raw", "composeFile": json.dumps(definition)}
        if server_id:
            parameters['serverId'] = server_id
        self.api("compose.update", parameters)
        if server_id:
            effective = self.api('compose.one', query={'composeId': compose_id})
            if effective.get('serverId') != server_id:
                raise BackendError('Dokploy did not retain the isolated deployment target')
        return compose_id

    def deploy(self, deployment, compose_id):
        if not self.find_container(deployment["id"]):
            self.start_compose(compose_id, 'Publisher release ' + deployment['id'])

    def start_compose(self, compose_id, title):
        operations = self.api('deployment.allByCompose', query={'composeId':compose_id})
        if any(row.get('status') in {'running','queued'} for row in operations):
            return
        if any(row.get('status') not in {'done','error'} for row in operations):
            raise BackendError('Dokploy operation state is unknown; reconcile it before submitting another deployment')
        self.api('compose.deploy', {'composeId':compose_id,'title':title})

    def reconcile_release(self, deployment):
        self.deploy(deployment, deployment['backend_id'])

    def publish_artifact(self, deployment, archive, check, *, log=None, restored=None):
        config = json.loads(deployment['config'])
        if config.get('build_command'):
            self.stage_built_artifact(deployment, config, archive, log, check, restored)
        else:
            static_artifacts.stage(self.settings, deployment, archive, check)
        check()
        self.write_route(deployment, static_artifacts.UPSTREAM)

    def stage_built_artifact(self, deployment, config, source, log, check, restored):
        release_id, project = deployment['id'], deployment['project_id']
        cache = static_artifacts.built_archive(self.settings, release_id)
        account_id = self.account(deployment)
        cached = cache.is_file()
        pending = cache.with_suffix(".next")
        try:
            archive = cache if cached else pending
            if not cached:
                if restored is None and self.config.get('execution_enabled') is not True:
                    raise BackendError('Connect the isolated source builder or upload prebuilt static files')
                if static_artifacts.path_for(self.settings, release_id).exists():
                    raise BackendError('The built archive is missing for the existing static release')
                needed = self.settings.unpack_limit + static_artifacts.BUILT_LIMIT + 1024**3
                if shutil.disk_usage(self.settings.root).free < needed:
                    raise BackendError('Not enough disk space to publish the built static files')
                cache.parent.mkdir(mode=0o700, exist_ok=True)
                pending.unlink(missing_ok=True)
                if restored is not None:
                    shutil.copyfile(restored, pending)
                else:
                    result = self.build_output(deployment, config, source, account_id, log, check, static=True)
                    with pending.open('xb') as output:
                        size = self.execution_client().stream_export(
                            'GET', '/v1/builds/' + release_id + '/static', output,
                            static_artifacts.BUILT_LIMIT, check,
                            headers={'X-Paas-Account': account_id, 'X-Paas-Project': project})
                    if size != result['artifact_bytes']:
                        raise BackendError('Built static archive does not match the executor receipt')
                pending.chmod(0o600)
            size = archive.stat().st_size
            if not 0 < size <= static_artifacts.BUILT_LIMIT:
                raise BackendError('Built static archive exceeds its compressed size limit')

            def retain(stats):
                try:
                    self.store.reserve_built_artifact(release_id, size + stats['unpacked_bytes'])
                except Problem as error:
                    raise BackendError(error.message) from None
                if not cached:
                    pending.replace(cache)

            static_artifacts.stage(self.settings, deployment, archive, check, built=True, before_publish=retain)
        finally:
            pending.unlink(missing_ok=True)
        if restored is None and deployment.get('backend_id') != ARTIFACT_DRIVER:
            self.cleanup_build(account_id, release_id)

    def account(self, deployment):
        with self.store.connection() as db:
            return db.execute('SELECT account_id FROM projects WHERE id=?', (deployment['project_id'],)).fetchone()[0]

    def sandbox_action(self, deployment, action, **fields):
        return self.execution_client().sandbox(deployment['id'], self.account(deployment),
                                               deployment['project_id'], action, **fields)

    def publish_sandbox(self, deployment, archive, log, check, *, before_migrate=None, skip_migration=False, imported=None,
                        volume_switch=None):
        config = json.loads(deployment['config'])
        personal = deployment.get('preview_mode') == 'isolated'
        if not self.settings.sandbox_enabled(deployment['project_id'], config, personal=personal,
                                             restored=bool(imported and imported.get('image_path') is not None)):
            raise BackendError('This project is no longer enabled for sandbox previews')
        self.build_output(deployment, config, archive, self.account(deployment), log, check,
                          native_only=config['runtime'] != 'image' and not self.settings.platform_build_enabled(config, personal=personal) and not imported,
                          imported=imported)
        if config.get('migration_command') and not skip_migration:
            from publisher.data_backend import DataBackend
            if before_migrate:
                before_migrate()
            DataBackend(self).migrate(deployment,self.account(deployment),check,log)
        check()
        self.start_sandbox(deployment, volume_switch=volume_switch)
        check()
        log('Started the ' + config['target'] + ' in gVisor; no tenant runtime VM')

    def start_sandbox(self, deployment, *, volume_switch=None):
        config = json.loads(deployment['config'])
        personal = deployment.get('preview_mode') == 'isolated'
        port = config['port']
        wake = {'sleep': True, 'hostname': self.hostname(deployment), 'health_check': config['health_check']} if config['sleep'] else {}
        if personal:
            wake['personal_preview'] = True
        if config.get('outbound_network') == 'web':
            wake['outbound_network'] = 'web'
        if config.get('database_id'):
            wake['database_id'] = config['database_id']
        if config.get('volume_id'):
            wake |= {'volume_id':config['volume_id'],'volume_stage':config['target'],'volume_switch':volume_switch}
        record = self.sandbox_action(deployment, 'start', port=port, memory_mb=config['memory_mb'],
                                     cpus=config['cpus'], environment=self.runtime_environment(deployment, port), **wake)
        self.forward_route(deployment, record)

    def recover_volume_writer(self, deployment, operation):
        previous = self.sandbox_action(deployment, 'volume-abort', volume_switch=operation)['previous']
        if not previous:
            return
        with self.store.connection() as db:
            row = db.execute("""SELECT d.*,p.app_domain,p.preview_mode FROM deployments d JOIN projects p ON p.id=d.project_id
                WHERE d.id=? AND d.project_id=? AND d.state='ready'""", (previous, deployment['project_id'])).fetchone()
        if not row:
            raise BackendError('Previous volume writer is unavailable; restore it before retrying')
        self.start_sandbox(dict(row), volume_switch=operation)

    def health(self, deployment, timeout=120, check=None):
        deadline = time.monotonic() + timeout
        path = json.loads(deployment["config"])["health_check"]
        host = self.hostname(deployment)
        routed = deployment.get('runtime_driver') in {ARTIFACT_DRIVER, SANDBOX_DRIVER}
        last_status = None
        while time.monotonic() < deadline:
            if check:
                check()
            container = None if routed else self.find_container(deployment["id"])
            target = None if routed else self.target(deployment['id'])
            if container and not container["State"]["Running"]:
                if target:
                    self.execution_client().action(target['account_id'], deployment['id'], 'start')
                else:
                    self.docker("start", container["Id"])
            if routed or (container and container["State"]["Running"]):
                if target:
                    self.execution_client().action(target['account_id'], deployment['id'], 'reconcile')
                connection = http.client.HTTPConnection("127.0.0.1", 80, timeout=5)
                try:
                    from publisher.preview_protection import probe_headers
                    connection.request("GET", path, headers={"Host": host}|probe_headers(self,deployment,path))
                    response = connection.getresponse()
                    last_status = response.status
                    if 200 <= response.status < 300 and (
                            not routed or response.getheader('X-Paas-Deployment') == deployment['id']):
                        return True if routed else container
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    connection.close()
            time.sleep(2)
        raise BackendError(f"Release failed its HTTP health check (last status: {last_status}); production traffic was not changed")

    def promote(self, deployment):
        if deployment.get('runtime_driver') == SANDBOX_DRIVER and not (
                deployment.get('preview_mode') == 'isolated' and self.settings.personal_production):
            raise BackendError('Sandbox previews cannot receive production traffic')
        if self.target(deployment['id']):
            return self.promote_remote(deployment)
        self.health(deployment)
        project_id = deployment["project_id"]
        # Keep the immutable release and its Sablier wake handling.
        document = {"http": {"routers": {"publisher-" + project_id: {
            "rule": f"Host(`{self.hostname(deployment,production=True)}`)", "entryPoints": ["web"],
            "service": "publisher-" + project_id}},
            "services": {"publisher-" + project_id: {"loadBalancer": {"passHostHeader": True,
            "servers": [{"url": "http://127.0.0.1:80"}]}}},
            "middlewares": {}}}
        # Override the upstream Host with the preview host, avoiding a recursive production route.
        preview = self.hostname(deployment)
        document["http"]["middlewares"]["publisher-host-" + project_id] = {"headers": {"customRequestHeaders": {"Host": preview}, "customResponseHeaders": {"X-Paas-Deployment": deployment["id"]}}}
        from publisher.preview_protection import enabled
        if deployment.get('runtime_driver') == ARTIFACT_DRIVER and enabled(self,project_id):
            document['http']['services']['publisher-'+project_id]['loadBalancer']['servers'] = [{'url':static_artifacts.UPSTREAM}]
        if deployment.get('runtime_driver') == SANDBOX_DRIVER:
            target = self.sandbox_action(deployment, 'inspect')
            if type(target.get('http_port')) is not int:
                raise BackendError('Upgrade the executor before routing sandbox production traffic')
            document['http']['services']['publisher-' + project_id]['loadBalancer']['servers'] = [
                {'url':'http://10.201.0.2:' + str(target['http_port'])}]
            headers = {'X-Forwarded-Proto':'https', 'X-Forwarded-Host':self.hostname(deployment, production=True)}
            if json.loads(deployment['config'])['sleep']:
                headers['Host'] = preview
            document['http']['middlewares']['publisher-host-' + project_id]['headers']['customRequestHeaders'] = headers
        document["http"]["routers"]["publisher-" + project_id]["middlewares"] = ["publisher-host-" + project_id]
        # Traefik runs in Docker: its own port 80 is the internal loopback listener.
        live = Path(self.config.get("routes", "/etc/dokploy/traefik/dynamic")) / ("publisher-" + project_id + ".yml")
        pending = live.with_suffix(".next")
        previous = live.read_bytes() if live.exists() else None
        pending.write_text(json.dumps(document))
        pending.replace(live)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                connection = http.client.HTTPConnection("127.0.0.1", 80, timeout=5)
                try:
                    connection.request("GET", json.loads(deployment["config"])["health_check"], headers={"Host": self.hostname(deployment,production=True)})
                    response = connection.getresponse()
                    if 200 <= response.status < 300 and response.getheader("X-Paas-Deployment") == deployment["id"]:
                        self.public_health(deployment, production=True)
                        return
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    connection.close()
                time.sleep(1)
            raise BackendError("Production route did not become healthy; previous route restored")
        except BaseException:
            if previous is None:
                live.unlink(missing_ok=True)
            else:
                pending.write_bytes(previous)
                pending.replace(live)
            raise

    def public_health(self, deployment, production=False, check=None):
        host = self.hostname(deployment,production)
        # Readiness was checked against the app internally. Prove ingress binding separately:
        # the shared edge handles /healthz itself, so an application health path is not a routing probe.
        ingress = self.config.get("ingress_probe", "public")
        if ingress not in {"public", "private", "origin"}:
            raise BackendError("ingress_probe must be public, private or origin")
        headers = {"User-Agent": "OVH-PaaS-Publisher/0.1"}
        if ingress == "private":
            headers["Host"] = host
        context = None
        if ingress == "origin":
            try:
                address = str(ipaddress.ip_address(self.config["origin_probe_address"]))
                ca = Path(self.config["origin_probe_ca"])
                if not ca.is_absolute():
                    raise ValueError("The origin CA path must be absolute")
                context = ssl.create_default_context(cafile=str(ca))
                domain = self.config.get("origin_probe_domain")
                if domain is not None:
                    if not valid_domain(domain):
                        raise ValueError("Invalid origin probe domain")
                    host = self.settings.hostname(deployment['project_id'],
                        None if production else deployment['id'], domain=domain)
            except (KeyError, TypeError, ValueError, OSError):
                raise BackendError("Origin ingress requires an IP address, readable absolute CA file and valid optional domain") from None
        path = "/__paas_route_probe__"
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline:
            if check:
                check()
            connection = (http.client.HTTPConnection("127.0.0.1", 80, timeout=8) if ingress == "private"
                          else OriginHTTPSConnection(host, address, context) if ingress == "origin"
                          else http.client.HTTPSConnection(host, timeout=8))
            try:
                from publisher.preview_protection import probe_headers
                extra=probe_headers(self,deployment,path) if not production else {}
                connection.request("GET", path, headers=headers|extra)
                response = connection.getresponse()
                if 200 <= response.status < 500 and response.getheader("X-Paas-Deployment") == deployment["id"]:
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                connection.close()
            time.sleep(3)
        if ingress == "private":
            raise BackendError("Private ingress is not ready; inspect the local route and deployment binding")
        if ingress == "origin":
            raise BackendError("Origin HTTPS endpoint is not ready; inspect origin route synchronization and TLS")
        raise BackendError("Public HTTPS endpoint is not ready; inspect domain and edge connector")

    def refresh_wake(self):
        subprocess.run(["/usr/bin/python3", self.config.get("wake_script", "/opt/paas/scripts/configure-wakeup.py")], check=True, capture_output=True, timeout=30)

    def remove(self, deployment):
        if deployment.get('runtime_driver') == ARTIFACT_DRIVER:
            self.remove_preview_route(deployment['id'])
            if (json.loads(deployment['config']).get('build_command')
                    and deployment.get('backend_id') != ARTIFACT_DRIVER
                    and self.config.get('execution_enabled') is True):
                self.cleanup_build(self.account(deployment), deployment['id'])
            static_artifacts.remove(self.settings, deployment['id'])
            return
        if deployment.get('runtime_driver') == SANDBOX_DRIVER:
            self.withdraw_sandbox_route(deployment)
            self.sandbox_action(deployment, 'delete')
            client, account_id = self.execution_client(), self.account(deployment)
            client.build_operation(account_id, deployment['id'], 'cancel')
            client.build_operation(account_id, deployment['id'], 'delete')
            return
        target = self.target(deployment['id'])
        if target:
            self.execution_client().build_operation(target['account_id'], deployment['id'], 'cancel')
            # Preserve receipts for image-declared anonymous volumes before
            # Dokploy removes the container; managed /data is never included.
            self.find_container(deployment['id'])
        # Reconcile by the stable name as a crash may precede saving backend_id.
        project = self.api('project.one', query={'projectId': self.config['project_id']})
        candidates = [c for env in project.get('environments', []) for c in env.get('compose', [])
                      if c.get('name') == 'pub-' + deployment['id']]
        for candidate in candidates:
            self.api('compose.delete', {'composeId': candidate['composeId']})
        deadline = time.monotonic() + 120
        while self.find_container(deployment['id']):
            if time.monotonic() > deadline:
                raise BackendError('Deleted release still owns a runtime container; cleanup will need retrying')
            time.sleep(2)
        target = self.target(deployment['id'])
        if target:
            client = self.execution_client()
            client.action(target['account_id'], deployment['id'], 'cleanup')
            client.build_operation(target['account_id'], deployment['id'], 'delete')
        elif json.loads(deployment['config'])['sleep']:
            self.refresh_wake()
        self.remove_preview_route(deployment['id'])
        directory = self.releases / deployment['id']
        if directory.exists():
            shutil.rmtree(directory)

    def cancel(self, deployment):
        self.remove(deployment)

    def cleanup_build(self, account_id, release_id):
        client = self.execution_client()
        client.build_operation(account_id, release_id, 'cancel')
        client.build_operation(account_id, release_id, 'delete')

    def remove_preview_route(self, deployment_id):
        path = Path(self.config.get('routes', '/etc/dokploy/traefik/dynamic')) / ('publisher-preview-' + deployment_id + '.yml')
        path.unlink(missing_ok=True)
        path.with_suffix('.next').unlink(missing_ok=True)

    def withdraw_sandbox_route(self, deployment, timeout=20):
        self.remove_preview_route(deployment['id'])
        deadline = time.monotonic() + timeout
        # Confirm Traefik consumed the removal before the executor can reuse
        # this release's private port for another tenant.
        while time.monotonic() < deadline:
            conn = http.client.HTTPConnection('127.0.0.1', 80, timeout=3)
            try:
                conn.request('GET', '/__paas_route_probe__', headers={'Host': self.hostname(deployment)})
                response = conn.getresponse()
                if response.status == 404 and response.getheader('X-Paas-Deployment') != deployment['id']:
                    return
            except (OSError, http.client.HTTPException):
                pass
            finally:
                conn.close()
            time.sleep(.5)
        raise BackendError('Sandbox route is still active; the private port was retained for safe cleanup')

    def remove_project_route(self, project_id):
        path=Path(self.config.get('routes','/etc/dokploy/traefik/dynamic'))/('publisher-'+project_id+'.yml')
        path.unlink(missing_ok=True);path.with_suffix('.next').unlink(missing_ok=True)

    def forward_route(self, deployment, target, production=False):
        return self.write_route(deployment, f"http://10.201.0.2:{target['http_port']}", production,
                                bind_release=deployment.get('runtime_driver') == SANDBOX_DRIVER)

    def write_route(self, deployment, url, production=False, *, bind_release=False):
        project_id, deployment_id = deployment['project_id'], deployment['id']
        host = self.hostname(deployment,production)
        key = 'publisher-' + (project_id if production else 'preview-' + deployment_id)
        document = {'http': {'routers': {key: {'rule': f'Host(`{host}`)', 'entryPoints': ['web'], 'service': key, 'middlewares': [key]}},
                    'services': {key: {'loadBalancer': {'servers': [{'url': url}]}}},
                    'middlewares': {key: {'headers': {'customRequestHeaders': {'X-Forwarded-Proto': 'https', 'X-Forwarded-Host': host}}}}}}
        if bind_release:
            document['http']['middlewares'][key]['headers']['customResponseHeaders'] = {'X-Paas-Deployment': deployment_id}
        if not production:
            from publisher.preview_protection import decorate
            decorate(self,deployment,document)
        path = Path(self.config.get('routes', '/etc/dokploy/traefik/dynamic')) / (key + '.yml')
        previous = path.read_bytes() if path.exists() else None
        pending = path.with_suffix('.next'); pending.write_text(json.dumps(document)); pending.replace(path)
        return path, previous

    def protect_project(self, project_id, check):
        from publisher.preview_protection import decorate, enabled
        with self.store.connection() as db:
            project=db.execute("SELECT * FROM projects WHERE id=? AND state='active'",(project_id,)).fetchone()
            if project is None:raise BackendError('Protection project is no longer active')
            releases=[dict(r) for r in db.execute('SELECT d.*,p.app_domain,p.preview_mode FROM deployments d JOIN projects p ON p.id=d.project_id WHERE d.project_id=?',(project_id,))]
        protected=enabled(self,project_id)
        current=next((r for r in releases if r['id']==project['current_deployment']),None)
        root=Path(self.config.get('routes','/etc/dokploy/traefik/dynamic'))
        production=root/('publisher-'+project_id+'.yml')
        # Keep a public static production alias out of the private preview gate.
        if protected and current and current['runtime_driver']==ARTIFACT_DRIVER and production.exists():
            document=json.loads(production.read_text())
            document['http']['services']['publisher-'+project_id]['loadBalancer']['servers']=[{'url':static_artifacts.UPSTREAM}]
            pending=production.with_suffix('.next');pending.write_text(json.dumps(document));pending.replace(production)
        changed=[]
        for release in releases:
            check()
            path=root/('publisher-preview-'+release['id']+'.yml')
            if not path.exists():continue
            document=decorate(self,release,json.loads(path.read_text()))
            pending=path.with_suffix('.next');pending.write_text(json.dumps(document));pending.replace(path)
            changed.append(release)
        for release in changed:
            deadline=time.monotonic()+30
            while time.monotonic()<deadline:
                check()
                connection=http.client.HTTPConnection('127.0.0.1',80,timeout=5)
                try:
                    connection.request('GET','/__paas_route_probe__',headers={'Host':self.hostname(release)})
                    response=connection.getresponse()
                    if protected:
                        ready=response.status==401 and response.getheader('X-Poteto-Protection')=='enabled'
                    else:
                        ready=(200<=response.status<500 and response.getheader('X-Paas-Deployment')==release['id']
                               and response.getheader('X-Poteto-Protection') is None)
                    if ready:break
                except (OSError,http.client.HTTPException):pass
                finally:connection.close()
                time.sleep(.5)
            else:raise BackendError('Preview protection is not yet active at the gateway; retry its job')

    def promote_remote(self, deployment):
        self.health(deployment)
        target = self.target(deployment['id'])
        client = self.execution_client()
        previous = client.action(target['account_id'], deployment['id'], 'promote', project_id=deployment['project_id'])['previous']
        path, old = self.forward_route(deployment,target,production=True)
        try:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                connection = http.client.HTTPConnection('127.0.0.1', 80, timeout=5)
                try:
                    connection.request('GET', json.loads(deployment['config'])['health_check'], headers={'Host': self.hostname(deployment,production=True)})
                    response = connection.getresponse()
                    if 200 <= response.status < 300 and response.getheader('X-Paas-Deployment') == deployment['id']:
                        self.public_health(deployment, production=True)
                        return
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    connection.close()
                time.sleep(1)
            raise BackendError('Isolated production route failed readiness validation')
        except BaseException:
            if old is None: path.unlink(missing_ok=True)
            else:
                pending = path.with_suffix('.next'); pending.write_bytes(old); pending.replace(path)
            client.action(target['account_id'], deployment['id'], 'restore_alias', project_id=deployment['project_id'], target_release=previous)
            raise

    def build_output(self, deployment, config, archive, account_id, log, check, *, imported=None, native_only=False, static=False):
        from publisher.executor import BuildOutput
        client = self.execution_client()
        if check:
            check()
        try:
            status = client.build_status(deployment['id'])
        except Exception as error:
            # Only a confirmed absent resource permits submission; observation errors never restart a live build.
            from publisher.executor import ExecutionFailure
            if not isinstance(error, ExecutionFailure) or getattr(error, 'status', None) != 404:
                raise
            build = {k:config[k] for k in ['runtime','build_command','start_command','output_directory','dockerfile'] if k in config}
            if imported and imported.get('image_path') is not None:
                build={'runtime':'image-import','image_reference':imported['reference']};archive=imported['image_path']
            if config.get('outbound_network') == 'web':
                build['outbound_network'] = 'web'
            platform_build = self.settings.platform_build_enabled(config, personal=deployment.get('preview_mode') == 'isolated') and not (imported and imported.get('image_path') is not None)
            if platform_build:
                build['platform_build'] = True
            elif native_only:
                build['require_native'] = True
            if static:
                build['output_kind'] = 'static'
            if deployment.get('preview_mode') == 'isolated':
                build['personal_preview'] = True
            status = client.start_build(deployment['id'], build | {'account_id': account_id, 'project_id': deployment['project_id']}, archive)
        if native_only and status.get('driver') != 'native':
            raise BackendError('Sandbox preview requires a trusted native build')
        prebuilt = config['runtime'] == 'image' and not (imported and imported['image_path'] is not None)
        if prebuilt:
            if status.get('driver') != 'prebuilt':
                raise BackendError('Executor does not support the requested prebuilt image path')
            log('Importing prebuilt image: ' + deployment['id'])
        else:
            driver = 'Platform CI' if status.get('driver') == 'remote' else ('Native Docker' if status.get('driver') == 'native' else 'Isolated VM')
            log(driver + ' build job: ' + deployment['id'])
        output = BuildOutput(client, deployment['id'], log)
        deadline = time.monotonic() + 1250
        while status['state'] in {'queued', 'running'}:
            if check:
                check()
            if time.monotonic() >= deadline:
                raise BackendError('Build observation deadline exceeded; existing supervised job must be reconciled')
            if status.get('log_chunks') is True:
                output.read()
            time.sleep(2)
            status = client.build_status(deployment['id'])
        if status.get('log_chunks') is True:
            output.read(final=True)
        else:
            for line in client.build_logs(deployment['id']).splitlines():
                log(line)
        if status['state'] != 'succeeded':
            raise BackendError(status.get('error', 'Isolated build failed'))
        if static and (status.get('driver') not in {'vm', 'remote'} or status.get('output_kind') != 'static'):
            raise BackendError('Isolated builder did not return static files')
        if config['runtime'] == 'image' or status.get('driver') == 'remote' and not static:
            from publisher.image_contract import ARCHIVE_LIMIT
            size = status.get('image_bytes')
            if ((prebuilt and status.get('driver') != 'prebuilt') or status.get('image') != 'paas-release:' + deployment['id']
                    or type(size) is not int or not 0 < size <= ARCHIVE_LIMIT):
                raise BackendError('Invalid prebuilt image receipt')
            try:
                self.store.reserve_built_artifact(deployment['id'], size, image=True)
            except Problem as error:
                raise BackendError(error.message) from None
        if check:
            check()
        return status

    def runtime_environment(self, deployment, port):
        return self.store.unseal(deployment['environment']) | {'PORT': str(port),
            'PAAS_DEPLOYMENT_URL': 'https://' + self.hostname(deployment),
            'PAAS_PROJECT_URL': 'https://' + self.hostname(deployment,production=True)}

    def prepare_remote(self, deployment, archive, log, check=None, before_migrate=None, *, imported=None):
        from publisher.runtime import RuntimeRegistry
        config = json.loads(deployment['config'])
        account_id = self.account(deployment)
        record = RuntimeRegistry(self).ensure(account_id)
        with self.store.connection() as db:
            db.execute('INSERT INTO execution_targets VALUES(?,?,?,?,?) ON CONFLICT(deployment_id) DO NOTHING',
                       (deployment['id'], account_id, record['server_id'], record['http_port'], time.time()))
        status = self.build_output(deployment, config, archive, account_id, log, check, imported=imported)
        client = self.execution_client()
        client.load_image(account_id, deployment['id'])
        from publisher.data_backend import DataBackend
        data = DataBackend(self)
        if config.get('migration_command') and imported is None:
            if before_migrate:
                before_migrate()
            data.migrate(deployment, account_id, check, log)
        port = 8080 if config['runtime'] == 'static' else config['port']
        environment = self.runtime_environment(deployment, port)
        service = {'image': status['image'], 'pull_policy': 'never', 'user': '101:101' if config['runtime'] == 'static' else '10001:10001',
                   'read_only': config['runtime'] == 'static', 'init': True,
                   'environment': {k: v.replace('$', '$$') for k, v in environment.items()},
                   'volumes': ['/opt/paas-runtime/healthcheck:/paas-healthcheck:ro'],
                   'healthcheck': {'test': ['CMD', '/paas-healthcheck', f"http://127.0.0.1:{port}" + config['health_check']],
                                   'interval': '2s', 'timeout': '3s', 'start_period': '2s', 'retries': 30}}
        if config['runtime'] == 'static':
            service['volumes'].append('/opt/paas-runtime/nginx.conf:/etc/nginx/nginx.conf:ro')
        self.forward_route(deployment,record)
        definition = self.render(deployment, service, port)
        data.attach(deployment, definition)
        return definition
