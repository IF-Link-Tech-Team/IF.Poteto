---
name: poteto-deploy
description: 用 Poteto CLI 把现有应用目录预检并发布到 Poteto 的 HTTPS 预览或用户明确授权的正式版本。适用于用户指定 Poteto 的静态站、Node 应用、Dockerfile 项目，以及需要数据库或持久文件卷的动态应用。
---

# 用 Poteto 发布应用

默认交付一个已通过检查的 HTTPS 预览链接；只有用户明确要求正式发布时，才使用下方生产流程。使用用户选定的应用目录和 Poteto 项目；不要为了发布重排项目，也不要擅自改动生产发布、域名或数据资源。

## 安装与凭据

如果没有可用的 Poteto 0.25.0 或更新版本，从官方地址安装。需要 Python 3.10+，不需要管理员权限。安装到用户路径，或为任务设置独立的 `POTETO_INSTALL_DIR`，用该目录下的 `poteto` 执行后续命令。

```sh
curl -fsSL https://poteto.iflink.tech/install.sh | sh
```

Windows 使用 PowerShell 7+：

```powershell
irm https://poteto.iflink.tech/install.ps1 | iex
```

默认可执行文件：macOS/Linux 为 `$HOME/.local/bin/poteto`；Windows 为 `$env:LOCALAPPDATA\Programs\Poteto\bin\poteto.cmd`，安装器会添加用户 PATH。运行 `poteto --version` 确认可用。

- 用户可用 `poteto login` 在浏览器完成 IF.Link 登录。使用指定的凭据文件时，通过 `POTETO_TOKEN_FILE` 传入路径。不要索要或输出 token 内容，不要将凭据复制到上传目录。
- 用 `poteto doctor` 核对项目和权限。仅接受有目标项目和所需环境权限的凭据；不要为自动化改用管理员凭据或自行扩大权限。新版 `token create-preview` / `create-production` 生成的文件和 IF.Link 登录文件均绑定项目；旧的手动 token 需加 `--project "$PROJECT_ID"`。
- 重复使用同一目录时，可运行 `poteto link "$APP_DIR" --project "$PROJECT_ID"` 保存项目与 API 地址；`.poteto/` 不保存 token，也不会上传。`poteto unlink "$APP_DIR"` 只解除本地绑定，不删除服务器项目。

多项目用户应把工作区管理凭据留在自己电脑：用户用 `poteto login --production --manage-workspace --output /secure/owner.json` 登录后，可创建项目并用 `poteto token create-preview --project PROJECT_ID --name my-agent --output /secure/agent.json` 签发单项目凭据。Agent 使用后者；不要把 `credential_scope: "workspace"` 的凭据当作普通发布凭据。只有用户明确批准正式发布，才使用相应项目的 `create-production` 凭据。签发有效期不超过所有者当前凭据，`token list` / `token revoke ID` 可查看和撤销；不要为延长有效期自行重新授权。

## 预检 → 预览 → 验证

```sh
poteto plan "$APP_DIR" --preview --json
poteto plan "$APP_DIR" --remote --project "$PROJECT_ID" --preview --json
poteto deploy "$APP_DIR" --remote-build --project "$PROJECT_ID" --preview --url-only
```

先确认 `plan` 返回 `ok: true`，检查 `runtime`、`public_directory` 和构建/启动命令；如果需要 `--config`，在两个命令上用同一个文件。确认是应用目录或成品目录，而不是包含其他项目或私有文件的上层目录。本地预检不执行构建，也不需要登录。

**默认使用平台 CI，不要求用户安装 Docker。** `--remote-build` 先检查权限、配额和绑定，再上传源码；托管平台在 OVH Kubernetes 的一次性 gVisor 隔离任务中执行 npm 或 Dockerfile，运行时变量、部署 token 和 Kubernetes 凭据不进入构建环境。成品回传南京后运行，数据库和文件卷仍在南京。独立部署也可保留 KVM CI 后端。个人项目不加构建选项时也默认用平台 CI。`doctor` 的 `capabilities.platform_builds.enabled` 表示服务端能力。平台不支持时说明缺项，不擅自更换平台或扩大权限。

用户明确选择本机构建时用 `--local-build`；静态项目需要本地 npm，Node/Dockerfile 需要 Docker Engine API 1.48+ 和 Buildx。该模式失败不自动切换平台构建。两种模式与 `--prebuilt` / `--prebuilt-image` 互斥。Dockerfile 中的应用文件须可被 UID 10001 读取；不要放在运行时会覆盖的 `/tmp`，根文件系统为只读。保留用户的构建选择。

**已有静态成品直接上传；需要构建时可选平台 CI。** 对可信的 npm 项目，`poteto build` 会按锁文件安装依赖并执行项目的构建脚本。Vite 需要时在构建命令上加 `--preset vite`；其他静态 npm 项目可在 `poteto.json` 指定 `build_command` 和 `output_directory`。构建和预检不需要登录，不要把私密配置编进浏览器资产。

```sh
poteto build "$APP_DIR"
poteto plan "$APP_DIR" --prebuilt --remote --project "$PROJECT_ID" --preview --json
poteto deploy "$APP_DIR" --prebuilt --project "$PROJECT_ID" --preview --url-only
```

已有含 `index.html` 的静态成品（例如 `dist/`）时，可以直接部署该目录。如果用 `--prebuilt`，先运行 `poteto build dist/` 生成归档，再对同一个 `dist/` 执行上面的预检和部署命令；`--prebuilt` 不会现场打包。

平台构建使用持久化 FIFO 队列，一次一个，最多接受 64 条源码发布；`poteto queue` 查看当前项目队列，`inspect` 显示位置。队列中可用 `poteto cancel ID` 取消自己的发布。就绪静态成品不被构建队列阻塞。同一账号只有一个并发发布槽时，串行执行多条部署：等上一条返回就绪链接，再预检和部署下一条。遇到并发 429 时查看 `poteto usage` 和正在运行的发布，不重复提交。

托管 CI 空闲时可缩到零节点，首个构建会等待节点启动和 gVisor 初始化。这不会停止南京的已发布应用；用同一发布 ID 查看队列和日志，不重复创建部署，也不自行切换构建方式。

**动态应用分步构建时：** `poteto build "$APP_DIR"` 可构建 Node 或 Dockerfile 项目；已有可信镜像时用 `poteto build "$APP_DIR" --from-image "$IMAGE"`，不会重建。对同一个应用目录，在 `plan` 和 `deploy` 上都传 `--prebuilt-image "$APP_DIR/.poteto/image.tar.gz"`，预检加 `--remote --project "$PROJECT_ID"`，并继续用 `--preview`。镜像上限为压缩 128 MiB、展开 512 MiB；Next.js 等框架优先用多阶段 Dockerfile 和 standalone 产物。不要把凭据、运行时密钥或数据库内容打进镜像。先以 `poteto doctor` / 远端预检确认项目能力；新版新注册个人项目可默认接收镜像，旧托管项目仍按原开通策略。未开通时说明缺项，不反复提交。

远端预检的 `runtime_driver: "gvisor"` 表示运行阶段使用隔离容器、不使用租户 VM；构建后端独立选择，预构建镜像无需执行 CI。新个人项目默认可用，运行内存至少 256 MiB；支持原生数据库的平台还可绑定预览 PostgreSQL 并执行迁移；IF.Link 托管平台的个人项目也可按需创建持久卷。旧托管项目仍沿用原有运行通道和开通规则。新个人项目默认休眠，旧托管项目需开通 `sandbox_sleep_projects`；`sleep: true` 会由 Sablier 在空闲后停止、访问时等待健康检查再唤醒。沿用应用的实际需求，不为选用此通道删除数据绑定。配额满或隔离启动失败时处理错误，不退回无隔离运行。

- Node 源码构建需要 npm 锁文件。动态应用须监听 `0.0.0.0` 上平台提供的 `PORT`；非 npm 构建可以使用 Dockerfile。预览数据库或卷由项目所有者预先创建和授权，沿用已有绑定。
- CLI 会自动分片上传，并在当前应用的 `.poteto/` 保存不含凭据的待上传成品。若上传中断，在同一目录执行 `poteto deploy . --project "$PROJECT_ID" --resume <发布 ID>`，沿用输出中的 ID；不要重新构建、添加 `--local-build`、更换目标或创建另一个发布。收到服务端已入队确认后，本地待上传副本会自动删除。对 EdgeOne 522/524 和短暂断线查询已确认偏移后有限重试；证书验证或权限错误不会重试。
- 平台源码预检预留归一化镜像上限 516 MiB，完成后按实际大小记账；镜像远端预检会把上传包、解开外层归档后的文件和预计归一化镜像一起计入账号制品存储。读 `remote.storage.required_bytes` 和 `remaining_after_deploy_estimate`；存储 429 会给出缺口，在上传前缩小镜像或请管理员增加额度。新个人账号默认 1 GiB 制品总额度；托管平台的现有启用 IF.Link 个人账号也已提升到至少 1 GiB，更高额度保留。单镜像限制仍是压缩 128 MiB、展开 512 MiB。
- 预检失败时按 JSON 的 `error.code` 和 `error.message` 处理；不要绕过预检或改用生产发布。上传后失败时用 `poteto deployments --project "$PROJECT_ID"` 和 `poteto logs <发布 ID>` 定位，不盲目重复创建发布。

只在 `deploy` 成功且返回的 HTTPS 地址可访问后，才交付预览链接。验证首页或应用实际配置的健康检查路径；验证共享数据时优先使用只读请求。不要把 token 或环境变量值放进回复。

后续用 `poteto inspect <预览 URL>` 查看同一个部署，用 `poteto logs <预览 URL>` 查看日志，加 `--follow` 可在构建过程中持续查看输出，用 `poteto ls` 列出当前项目发布。预览任务始终使用 `--preview`；不得为了绕过预览权限改用 `--prod`。明确要求正式发布时使用下方流程。

排查已部署应用的 stdout/stderr 用 `poteto logs <预览 URL> --runtime`；持续观察加 `--follow --timeout 60`，不要无限挂起 Agent。加 `--jsonl` 可逐条解析游标，断线后用同一部署的 `--after <cursor>` 续读；`--tail 0` 从新日志开始。读取不会唤醒休眠应用。平台只保留最多 200 条 / 64 KiB，出现 gap 表示日志已轮转或窗口已过，不要把缺失输出解释为没有错误。

Next.js / Vite 项目可在预检和部署时同时加 `--preset nextjs` / `--preset vite`，或在 `poteto.json` 指定 `preset`。保留已有目录和锁文件。平台构建用 `--remote-build`，用户选定本机构建时保留 `--local-build`。预览变量操作需用户已授予的 `previews:env` 或管理凭据 `env:write`，不要擅自扩权；`poteto redeploy <预览 URL> --preview --url-only` 使用已保存的构建方式，预构建镜像复用成品，源码发布会沿用保存的构建方式重建。请求中断时沿用 stderr 中的 `--request-id`，不要重新生成请求。

## 项目固定地址

项目支持固定前缀，例如 `my-blog.page.iflink.tech`。用 `poteto project alias` 查看；在用户授权命名后，用项目管理凭据执行 `poteto project alias my-blog`，指定其它项目时加 `--project PROJECT_ID`，移除用 `--remove`。普通预览或正式部署凭据不含项目管理权限，不能修改别名；需要用户自行用 `poteto login --production --manage-project` 授权管理，不能为设置别名擅自提升权限或发布生产版本。

别名只跟随该项目的正式版本；没有正式版本时保留名字但不接流量。设置不会把预览变成生产，更新、回滚不需改别名。原 `app-项目ID` 和随机预览地址不变；路由同步通常需数秒，返回配置后还要实际访问 HTTPS 验证。名字为 3–48 位小写字母、数字、连字符，字母开头，不以连字符结尾，平台保留名称不可用。改名或移除后的旧名仍归原项目保留，避免旧链接被别的用户接管。

## 私有预览访问

私有预览使用独立访问密钥，不接受部署 token 作为网站密码。只有用户明确要求保护预览且提供项目管理权限时，才运行 `poteto protection enable --output /secure/reviewer.poteto-key`，等 `protected: true` 再宣称生效；失败时查看任务并用 `protection retry`，不要回退为公开分享。保护覆盖该项目的现有和未来预览，稳定生产地址不变。

验证受保护页面时使用 `poteto fetch PREVIEW_URL --access-key-file /secure/reviewer.poteto-key`，同时保留原项目级 Agent 凭据；不要输出密钥或复制到应用目录。访问密钥文件绑定项目和 API，`.poteto-key` 后缀会被源码上传和 Poteto 本地构建排除；预制镜像仍需确认没有嵌入凭据。浏览器访问会提示输入密钥。用户要求撤销共享时可旋转密钥或关闭保护；关闭会公开预览，需明确授权。不要用旋转密钥解决普通部署问题。

## 配额不足时先查看占用

`poteto usage --project "$PROJECT_ID" --json` 返回实际用于准入的空间、运行资源和并发额度预留，以及当前凭据可见的项目版本；不是实时 CPU/RSS，休眠仍保留唤醒额度。空间或资源不足时先据此定位，不重复创建部署。

动态应用必须同时满足账号、整个平台和共享沙箱池的预算；数据库也占用运行额度，静态成品不占动态沙箱额度。启用旧 VM 整机记账的平台会按每个旧账号的整台 VM 预留资源，所以平台总额不一定等于应用配额之和。不要为绕过 429 降低应用实际所需内存、停止别人的应用或改用管理员凭据。

`poteto prune --project "$PROJECT_ID" --json` 只预览清理候选，默认保留最新三个就绪预览和最近七天的版本；生产、曾用于发布/回滚的版本、绑定数据库或卷的预览不会入选。删除须取得用户对具体 ID 的授权，再用同一筛选条件执行 `poteto prune --project "$PROJECT_ID" --yes --ids ID1 ID2 --json`。中断后重复原 ID 列表，不扩大选择。部署专用 token 没有清理权限；不要擅自扩权或替用户启用 `login --manage-previews`，应由用户使用管理凭据执行。

`poteto retention status --project "$PROJECT_ID" --json` 可检查自动保留策略和最近任务。默认关闭；`retention set --older-than-days 7 --keep 3` 也只是预检。只有用户明确授权持续清理该项目的过期预览时，才可用项目管理凭据加 `--yes` 保存；一次性删除几个 ID 的授权不能用来启用自动策略。策略保留至少一个就绪预览，沿用生产、回滚历史、数据绑定保护。删除不可恢复；失败任务应检查后按原 ID 手动重试。`retention disable` 阻止尚未开始的清理，已开始的删除会安全完成。

新个人项目若显示 `preview_mode: "isolated"`，可直接接收静态成品、预构建镜像；平台启用 `platform_builds` 时也接受 Node、Dockerfile 和静态源码，由隔离 CI 构建，不使用发布宿主机 Docker 或租户 VM。镜像默认 256 MiB、0.1 vCPU、自动休眠；以远端预检的 `configuration` 为准，保留用户显式配置。数据库能力以 `capabilities.preview_database` 和远端预检为准；持久卷看 `capabilities.persistent_volume`。出站网络默认关闭；需要外部 API、数据库或文件卷时按下方对应流程处理，不要为通过预检移除真实绑定。


## 外部 API 和预览环境变量

`poteto doctor` 的 `capabilities.preview_environment` 与 `web_egress` 区分已有权限和平台支持。普通部署 token 不自动拥有这些权限。用户需要时可自行执行 `poteto login --manage-env --allow-web`；不代替用户扩大授权。

使用已有的预览环境权限，以目录外文件、标准输入或隐藏交互设置值，例如 `poteto env set API_KEY --file /secure/api-key.txt --target preview`。只检查返回的变量名，不读取、输出或编进镜像；变更仅用于新部署。获得部署权限的应用代码能使用对应运行时变量，因此不能把不可信代码与敏感运行时值混用。

只有需求包含调用外部服务、平台已启用且 token 有 `previews:web` 时，才在动态应用配置中设置 `"outbound_network": "web"`，然后重新预检。它允许公共 IPv4 HTTP/HTTPS（80/443）及指定 DNS，不允许内网、云元数据、任意端口、IPv6或其他沙箱。它不是域名白名单。缺少权限或网络能力时说明缺项，不改用管理 token、不移除真实需求后宣称完成。


## 原生预览数据库与迁移

`capabilities.preview_database` 表示服务器支持个人项目的原生 PostgreSQL。创建、删除或备份数据需要用户明确授予 `previews:data`，可由用户执行 `poteto login --manage-data`；不要自行扩大 Agent 权限。已有数据库绑定可供部署 token 使用。创建时必须指定 `poteto database create --stage preview`，默认阶段仍是生产；用 `database list` 等待 `ready` 后，把返回 ID 写入 `poteto.json` 的 `database_id`。不要读取或复制平台生成的 `DATABASE_URL`。

迁移用 `migration_command`，例如 `node migrate.mjs`；先确认脚本和镜像中有对应依赖。平台在独立 gVisor 容器中执行，只有该数据库的网络权限，最长 300 秒。失败时查看日志并修复，不盲目重试或删除数据库；已提交的 SQL 不会自动回滚。新发布会执行新迁移，脚本应可重复且向后兼容。应用仍可休眠，数据库保留运行和数据。

删除单条预览不会删除数据库。数据库删除需要先移除所有绑定发布，再明确执行 `database delete ID --destroy-data`；必须取得用户对具体数据的删除授权。

## 持久文件卷

IF.Link 托管平台的所有个人项目都可以自行创建持久卷，无需申请白名单。照片、附件等需要留存的文件写到 `PAAS_DATA_DIR`（`/data`），不要写进只读根文件系统、镜像或临时的 `/tmp`。每个项目每个环境可有一块 1 GiB 卷，仍受账号和平台容量限制。CI 构建不会挂载卷。

先用 `poteto doctor` 核对项目、`capabilities.persistent_volume.enabled` 和 `authorized`。已有同环境的卷就沿用；没有时，由用户授予预览数据权限（`poteto login --manage-data`），再运行：

```sh
poteto volume create --stage preview
poteto volume list
```

等状态变为 `ready`，把卷 ID 写入 `poteto.json` 的 `volume_id`，再预检并发布。普通发布 token 可以绑定已有卷，不能创建或删除卷。正式环境用具备存储管理权限的生产凭据（`poteto login --production --manage-project`），单独创建 `--stage production` 的卷，不能复用预览卷。

部署使用同一块卷的新版本时，旧版本先停止并卸载，再启动新版本，可能短暂中断；旧预览不再提供该卷的服务。唤醒、重启、删除发布不删文件，回滚只换代码，不回滚文件。删除数据须单独授权，先移除所有绑定版本，再用 `volume delete ID --destroy-data`。

## 加密备份与迁移

只有用户要求备份或迁移时，才执行这条路径。预览导出需要该项目的预览环境权限，包含数据库或卷时还需数据权限：

```sh
poteto export create "$PROJECT_ID" --deployment "$PREVIEW_ID" --recipient "$AGE_PUBLIC_KEY"
poteto export download "$EXPORT_ID" --output /secure/preview.zip.age
poteto import create "$EMPTY_PROJECT_ID" /secure/preview.zip.age --identity /secure/age-key.txt --preview
```

有卷时先访问应用唤醒休眠的写入版本，再给 `export create` 加 `--quiesce`；导出会短暂暂停写入。导入到空的个人项目时，平台会创建新卷并重新绑定。用实际文件内容验证恢复。

分片传输遇到短暂断线会先核对服务端已提交偏移再有限重试；仍失败时按错误中的 ID 执行 `import resume`，沿用同一加密包和身份文件，不重新创建导入。

接收方必须是已授权的空个人预览项目。身份私钥和加密包放在上传目录之外；不要输出私钥、环境值或数据库内容。导入会创建新数据库绑定，保留原数据并跳过已应用迁移。访问导入后的页面验证实际数据，同时确认源应用未改变；不能只凭任务完成就宣称恢复成功。

导入失败先检查状态。用户同意放弃该导入后，可用 `poteto import delete "$IMPORT_ID" --destroy-data` 清理仅由它创建的资源，保持目标项目可复用。中断后重试同一操作，不扩大删除范围。


## 用户明确要求正式发布时

先用 `poteto doctor` 确认 `capabilities.production.enabled` 与 `authorized`，并核对目标项目。没有权限时请用户选择是否以 `poteto login --production --output /secure/production.json` 单独授权，不自行重新登录或换用管理员 token。生产凭据允许该项目的发布、回滚、清理非当前版本以及配置中显式申请的外网访问；环境、数据库、持久卷、备份和项目删除另需用户明确选择 `--manage-project`。它不授予账号管理、其他项目或 token 签发权。生产模式不能混用预览专用登录选项；保留原预览 Agent 凭据。

沿用前面平台构建、本地构建或预构建成品的选择，只将目标改为 `--prod`。平台构建可运行 `poteto deploy "$APP_DIR" --remote-build --prod --url-only`。Dockerfile 项目无需提前打包：

```sh
poteto plan "$APP_DIR" --prod --json
poteto deploy "$APP_DIR" --local-build --prod --url-only
```

如果已有构建成品，则使用：

```sh
poteto plan "$APP_DIR" --prebuilt-image "$IMAGE_ARCHIVE" --remote --project "$PROJECT_ID" --prod --json
poteto deploy "$APP_DIR" --prebuilt-image "$IMAGE_ARCHIVE" --project "$PROJECT_ID" --prod --url-only
```

静态成品使用 `--prebuilt`。确认健康检查成功，再验证返回的稳定生产 URL；`deploy --prod --url-only` 返回的是生产地址，不要误交付不可变版本地址。只在用户要求回滚时执行 `poteto rollback "$RELEASE_ID" --project "$PROJECT_ID"`，随后验证同一个生产地址。回滚只换代码和流量，不回滚数据库或卷里的文件，不擅自删除保留版本。

预览数据库和卷不能用于生产配置。用已授权管理凭据为生产创建独立资源，等待就绪后绑定对应的 ID。预览绑定了数据资源或两边环境变量不同，就重新发布生产版本，不直接 promote。迁移必须兼容旧版本；破坏性 SQL 需要单独确认。应用可以休眠，但数据库仍保留运行和数据。

备份正式项目时，`export create PROJECT --recipient AGE_PUBLIC_KEY` 不加 `--deployment`；正式恢复用 `import create EMPTY_PROJECT BUNDLE --identity KEY`，不加 `--preview`。需要已授权的项目管理凭据；含卷时加 `--quiesce`。正式包可能包含两种环境的变量、数据库和文件，应按敏感数据保护。恢复到空项目并验证数据后才交付地址，不覆盖已有生产项目。
