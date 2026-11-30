# IF.Poteto

Poteto builds your application in isolated platform CI or on your computer, then publishes it to an HTTPS preview or an explicitly authorized production URL. Use it from a terminal or give an agent a project-scoped credential. No framework-specific directory layout is required.

```sh
poteto plan . --preview --json
poteto deploy . --remote-build --preview --url-only
```

`plan` checks the upload locally without authenticating, building, or creating a deployment. It reports the runtime, build and start commands, and which directory will be public. Upload a ready-made static directory, use the npm runtime for a Node app, or bring a Dockerfile. Keep non-default build settings in `poteto.json`.

## Check the server before uploading

```sh
poteto plan . --remote --preview --json
poteto plan . --prebuilt --remote --preview --json
```

Add `--remote` after login to check the selected project's publishing permission, runtime capacity, upload limits, storage budget and database/volume bindings. It sends configuration and byte counts, not application files, and creates no deployment. For a Dockerfile or Node project, run the offline plan first, then `deploy --remote-build`. The CLI checks permissions, capacity and storage before sending source. Source preflight reserves the maximum normalized image size (516 MiB including archive overhead); actual built bytes replace that reservation. It cannot predict a compiler error. `deploy --local-build` remains available and preflights the actual local image before upload. Image preflight includes the compressed upload, unpacked archive files, and an estimate of the normalized image. It reports required and remaining bytes and rejects insufficient storage before image upload. New personal accounts default to 1 GiB. On hosted Poteto, existing active IF.Link personal accounts have also been raised to at least 1 GiB; larger limits are preserved. Single images remain limited to 128 MiB compressed and 512 MiB expanded. Use `--project PROJECT_ID` for a manual token. The check is a snapshot: deployment repeats admission checks, and generated files or normalized image storage are checked when available. Without `--remote`, `plan` remains offline and does not read credentials.

## CLI and Agent Skill

The [hosted installer](https://poteto.iflink.tech/) supports Windows, macOS and Linux with Python 3.10 or newer. No administrator access is needed.

macOS / Linux:

```sh
curl -fsSL https://poteto.iflink.tech/install.sh | sh
```

Windows, in PowerShell 7 or newer (`pwsh`):

```powershell
irm https://poteto.iflink.tech/install.ps1 | iex
```

Windows installs `poteto.cmd` in `%LOCALAPPDATA%\Programs\Poteto\bin` and adds it to your user PATH. Set `POTETO_INSTALL_DIR` for a custom location. To install without changing PATH, download and run `install.ps1 -NoPath`.

Run `poteto login` with your IF.Link account, or point `POTETO_TOKEN_FILE` at a project-scoped token file. On hosted Poteto, a first login creates a personal preview project unless the account is already linked. CLI login grants preview access to that project, not production access. Keep credentials out of prompts and upload directories. Windows login credentials use `%LOCALAPPDATA%\Poteto\token.json`; existing `~/.config/poteto/token.json` credentials remain usable.

## Own several applications, delegate one at a time

With personal workspaces enabled, use a separate owner credential on your computer:

```sh
poteto login --production --manage-workspace --output /secure/owner.json
export POTETO_TOKEN_FILE=/secure/owner.json
poteto projects --create my-app
poteto projects
poteto token create-preview --project PROJECT_ID --name my-agent --output /secure/agent.json
```

Give the Agent the private `agent.json` file through `POTETO_TOKEN_FILE`, not the owner credential or a token pasted into its prompt. The file binds the API and project automatically. The preview token cannot publish production, manage environment variables or data, create projects, or issue more tokens. For an explicitly approved production pipeline, use `token create-production` instead; it grants deployment operations for that project, including rollback and non-current release cleanup, but not environment, data or token management. `token list` shows metadata; `token revoke TOKEN_ID` revokes a selected credential. Issued tokens expire no later than the owner credential (IF.Link logins last seven days), even if a longer lifetime is requested. Logging out revokes that login, not independently issued Agent tokens.

For direct work on another owned project, use `poteto login --project PROJECT_ID --output /secure/project.json`; add `--production` or `--production --manage-project` only for the permissions you need. The usual login still selects the original project. If you deleted that project, workspace login can list or create a replacement without creating another account; choose an active project explicitly for a deployment login.

New workspace accounts allow five active projects with one concurrent deployment. All projects share the same account storage and runtime budget; additional projects do not reserve additional CPU or memory. Operators enable `personal_workspaces: true` alongside `personal_previews` and `personal_production` in the publisher runtime configuration. Existing accounts keep their stored project-count limits. To adjust a specific account, controller root can run `python -m publisher.admin set-project-limit ACCOUNT_NAME --confirm-account ACCOUNT_ID --projects 5`. This changes only its project count; legacy linked projects retain operator-managed authorization.

## Link a directory once

```sh
poteto login
poteto link --project PROJECT_ID
poteto plan . --preview --json
poteto deploy . --remote-build --preview --url-only
poteto ls
poteto inspect https://preview-DEPLOYMENT_ID.page.iflink.tech
```

With an IF.Link login, `poteto link` can use the login's project without `--project`. A link stores only the project ID and API origin in `.poteto/project.json`. It is excluded from uploads and ignored by Git. Child directories inherit the link, except across a nested Git repository. `poteto unlink` removes only the local link, not the remote application.

`plan --remote`, `deploy`, `ls`, `env`, `database`, `volume`, `promote`, `rollback`, and `project status` can use the linked project. Explicit `--project` takes precedence. API selection is `--url`, then `POTETO_URL` / legacy `PAAS_URL`, then the directory link, then the distribution default. A link from another API is never used as the selected project's default, and a login file cannot authenticate a different API. For a manual token, confirm a linked non-default API with `--url` or `POTETO_URL`; project files alone cannot redirect that token to another server.

Use `poteto deploy . --prod` only when you intend a production deployment and have production permission. It is mutually exclusive with `--preview`. Existing manifest defaults are preserved; linking a directory makes otherwise unspecified deployments previews. `inspect`, `status`, and `logs` accept a deployment ID or an actual Poteto preview URL. `inspect` also resolves a production application URL to its current deployment.

`POTETO_TOKEN` can supply a token through the environment; the existing `PAAS_TOKEN`, `PAAS_TOKEN_FILE`, and `PAAS_URL` variables remain supported. Never put a token in a command argument.

Agents can follow the [Poteto deployment skill](skills/poteto-deploy/SKILL.md) or its [public download](https://poteto.iflink.tech/skills/poteto-deploy/SKILL.md) for installation, preflight, publishing, and verification.

Use `poteto logs DEPLOYMENT_ID --follow` to watch a build as it runs, including a deployment started with `--no-wait`. Build output goes to stderr; the final deployment remains JSON on stdout.

For application stdout/stderr after deployment, use `poteto logs DEPLOYMENT_ID --runtime`. Add `--follow --timeout 300` to watch for five minutes, or `--tail 0 --follow` to start with new entries only. Reading logs does not wake a sleeping application. The server refreshes bounded snapshots about every five seconds; it retains at most 200 entries / 64 KiB per deployment, not a permanent log archive. Rotation or an expired cursor produces an explicit gap notice.

Agents can use `poteto logs DEPLOYMENT_ID --runtime --follow --jsonl` for JSON Lines. Each line includes the deployment ID and a cursor; resume with `--after CURSOR` on that same deployment. Brief transport interruptions resume from the last cursor. Expired credentials, a removed deployment, and TLS verification errors stop the command rather than retrying indefinitely. Plain `logs` and build `--follow` keep their existing behavior.

## Choose your project's address

Use a fixed prefix such as `my-blog.page.iflink.tech`. With the owner's explicit approval, use a project-management credential, not an ordinary preview or production-deployment token:

```sh
poteto login --production --manage-project --output /secure/project-owner.json
export POTETO_TOKEN_FILE=/secure/project-owner.json
poteto project alias my-blog
poteto project alias
poteto project alias --remove
```

The selected project comes from your login or directory link; add `--project PROJECT_ID` to choose it explicitly. Setting an alias does not publish anything. It follows that project's current production release, including updates and rollbacks, and returns 404 until a production release is available. The original `app-PROJECT_ID.page.iflink.tech` and immutable preview URLs remain unchanged. Wait a few seconds for route synchronization and check the alias over public HTTPS. `inspect` and `logs` still take a deployment ID or the original platform URL, not the custom prefix.

Use 3–48 lowercase letters, digits or hyphens, starting with a letter and ending with a letter or digit. Names are globally unique; system names and the `app-` / `preview-` prefixes are reserved. Renamed or removed names stay reserved to the original project so another tenant cannot take over old links. Display-name changes do not change this alias. You do not need to configure DNS or certificates, and external custom domains are not part of this feature.

For self-hosted platforms, deploy the alias API and schema, configure `new_app_domain`, and run the matching `publisher.origin_routes` synchronizer. The HTTPS ingress must accept the application's wildcard domain, use its valid certificate, and reject hosts missing from the authenticated map. Alias entries target the existing stable production route; never map them to a private preview.

## Resume an interrupted upload

The CLI and an updated server transfer artifacts in 2 MiB parts, with committed offsets and a complete-file integrity check before queueing the deployment. Since 0.22.1, transient EdgeOne 522/524 errors also trigger bounded recovery: the CLI checks the confirmed offset before retrying, including when a reply was lost after a part was committed. Certificate-validation and permission failures are not retried. A dropped connection does not require uploading completed parts again.

```sh
poteto deploy . --local-build --preview
# If interrupted, in the same directory:
poteto deploy . --resume DEPLOYMENT_ID
```

The CLI saves the original artifact and its API/project/target in `.poteto/` with restricted file permissions, without credentials. `--resume` sends those same bytes; it does not rebuild or read modified application files. Omit build/configuration/target flags when resuming, and keep the original credential or another credential authorized for that project. Add `--project PROJECT_ID` for a manual token. The local pending copy is removed after the server confirms queueing. Unsubmitted server uploads expire after 24 hours and count toward storage quotas. The original whole-archive endpoint remains available for older clients; a new client uses it only when the server does not advertise resumable uploads.

## See reservations and clean up previews

```sh
poteto usage
poteto usage --json
poteto prune --older-than-days 7 --keep 3
```

`usage` shows the account's artifact-storage, runtime and concurrent-deployment budgets, the whole-platform and shared-sandbox runtime budgets, plus accessible projects and the selected project's visible release reservations. An application must fit all three runtime budgets; free sandbox capacity does not override the platform-wide limit. These are the same reservations used by admission checks, not measured CPU or RSS; sleeping apps still reserve capacity. Database/volume disk space is separate from artifact storage. Project-scoped credentials never list another project's releases, and preview credentials do not list production releases.

Operators can set `platform_cpu_limit` in `/etc/paas-publisher-runtime.json` to match the execution host's CPU budget, then reload the publisher API and workers after active jobs drain. The default remains 6 vCPU; the whole-platform memory budget is 20 GiB. This setting changes admission, not individual application limits or the sandbox cgroup. Keep the independent sandbox limit and control-plane headroom in mind; do not use the controller VM's virtual CPU count as the execution host's capacity. Platform-capacity errors include the reserved, requested and maximum CPU/memory values.

For hosts using the supplied 6 GiB / 2 vCPU legacy tenant VMs, `legacy_vm_accounting: true` charges that whole VM once per account against the platform budget, rather than summing its applications. Per-account application limits are unchanged. A legacy database or volume also retains the VM reservation. Once admitted, the VM reservation survives deletion of its applications and is released only after confirmed account retirement; deleting an application does not stop its VM. The default is off for installations with other accounting arrangements. Set `sandbox_memory_limit_mib` and `sandbox_cpu_limit` in both publisher and executor configuration, and apply matching limits to `paas-sandbox.slice`; changing admission alone does not increase execution capacity.

An operator can stop an empty legacy VM with `python3 -m execution.host suspend-empty-runtime ACCOUNT_ID` on the executor, after draining publishing jobs behind the maintenance barrier. It refuses application containers, volumes or active builds, and preserves the disk and account placement. Suspension frees physical memory, not an existing admission reservation. Status reads do not wake a suspended VM; admitted legacy work resumes it normally, or the operator can use `resume-runtime ACCOUNT_ID`. Ensure capacity is available before a manual resume. Suspension receipts are included in platform backups. Do not stop a data-bearing VM to make room for new applications.

`prune` is read-only by default. It protects production, every release referenced by a promotion/rollback operation, data-bound previews, active deployments, and the newest three ready previews. Only previews older than seven days are selected by default. It reports the reservations that deletion would release, not a promise about physical disk savings.

After reviewing the exact candidate IDs, use the printed command, for example:

```sh
poteto prune --older-than-days 7 --keep 3 --yes --ids PREVIEW_ID_1 PREVIEW_ID_2
```

Both `--yes` and `--ids` are required. The server rechecks every selected ID before queueing any deletion. It never adds new candidates to your selection. Cleanup uses the existing durable deletion jobs; repeat the same IDs after an interrupted request to observe pending jobs, retry failed cleanup, or confirm an already-removed release. Use `--no-wait --json` to retain the job IDs without waiting.

Ordinary Agent preview tokens remain deployment-only. Personal users can explicitly request preview cleanup during IF.Link login with `poteto login --manage-previews` (log out first, or choose a separate `--output` file). This grants `previews:manage` only for the bound project, not production, environment variables, token issuance or database/volume deletion. Existing management credentials with `deployments:write` also work. For manual tokens, add `--project PROJECT_ID` to these commands.

### Automatically retire old stateless previews

Retention is off for every project until its owner enables it. Inspect the proposed policy first:

```sh
poteto retention status --project PROJECT_ID
poteto retention set --project PROJECT_ID --older-than-days 7 --keep 3
poteto retention set --project PROJECT_ID --older-than-days 7 --keep 3 --yes
poteto retention disable --project PROJECT_ID
```

Without `--yes`, `set` is a read-only preview. Enabling requires both `projects:write` and `deployments:write`, available through an explicitly authorized project-management or workspace login; Agent deployment tokens and preview-cleanup tokens cannot change this persistent policy. The main worker checks enabled projects every minute and removes at most one eligible preview per project per interval, using the same production, rollback-history and data-binding protections as `prune`. Keep at least one ready preview; active uploads and projects with pending operations are left alone. Busy projects are reconsidered later.

These removals permanently delete the selected preview's runtime and artifact; there is no recovery bin. Persistent databases and volumes are never included. `status --json` shows the current candidates and recent job results. Disabling or tightening a policy takes effect before a queued job selects its release. A deletion already begun finishes through the existing crash-recovery path. Failed deletion remains visible and requires an explicit `prune --yes --ids ...` retry; the scheduler does not loop over it. Policies remain project settings after the enabling login expires. Project bundles do not copy retention settings; a new destination keeps its default disabled policy.

## Share a private preview without sharing deployment credentials

With a project-management credential, enable preview protection and save its separate access key:

```sh
poteto protection enable --output /secure/reviewer.poteto-key
poteto protection status
poteto fetch PREVIEW_URL --access-key-file /secure/reviewer.poteto-key
poteto protection rotate --output /secure/new-reviewer.poteto-key
poteto protection disable
```

Protection is off by default. It covers existing and future immutable preview URLs in the selected personal project; the stable production URL remains public. Wait for `protected: true` before sharing a confidential preview. A failed route update remains visible and blocks further project mutations until `protection retry` or `protection disable` succeeds. Static and gVisor personal projects on the separate app domain are supported; existing managed VM projects keep their routing contract.

Share the `.poteto-key` file or its access key with reviewers, never a Poteto deployment token. A browser asks for the access key and receives a secure, HTTP-only, host-specific session lasting twelve hours. The access key remains valid for that project's previews until rotated or disabled. Rotation invalidates the old key and browser sessions on their next request. Credentials are removed before requests reach application code; application cookies and Authorization headers retain their normal meaning. `.poteto-key` files are excluded from uploads and local Docker build contexts, but keep them outside application directories and source control.

`fetch` uses the authenticated deployment record to select the preview origin and returns a bounded text response. It preserves the key only across same-origin redirects, never sends the platform token to the application, and refuses a key file from another project or API. A reviewer who only has an access key can use the browser; `fetch` additionally requires the Agent's project-scoped deployment credential.

Operators must deploy the matching API and worker before setting `preview_protection: true` in publisher runtime settings. `preview_access_url` in the backend config can override the internal API origin, which defaults to `http://172.18.0.1:18000`. Keep that API and application upstream ports private. The CDN must bypass caching for preview hosts and respect `Cache-Control: private, no-store`; do not add cache rules that ignore authentication or cookies. Disabling the platform feature flag stops new enable/rotate operations, not protection already applied to a project. Project exports do not copy protection keys or settings into another project.

## Runtime variables and redeploys

```sh
poteto env list --target preview
poteto env set API_KEY --file /secure/api-key.txt --target preview
poteto env rm OLD_KEY --target preview
poteto redeploy https://preview-DEPLOYMENT_ID.page.iflink.tech --url-only
```

`env set` updates one variable without replacing the others. Use a value file outside the upload directory, `--stdin`, or the hidden interactive prompt; values are never accepted as command arguments or returned by the API. New `env` subcommands default to preview. The existing `poteto env --file variables.json` still replaces the full production environment unless `--target preview` is specified. Variable management requires `env:write`; an agent's preview-only token cannot edit variables.

Changes apply to the runtime of new deployments. `redeploy` uses the original uploaded artifact and current runtime environment, preserving build configuration and resource bindings. Source deployments rebuild on the server; locally built image deployments reuse their uploaded image. Changed local code needs a new `deploy --remote-build` or `deploy --local-build`. It creates a new deployment, leaving the original artifact intact. Deployments sharing a personal volume use the single-writer handoff described below. It defaults to preview; production requires `--prod` and production permission. A database or volume binding must belong to the selected stage. A configured migration command runs again, so it must be repeatable and backward-compatible.

The CLI prints a request ID to stderr. If a request is interrupted, repeat with `--request-id THE_SAME_ID` to resume the same candidate rather than creating another. `--no-wait` returns the queued candidate; `inspect` and `logs` can observe it later. `retry` remains the command for resuming a failed candidate in place.

## Let a preview call external APIs

Default Agent tokens still deploy only. Request the permissions you need explicitly during login, keeping the resulting credential outside the application directory:

```sh
poteto login --manage-env --allow-web
poteto env set API_KEY --file /secure/api-key.txt --target preview
```

`--manage-env` grants `previews:env` for the login's project, not production environment access. The environment API returns variable names, never values. Values are encrypted at rest and captured for new deployments; updating a variable does not change a running release. Deployment permission lets application code consume that release's variables, so give Agent deployment credentials only to code you trust with those values.

`--allow-web` grants `previews:web`. Opt a dynamic preview into networking in `poteto.json`:

```json
{"runtime":"node","outbound_network":"web"}
```

Then use `poteto deploy . --local-build --preview`. Web egress permits public IPv4 TCP ports 80/443 and the operator's DNS resolvers. Host access, private/reserved ranges, cloud metadata, arbitrary ports, IPv6 and cross-sandbox connections stay blocked. It is not a destination-domain allowlist: treat a web-enabled application as able to send its own data to public websites. Omitting the setting keeps the previous no-egress behavior. A web token does not grant environment editing or cleanup; the login options are independent. Missing platform support or permission fails preflight without creating a deployment or falling back to another runtime.

## Build on the platform without installing Docker

```sh
poteto login
poteto plan . --remote --preview --json
poteto deploy . --remote-build --preview --url-only
```

Platform builds are available to every IF.Link account on hosted Poteto, with no per-project build allowlist. Upload a Node application with `package.json` and `package-lock.json`, a Dockerfile project, or static source with its build command and output directory. Personal source deployments use platform CI by default; `--remote-build` makes the choice explicit. Neither Docker nor Node is required on the uploading computer. Python 3.10+ is sufficient, including on Windows PowerShell.

Hosted Poteto builds in disposable Kubernetes Jobs on OVH, with Docker and Buildx inside a gVisor sandbox. The Docker socket belongs only to that job, never to its host. Runtime variables, deployment credentials and Kubernetes credentials do not enter the build. Only the validated static output or single `linux/amd64` image returns to Nanjing; applications, databases, volumes and final artifacts remain there. Build containers cannot reach private networks, cloud metadata or the Kubernetes API. Public package registries are reachable during builds. The independent KVM CI backend remains available for other installations.

Builds are serialized in a separate CI pool (2 vCPU / 4 GiB per build, plus 50m CPU / 64 MiB gVisor overhead for Kubernetes scheduling; at most 64 accepted source builds across users; 20-minute job deadline). Account deployment concurrency and storage limits still apply. Source is limited to 50 MiB compressed / 200 MiB expanded; output images retain the 128 MiB compressed / 512 MiB expanded limits. Use multi-stage builds for large dependencies. A full queue, failed build or oversized image reports an error; it never silently runs on the publishing host or changes production traffic.

The durable FIFO queue survives API/worker restarts. `poteto queue` shows the selected project’s queued/running builds; `inspect` and deployment responses include the current queue position and aggregate counts, never another user’s project identifiers. Only one source build runs at a time, including when multiple general workers exist. Ready-made static previews use their separate fast lane. Each personal account retains its one-active-deployment quota so one user cannot fill the queue.

Hosted CI uses a dedicated OVH pool with zero to two workers. The gateway and queue stay outside Kubernetes: a new build starts a worker when needed, and ten idle minutes allow all workers to be removed. The first build after an idle period waits for the node and gVisor installation; do not submit duplicate deployments while it starts. This does not stop applications or databases running in Nanjing.

Use `poteto logs DEPLOYMENT_ID --follow` to follow the build and `poteto cancel DEPLOYMENT_ID` to cancel your job. `--no-wait` lets the command return after upload while CI continues. `--remote-build`, `--local-build`, `--prebuilt` and `--prebuilt-image` are mutually exclusive. To publish production, use the same path with `--prod` and a production-scoped credential.

### Connect a self-hosted platform to CI

For Kubernetes, run `scripts/install-kubernetes-runtime --kubeconfig /secure/admin-config` to install the pinned gVisor runtime using a trusted node installer. It adds a separate containerd runtime without changing the default runtime; advertise ready nodes with `poteto.io/ci-runtime=gvisor` and create the `poteto-ci` RuntimeClass with that selector and the overhead above. Run `scripts/install-kubernetes-builder --kubeconfig /secure/admin-config --output /secure/ci-config` to install build-only namespace RBAC, quotas, network isolation and the trusted supervisor code. If local DNS returns a proxy/fake IP, supply the actual Kubernetes API address with `--api-ip`; the policy must block the real endpoint. Put the resulting credential at `/etc/poteto-ci/kubeconfig` on the gateway, install `kubectl` at `/opt/poteto-ci/bin/kubectl`, then run `sudo env POTETO_CI_DRIVER=kubernetes sh scripts/install-platform-builder.sh`. The gateway credential can manage only CI Jobs and their pod streams, not secrets or other namespaces. Admission policy also rejects non-gVisor pods, service-account tokens, host namespaces, host mounts and privileged pods in the CI namespace. Keep the gateway credential private and verify a build and denied private-network access before enabling admissions. Drain jobs before changing the driver; failures never silently switch drivers.

For an optional, dedicated OVH zero-to-two pool, set its `minNodes=0` and `maxNodes=2`, add `--ovh-node-pool POOL_NAME` to the Kubernetes builder bootstrap, and set `POTETO_CI_OVH_NODE_POOL=POOL_NAME` when installing the gateway. The bootstrap adds get/patch permission for that named pool, read-only node/pod access, and get/patch for the CI egress policy. The gateway blocks each new worker's public address before delivering user code. Its timer holds the worker lock, preserves queued/active builds and foreign workloads, and disables node autoscaling before setting an idle pool to zero; otherwise pending system pods can start another node. A new build enables autoscaling and requests a worker, waiting for any previous shutdown to finish. Do not use this option for a shared application cluster. Without the option, existing Kubernetes and KVM lifecycles are unchanged.

On an existing Linux KVM host with the IF.Lathe runner and Linux image installed, place this repository at `/opt/poteto-ci` and run `sudo sh scripts/install-platform-builder.sh`. It creates a separate `potetoci` worker, network namespace, and loopback-only build gateway (`127.0.0.1:21998`); it does not restart Lathe runners. `POTETO_CI_NODE`, `POTETO_CI_VM_MODULE` and `POTETO_CI_VM_IMAGE` select the installed IF.Lathe tools. No Docker socket is exposed to the worker. Keep `/var/lib/poteto-ci/api.token` private.

Connect the execution host's `127.0.0.1:22998` to that gateway through a persistent, host-key-verified SSH tunnel. Use a tunnel-only account restricted to forwarding `127.0.0.1:21998`, not an operator login. Put the gateway token in a root-only file and merge this into the executor's existing configuration:

```json
{"platform_builder":{"url":"http://127.0.0.1:22998","token_file":"/etc/poteto-ci/api.token","result_url":"https://deploy.example.com"}}
```

Set `POTETO_CI_CALLBACK_ORIGIN` to the public API origin when installing CI. Give the publisher the same gateway key in `/etc/paas-publisher-ci.key` (root-owned, readable by the API service only). CI returns artifacts over job-scoped HTTPS in resumable 2 MiB parts; source downloads and result uploads use the public API, while the SSH connection carries only control messages. `result_read_url` may use the execution host’s loopback controller forward for the final local download. Deploy matching executor and publisher code, verify an isolated test build, then set `"platform_builds": true` in `/etc/paas-publisher-runtime.json`. Existing runtimes and native-build allowlists are unchanged. Disabling the flag stops new platform source admissions; drain current jobs before disconnecting CI. Rebuild after moving hosts, or export the retained normalized artifact using the existing encrypted backup path.

## Build and publish without compiling on the server

```sh
poteto plan . --preview --json
poteto deploy . --local-build --preview --url-only
```

`--local-build` builds on the client, checks the actual artifact against server permissions and quotas, then uploads only that artifact. Static projects use local npm; Node projects and Dockerfile projects use your Docker context to build a `linux/amd64` image. Dynamic projects need Docker Engine API 1.48+, Buildx and image support shown by `poteto doctor`; new personal projects have it, while legacy projects keep their `prebuilt_image_projects` opt-in. A failed local build or preflight creates no deployment and never falls back to server compilation. Ordinary `deploy` uses platform CI for personal source projects when enabled; managed projects retain their established default.

Build trusted projects only. The image context follows Poteto's upload exclusions, including `.env*`, credentials, `.git`, `.poteto` and `node_modules`. Build output goes to stderr; `--url-only` keeps stdout suitable for automation. Temporary image tags are removed after packaging; Docker's build cache remains for the next build. Use a local Docker context or an independent CI runner to keep compilation off the publishing server.

## Build static sites locally or in CI

```sh
poteto build . --preset vite
poteto plan . --prebuilt --json
poteto deploy . --prebuilt --preview --url-only
```

`build` runs trusted npm projects' locked install and configured build locally, then packages only the static output into `.poteto/output.tar.gz`. Plain HTML can be packaged without npm. For existing output, use `poteto build dist/`, then run `poteto plan dist/ --prebuilt` and `poteto deploy dist/ --prebuilt` on that same directory; `--prebuilt` does not create a package. Pass custom `--config` or `--preset` to `build`, not to `deploy --prebuilt`. Copy the archive to the same relative path in a separate CI publish job if needed. Prebuilt deployments default to preview; production still requires `--prod` and a production-capable credential. This path is for static output, including a completed Next.js static export; SSR and APIs continue to use the existing runtime paths.

## Publish a prebuilt dynamic image

For a personal project, or a managed Node/Dockerfile project enabled in `prebuilt_image_projects`, build locally or in CI and publish the resulting image without server-side compilation:

```sh
poteto build .
poteto plan . --prebuilt-image .poteto/image.tar.gz --remote --preview --json
poteto deploy . --prebuilt-image .poteto/image.tar.gz --preview --url-only
```

Node builds share the hosted builder's locked npm install and runtime recipe. Use a multi-stage Dockerfile for lean framework-specific images such as Next.js standalone output. With an existing locally built image, packaging still works without rebuilding:

```sh
docker buildx build --platform linux/amd64 --load -t my-app:preview .
poteto build . --from-image my-app:preview
poteto plan . --prebuilt-image .poteto/image.tar.gz --json
poteto deploy . --prebuilt-image .poteto/image.tar.gz --preview --url-only
```

Use Docker Engine with API 1.48 or newer for platform-specific image export. Poteto accepts a single image (128 MiB compressed, 512 MiB expanded); build a lean final image. Use the image's entrypoint and listen on `0.0.0.0:$PORT` as UID 10001. Make application files readable by that UID and keep them outside `/tmp`, which is replaced by runtime scratch space. The root filesystem is read-only. Runtime settings such as the health check and database binding come from `poteto.json` or `--config`, not from build flags. Personal previews run in gVisor; managed projects retain their existing isolated tenant runtime. Existing source deployments are unchanged.

The [Next.js + PostgreSQL fixture](https://github.com/IF-Link-Tech-Team/IF.Poteto/tree/main/fixtures/next-postgres) uses standalone output, runtime-only database credentials, and an idempotent migration. Its image is built and exercised by the dedicated SSR acceptance workflow.

The source/static upload limits remain 50/200 MiB. To budget retained images and rollback candidates for one account, an operator can use `paas-admin set-storage-limit ACCOUNT_NAME --confirm-account ACCOUNT_ID --mib 2048` on the controller. This does not change other accounts or their runtime limits; lowering it below current reservations is refused.

## Framework presets

```sh
poteto plan . --preset nextjs --preview --json
poteto deploy . --preset nextjs --local-build --preview
poteto deploy . --preset vite --local-build --preview
```

Or add `"preset": "nextjs"` / `"preset": "vite"` to `poteto.json`. Use the same preset for preflight and deployment. Explicit manifest settings override preset defaults; a selected preset requires its matching runtime. The preset field is consumed locally, not sent as an extra server parameter.

- **Next.js:** npm build + npm start, Node runtime, 512 MiB with an explicit preset. Existing Next.js projects with both scripts are detected automatically without changing their previous resource default. This targets the Node server and server-side rendering; static exports can be built separately and uploaded from `out/`.
- **Vite:** npm build + static `dist/` hosting. Set `output_directory` if your Vite configuration uses a different output folder. Production never runs the Vite development or preview server.

Both require `package-lock.json`. Runtime variables are available to server-side code; build-time public variables such as `VITE_*` and `NEXT_PUBLIC_*` are not injected into the isolated builder. Build those assets with their intended public configuration before uploading them, or define that build configuration in the application's Dockerfile.

## Platform source

- `publisher/`: API, CLI, OAuth, deployments, PostgreSQL and volume binding, and project backup and import.
- `execution/`: Kubernetes/gVisor and independent KVM CI backends, native Docker runtimes, and tenant VM/restore services.
- `infra/`: service and networking templates; `fixtures/`: runnable sample applications.

The hosted platform's credentials, routing configuration, and operational state are not part of this repository. For a separate installation, configure your own domains, VM access, and edge routing. The VM launcher templates expect an x86-64 Linux host with KVM. The execution host can set `npm_registry` in its `config.json` to a credential-free HTTPS npm mirror; leaving it unset preserves npm's default registry.

For a separate HTTPS origin behind a CDN, readiness can verify that origin without waiting for public DNS. Set `ingress_probe: "origin"`, `origin_probe_address` to its IP address and `origin_probe_ca` to an absolute PEM CA path in the backend configuration. The probe connects to port 443 with the deployment's hostname as SNI and Host, verifies its certificate and waits for the matching deployment header. Allow only that origin connection in the controller's egress policy. If the origin exposes a different application domain while retaining older internal routes, set `origin_probe_domain` to that external domain; this changes only the probe hostname, not project domains or published URLs. The default `public` mode continues to probe the public HTTPS endpoint.

In the IF.Link login configuration pointed to by `PAAS_OIDC_CONFIG_FILE`, set `"auto_provision": true` to create a personal preview project after the first verified sign-in. Existing `projects_by_subject` bindings retain their projects. Leave auto-provisioning off to require an explicit binding.

## Default personal previews without tenant VMs

On a provisioned executor, set `personal_previews: true` in both the publisher runtime configuration and the executor configuration. **New** IF.Link enrollments then receive an `isolated` personal project. Existing projects and releases retain their original mode. `poteto doctor` exposes the selected project's capabilities, and remote preflight returns the effective configuration.

Personal projects accept locally built static output and prebuilt `linux/amd64` preview images. With `platform_builds` enabled, they also accept Node, Dockerfile and static source for compilation in platform CI. The native database provider below supports PostgreSQL and migrations. Hosted IF.Link personal projects can create native persistent volumes without project approval. Personal production and production imports also require the explicit opt-in below. Source builds never silently fall back to a tenant VM. Images default to 256 MiB, 0.1 vCPU and idle sleep; explicitly supplied resources and sleep settings are preserved. Outbound access is off unless both the token and deployment opt into web egress. Existing managed projects retain their production path.

The shared pool has 64 private ingress slots. Its default remains 2 GiB / 1.5 vCPU. To change it, set the same `sandbox_memory_limit_mib` and `sandbox_cpu_limit` in publisher and executor configurations, and apply matching `MemoryMax`, `MemorySwapMax=0` and `CPUQuota` values to `paas-sandbox.slice`. The executor checks effective cgroup limits and stored reservations before admitting a personal preview. Keep headroom for the controller, existing tenant VMs and the host; do not size this pool from currently free RAM alone. The controller's persistent loopback filter and executor egress policy must allow `23000–23063` and the wake proxy at `23100`.

To enable web egress on an existing installation, deploy `execution/sandbox_network.py` and the updated `paas-sandbox-network.service`, then set `sandbox_web: true` in both publisher and executor configurations. The network service reconciles its own nftables table from persisted sandbox receipts on restart. Set `sandbox_dns` in the executor to one to three reachable public IPv4 resolvers when the defaults are unsuitable. Web previews mount a platform-owned, read-only resolver file rather than using Docker’s loopback DNS; recreate web previews after changing that resolver list. Use `systemctl reload paas-sandbox-network.service` to reconcile changed rules without restarting the wake proxy. Disabling the switch and reloading that service withdraws web access; it does not grant a less isolated fallback or change application ingress. Existing offline receipts stay offline. Keep the older static `paas-sandbox.nft` only as a deny-all fallback, not as the web-enabled service's entry point.

A stopped preview retains its reservation so simultaneous wake-ups cannot overbook the pool. The per-project cleanup and usage commands help reclaim old reservations; a high project count does not imply that every project can run a large dynamic application concurrently.

### Publish a personal project to a stable production URL

When the platform enables personal production, request a separate production credential explicitly:

```sh
poteto login --production --output /secure/poteto-production.json
export POTETO_TOKEN_FILE=/secure/poteto-production.json
poteto deploy . --local-build --prod --url-only
```

The returned production URL stays the same across releases. Static output uses shared hosting; prebuilt images stay in gVisor without a tenant VM. A release must pass health checks before traffic switches. `poteto rollback RELEASE_ID` restores a retained healthy release without rebuilding it. It changes traffic, not database contents; migrations must remain compatible with the previous application version.

A production login grants this project's deployment read/write operations, including promotion, rollback, non-current release cleanup and explicitly configured web egress. It does not grant environment editing, data management, account administration or token issuance. Add `--manage-project` only when you need to manage the project's alias, environments, databases, encrypted backups or deletion. That credential can manage both stages. Preview-only login flags cannot be combined with production login; keep the preview Agent credential in its own file.

For persistent production data, use the management credential to create `poteto database create --stage production`, then bind that database in the production deployment configuration. Preview and production databases have different IDs and credentials. A data-bound preview cannot be promoted into production; publish with `--prod` and the production binding instead. Likewise, use a new production deployment when environment settings differ. Production images may sleep just like previews; set `sleep: false` explicitly if the application needs to remain running, within the same resource budget.

Full production backups use `poteto export create PROJECT_ID --recipient AGE_PUBLIC_KEY` without `--deployment`. Restore into an empty enabled personal project with `poteto import create PROJECT_ID BUNDLE --identity KEY` without `--preview`. The production bundle includes both stages' project environment and database resources; protect the recipient key accordingly. Native restore preserves the schema and skips its already-applied migration.

Deploy matching publisher and executor code, including `execution/sandbox_wake.py`, before enabling this path with `personal_production: true` in the publisher runtime configuration, alongside `personal_previews` and, for databases, `native_databases`. Existing managed projects, credentials and VM routes retain their original contract. Turning the flag off stops new personal production logins, image deployments, database allocation and imports; it does not revoke issued credentials or withdraw an already running route.

### Preview PostgreSQL without a tenant VM

With server support enabled, request data permission explicitly at login, then create a preview database:

```sh
poteto login --manage-data
poteto database create --stage preview
poteto database list
```

Wait for the database to become `ready`. Set its ID as `database_id` in `poteto.json`; the platform injects `DATABASE_URL` only into the runtime and migration. A `migration_command`, such as `node migrate.mjs`, runs before application startup in a separate, bounded gVisor container with access only to that database. It runs once per release, with a 300-second deadline. A failed migration prevents publication; already committed database changes are not automatically undone. Use repeatable, backward-compatible migrations.

Each database reserves 256 MiB, 0.25 vCPU and a 2 GiB disk. Applications can sleep while their database remains available. Deleting a preview does not delete its data; remove every bound release before explicitly running `poteto database delete DATABASE_ID --destroy-data`. Preview data permission is project-scoped and does not grant production access. A deployment-only token can deploy against an existing authorized binding but cannot create or delete databases.

For operators: deploy the native database modules and `paas-native-databases.service`, and set `native_databases: true` in both publisher and executor configuration. Set executor `native_database_image` to a cached, trusted Linux/amd64 PostgreSQL 16 image ID. Enable the recovery service so owned databases restart before the wake proxy after a host reboot. Database reservations share the sandbox pool; do not increase capacity merely to bypass admission. Existing VM-backed databases keep their driver and data.

### Keep uploaded files on a personal project

On hosted IF.Link, every personal project can attach one 1 GiB volume per stage to a dynamic application, within the account and platform quotas. For other installations, check `capabilities.persistent_volume.enabled` in `poteto doctor`. With a preview-data credential (`poteto login --manage-data`), run:

```sh
poteto volume create --stage preview
poteto volume list
```

After it is ready, set `"volume_id": "VOLUME_ID"` in `poteto.json`. The application stores files in `$PAAS_DATA_DIR` (always `/data`), writable by UID 10001. The root filesystem stays read-only; `/tmp` is disposable. For production, use a separate project-management credential and `--stage production` to create a different volume. Build jobs never mount either volume.

Sleep, restart and release deletion preserve files. A release sharing a volume stops and detaches the prior writer before it starts, so a deployment may briefly interrupt traffic. Prior previews sharing that volume no longer serve traffic; a production rollback reattaches the volume to the chosen code version without rolling back files. To destroy a volume, first remove its retained release bindings, then explicitly run `poteto volume delete VOLUME_ID --destroy-data`.

Use `export create` with `--quiesce` to include the files in an encrypted project bundle. Visit a sleeping release first: the export briefly pauses an active writer. Restore to a new, empty, volume-enabled project. The volume snapshot is crash-consistent. It captures regular files and directories, not symbolic links, special files or an application-level transaction spanning a database and volume. Disk space for filesystem metadata counts against the 1 GiB allocation.

For self-hosted installations, set `native_volume_projects: true` in both the publisher and executor to enable all personal projects, or use the same list of project IDs on both to restrict access. Enable `infra/execution/paas-native-volumes.service` on the execution host. The service mounts existing filesystems before the Docker daemon starts. The executor reserves the full filesystem image on its disk when provisioning, independently of artifact-storage and CI capacity.

### Move a preview and its database with an encrypted bundle

```sh
poteto export create PROJECT_ID --deployment PREVIEW_ID --recipient AGE_PUBLIC_KEY
poteto export download EXPORT_ID --output /secure/preview.zip.age
poteto import create EMPTY_PROJECT_ID /secure/preview.zip.age --identity /secure/age-key.txt --preview
```

The exporting credential needs preview environment permission and, for a bound database, preview data permission. Import into an empty personal preview project with those permissions. The encrypted bundle includes the image, preview environment and logical database dump, not production variables. Import creates a new database binding, restores its data and skips the already-applied migration. Keep the identity and bundle outside upload directories. Web egress still requires the importing credential's explicit permission.

If an import fails after allocating resources, inspect its status before `poteto import delete IMPORT_ID --destroy-data`. This removes only that import's resources and leaves the project reusable. Retry the same cleanup after interruption; do not manually delete unrelated data.

### Restore runtimes after a platform migration

Platform snapshots include sandbox receipts, wake routing, pool units/overrides and normalized build archives, while the controller disk contains application configuration and credentials. On the restored host, provision Docker, gVisor and the Caddy/Sablier images first. After restoring the executor state and the controller, stop its workers, enter the maintenance barrier, and queue reconstruction from controller root:

```sh
python -m publisher.sandbox_restore --operation RESTORE_OPERATION_ID --all
python -m publisher.sandbox_restore --operation RESTORE_OPERATION_ID --all --apply
```

Use the same 24-character operation ID as the maintenance barrier, or select owned test releases with repeated `--deployment ID` instead of `--all`. Resume the workers and leave that barrier to process the existing deployment IDs through their normal readiness checks. Repeating the operation does not create duplicate reconstruction jobs. Review the returned job IDs and wait for readiness before restoring public traffic. These commands belong on the restored controller, never on an outbound-blocked audit clone connected to the live executor.

Snapshots containing native databases use `ovh-paas-platform/3` with logical PostgreSQL dumps. On the restored host, with executor admission stopped and its trusted PostgreSQL image available, run `python -m execution.platform_restore restore-native RESTORE_OPERATION_ID` before reconstructing applications. It preserves the restored controller's resource IDs and credentials and refuses to overwrite an existing database. Reconstruction skips migrations whose schema is already in the snapshot. Older snapshots without native databases retain their existing restore path.

For snapshots with `native_volumes`, restore the executor state onto the new host and start `paas-native-volumes.service` before reconstructing any writer. For each non-null `writer` in the backup manifest, select that exact deployment ID with `--deployment ID`. The `--all` mode skips volume-bound releases to avoid starting old versions against the same files.

## Trusted native builds on Linux

Personal source builds use the separate platform CI when enabled; managed projects retain their established builder unless `--remote-build` is chosen. The older disposable VM and trusted native drivers remain independent. On a Linux/amd64 host with Docker and Buildx, an operator can enable the independent native driver for projects whose source, dependencies and uploaders are trusted. Tenant runtimes, data and routes still use their existing VM path. A login or scoped upload token does not make code trusted.

Create one dedicated BuildKit builder per trusted project, using the configuration directory under the executor state root (default shown). Choose a vetted BuildKit image for your registry with the driver option `image=...` if the default is not reachable.

```sh
STATE=/srv/ovh-paas-execution
PROJECT=YOUR_24_CHARACTER_PROJECT_ID
CFG="$STATE/native-docker"
sudo install -d -m 0700 "$CFG"
sudo env HOME="$CFG" BUILDX_CONFIG="$CFG/buildx" \
  docker --config "$CFG" --host unix:///var/run/docker.sock buildx create \
  --name "poteto-native-$PROJECT" --driver docker-container \
  --driver-opt memory=4g,memory-swap=4g,cpu-period=100000,cpu-quota=200000,restart-policy=no \
  --buildkitd-config infra/execution/native-buildkit.toml unix:///var/run/docker.sock
```

Merge `"native_build_projects": {"PROJECT_ID": "OWNING_ACCOUNT_ID"}` into the executor's existing `config.json`. The publisher passes project identity internally; there is no client-side builder switch. Existing jobs keep their driver. Registry image imports use the isolated importer; uploaded prebuilt images use the separate normalization path and do not start a build VM. BuildKit caches are scoped to the dedicated project builder and kept when it stops. The supplied configuration sets cache collection targets; leave disk headroom for active builds.

Remove the pair to disable native builds. A queued native job that loses authorization fails rather than switching drivers. After jobs drain, the operator can remove the dedicated builder and its cache without touching application data.

## VM-free previews

Prebuilt static sites can be served by one shared Nginx service instead of a VM per tenant. On the publisher host, create a world-traversable `static-releases` directory under the publisher state directory and start `infra/static-artifacts.compose.yml` on the existing Dokploy network. Set `"static_artifacts": ["PROJECT_ID"]` (or `true` for all projects) in `/etc/paas-publisher-runtime.json` and reload the publisher services. Upload an `index.html` site or point `output_directory` at a prebuilt `dist/` with no build command. Static releases still support preview, promotion, rollback and source-only encrypted export. Existing releases retain their runtime.

With the isolated executor connected, also set `"static_source_builds": true` to accept static source projects such as Vite on that lane. The disposable builder runs the build command and exports only the files under `output_directory`; no application image or tenant VM is needed to serve the release. The built files count toward the account's storage quota. Encrypted project exports include both the original source and the built files, so a destination with direct static hosting can restore the exact release without rebuilding it.

Install and enable `infra/paas-publisher-static-previews.service` alongside the updated publisher worker if a long build should not delay another project's prebuilt preview. This extra worker never claims source builds or production switches. The original worker can still serve prebuilt previews when the fast lane is off.

For installations still using the VM builder for static source, the executor can prewarm the official Node base image. After the build queue drains, run `sudo systemd-run --unit=paas-builder-prewarm --property=WorkingDirectory=/opt/paas-execution --property=RuntimeMaxSec=900 /usr/bin/python3 -m execution.host prepare-builder-base docker.io/library/node:24-alpine@sha256:DIGEST` with a verified digest. This creates a node-local base from the clean guest and expires the selection after seven days. Each job still gets a new overlay; project files, dependencies and environment values are never written back to the base. Disable the selection by removing `builder-profile.json` from the execution state directory. Keep previously selected base files until the disposable builder has stopped; the cache can be recreated after restoring to another host.

### Legacy managed-project sandbox opt-in

Legacy managed projects can opt into stateless gVisor previews from trusted native builds or normalized prebuilt images. Install the [gVisor containerd shim](https://docs.docker.com/engine/daemon/alternative-runtimes/) on the executor, install the sandbox network unit, nftables rules and systemd slice from `infra/execution/`, and load the execution egress policy. If the controller VM has an additional host loopback filter, allow its service UID to reach `127.0.0.1:23000–23063` there as well. Use the same trusted project ID in the publisher's `sandbox_projects` list and the executor's `sandbox_projects` project-to-account map. Prebuilt projects also need the publisher's `prebuilt_image_projects` opt-in; they do not need a native BuildKit builder.

For an eligible image preview, use `sleep: false`, at least 256 MiB memory, and no database, volume or migration binding, then run `poteto deploy . --local-build --preview`. The server normalizes the uploaded image and starts a gVisor container without either a build VM or tenant VM. Remote preflight reports `runtime_driver: "gvisor"`. Admission is bounded by the supplied sandbox slice's total 2 GiB memory and 1.5 CPU envelope, as well as normal account/platform quotas.

Sandbox containers have loopback-only ingress and a read-only root filesystem. Outbound access is off by default; the explicit web permission described above is the only public-egress path. Offline, always-on previews have no host mounts. Web previews mount only the platform resolver file; sleeping previews additionally mount the fixed health-check executable. Legacy managed-project data bindings and production continue to use the existing runtime; personal preview PostgreSQL uses the native provider described above. Sleeping managed previews require the separate opt-in below. A sandbox preview that fails setup does not run unsandboxed. Existing releases retain their selected runtime.

Sleeping sandbox previews are a separate opt-in: install `infra/execution/paas-sandbox-wake.service` and its `sandbox-wake.compose.yml`, provision the existing Caddy/Sablier images and a Linux/amd64 build of `infra/execution/healthcheck.go` at `/opt/paas-execution/healthcheck`, then add the project to the publisher's `sandbox_sleep_projects` list and the executor's `sandbox_sleep_projects` project-to-account map. Regenerate the executor egress policy and, if present, update the controller VM's additional host loopback filter to allow only the private wake-proxy port `127.0.0.1:23100`. Preserve this rule in the filter's persistent configuration. Existing sleeping releases keep their original runtime unless redeployed.

With that opt-in, `sleep: true` keeps stateless previews on gVisor. Sablier stops them after two idle minutes and waits for the platform's HTTP health check before forwarding a new request; reading logs does not wake them. A sleeping container mounts the fixed, read-only platform health-check executable and, when web egress is enabled, the resolver file; neither exposes application host data. Its stopped processes release working memory, while its admission reservation remains held so concurrent wake-ups cannot overbook the sandbox pool. For managed projects, databases, persistent volumes and production remain on the existing runtime. Failed health checks do not fall back to an unsandboxed process.

## Develop

With Python 3.12 or newer and [uv](https://docs.astral.sh/uv/):

```sh
uv sync --locked
uv run poteto --help
uv run python -m unittest discover -s tests/publisher
```

Licensed under [MIT](https://github.com/IF-Link-Tech-Team/IF.Poteto/blob/main/LICENSE).
