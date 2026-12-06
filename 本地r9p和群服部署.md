# 本地 r9p 验证与腾讯云群服部署手册

本文分两段整理从 **r9p 局域网验证（ServerS5A3 + DNF90GM + PurpleMagic 网关/登录器自动更新）** 到 **腾讯云公网群服迁移上线** 的完整操作路径与避坑要点。

> 安全提示：所有真实密码、Token、DSN、签名私钥只保存在各主机忽略目录（`runtime/` 等），不写入本文或 Git 仓库。

---

## 第一段：本地 r9p 验证环境搭建（ServerS5A3 + DNF90GM + PurpleMagic 网关与更新验证）

### 1.1 局域网角色分工

| 主机 | 局域网 IP | 角色 |
| --- | --- | --- |
| `r9p`（Win10 + WSL2 + Docker Desktop） | `192.168.0.223` | 服务端宿主机：Docker 运行 `ServerS5A3` + `MariaDB 11.8`（全落盘 `E:\Docker\wsl`），源码与资源在 `E:\s5a4\` |
| `DESKTOP-Q3V4GL3`（Win 主力机） | `192.168.0.33` | 玩家客户端、浏览器操作 GM、以及后续 Windows 登录器构建机 |

**`ServerS5A3` 在 `r9p` 上的常规启停**（目录 `E:\s5a4\ServerS5A3`）：

```bat
DOCKER.bat status
DOCKER.bat logs
DOCKER.bat up
DOCKER.bat down
```

- 频道表基线：仓库自带 120 频道完整表 `go-server\internal\services\dnfbridge\testdata\channel_info.etc`（SHA256 `5630b099ef98e322806c35cec25be7c7aae699ebfbc8f16e60f1a70d12bfe7d7`）。
- 端口分布：
  - `127.0.0.1` 回环专用：`7001/tcp`（频道引导）、`17002/tcp`（账号与 `/api/game/admin`）、`18111/tcp`（内部管理）。
  - `192.168.0.223` 局域网直连：120 个游戏频道口（`10006..10508/tcp`）+ 组队 UDP 中继（`30000..30063/udp`）；`r9p` 已将有线网卡设为 `Private` 并放通 `LocalSubnet` 入站规则。

---

### 1.2 旧版 `DNF90GM`（快捷管理）与主力机 SSH 转发

- **推荐拓扑**：`DNF90GM` 直接运行在 `r9p`（紧贴 `MariaDB`、游戏 API 与本地 `Script.pvf`），主力机仅做 SSH 转发并用浏览器打开 `http://127.0.0.1:18112/`，**无需在主力机运行 `START_GM.bat`**。
- **`r9p` 侧配置要点**（`E:\s5a4\DNF90GM\runtime\gm.json`，保存为 **UTF-8 无 BOM**）：
  - 通过 `dnf90gm-dbproxy` 容器把 `servers5a3-local_private` 网络内的 `10.253.90.3:3306` 桥接到 `r9p` 的 `127.0.0.1:3307`。
  - `registrationDsn` / `repositoryDsn` 使用 `r9p` 上 `E:\s5a4\ServerS5A3\runtime\docker\instance.json` 里的 `database_password`，指向 `tcp(127.0.0.1:3307)/dnf_local`。
  - `pvfPath` 指向 `E:/s5a4/ServerS5A3/runtime/docker/data/Script.pvf`，`itemIndexPath` 指向 `E:/s5a4/DNF90GM/runtime/item-index.json`（避免直接拷主力机配置残留 `S:/90cn/...` 导致 `pvf load` 报错）。
  - `ServerS5A3` 的 `instance.json` 需配置 64 位十六进制 `player_admin_secret` 并执行 `DOCKER.bat up` 生效，再把同一密钥填入 `gm.json` 的 `gameToken`。
- **主力机（`DESKTOP`）SSH 转发命令**（同时支持本地游戏引导、账号 API、GM 网页）：
  ```text
  ssh -N -L 7001:127.0.0.1:7001 -L 17002:127.0.0.1:17002 -L 18112:127.0.0.1:18112 langgo@192.168.0.223
  ```
  *(如确实要在主力机本机跑 `DNF90GM.exe`，需额外转发 `-L 3307:127.0.0.1:3307` 且不要转发 `18112`，并同步 `r9p` 的数据库密码与 `gameToken`。)*

---

### 1.3 在 `r9p` 搭建 PurpleMagic 网关并验证“登录器自动更新客户端”

PurpleMagic 自托管包含 3 个常驻容器（`gateway` / `gm` / `edge`）和 1 个内容更新源：

| 组件 | 端口 | 职责 |
| --- | --- | --- |
| `gateway` (`PlayerGateway`) | `0.0.0.0:8443`（玩家 HTTPS）<br>`127.0.0.1:18444`（私有管理） | 账号注册/登录代理、签名 `bootstrap.json` 发布、登录器本体更新分发、数据库事务与福利回执 |
| `gm` (`GMService`) | `127.0.0.1:18080`（Web API）<br>`127.0.0.1:18081`（PVF 索引） | 新版 Web GM、PVF 离线索引、邮件队列与长期福利调度 |
| `edge` (`Nginx`) | `0.0.0.0:443` | 托管 GM 控制台（`/console/`）、Hub 管理接口（`/admin/`）与**同机内容更新源**（`/channels/`、`/blobs/{sha256}`）的 HTTPS |
| 内容更新源 | 复用 `edge` 的 HTTPS（同机共置） | 提供 `/channels/stable/manifest.signed.json` 与 `/blobs/{sha256}`（gzip 不可变块，支持 `HEAD/GET/Range 206`），不另开独立主机 |

> **环境建议**：PurpleMagic 官方 `deploy/selfhost/prepare.py` 与 `compose.yaml`（`network_mode: host`）为 Linux 设计。建议在 `r9p` 的 WSL2 中装一个轻量 Debian 12（落盘放 `E:\WSL\Debian12`）运行该套 Compose，使配置和命令与后续腾讯云 Linux 主机完全一致。同时需确保 `gateway` 可访问 MariaDB 与游戏 `17002`，并在需要严格准入时给 `ServerS5A3` 配置 `DNFBRIDGE_PLAYER_PROXY_SECRET`（≥32 字节）。

#### 验证操作 5 步走

1. **配置本地域名、自签 TLS 证书与 RSA 更新签名根**
   - 在测试 Windows 电脑的 `C:\Windows\System32\drivers\etc\hosts` 与 Debian 12 `/etc/hosts` 添加：
     ```text
     192.168.0.223 gm.purplemagic.test players.purplemagic.test
     ```
   - 生成覆盖两域名的自签 TLS 证书（并把公开证书 `local-tls.pem` 导入测试 Windows 的“受信任的根证书颁发机构”）：
     ```sh
     openssl req -x509 -newkey rsa:3072 -nodes -days 365 \
       -keyout runtime/launcher-input/local-tls-key.pem \
       -out runtime/launcher-input/local-tls.pem \
       -subj "/CN=players.purplemagic.test" \
       -addext "subjectAltName=DNS:players.purplemagic.test,DNS:gm.purplemagic.test" \
       -addext "basicConstraints=critical,CA:TRUE"
     ```
   - 生成本服更新签名 RSA 密钥对（私钥 `signing-key.pem` 仅留服务端 Hub，公钥 `update-public.pem` 打进登录器）：
     ```sh
     openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out runtime/launcher-input/signing-key.pem
     openssl pkey -in runtime/launcher-input/signing-key.pem -pubout -out runtime/launcher-input/update-public.pem
     ```

2. **生成网关与登录器共用的 `profile.json`**
   - 填写 `runtime/launcher-input/server.json`（`ApiUrl` 填 `https://players.purplemagic.test:8443`，`GameHost` 填 `192.168.0.223`，`BootstrapPort` 填 `7001`，`ChannelServerId` 填 `0`，需与服务端 `DNFBRIDGE_CHANNEL_ADVERTISE_SERVER_INDEX` 一致）。
   - 将配套 `DNF.exe` 和 `Script.pvf` 复制到 `runtime/client-input/`，运行：
     ```sh
     python3 scripts/prepare_launcher_profile.py \
       --connection runtime/launcher-input/server.json \
       --client runtime/client-input \
       --certificate runtime/launcher-input/local-tls.pem \
       --public-key runtime/launcher-input/update-public.pem \
       --output runtime/launcher-input/profile.json
     ```

3. **准备网关配置、建 6 类 PVF 索引并启动服务**
   - 按 `deploy/selfhost/settings.example.json` 填好 `runtime/selfhost-settings.json`，执行：
     ```sh
     python3 deploy/selfhost/prepare.py --settings runtime/selfhost-settings.json --output runtime/selfhost
     docker compose --env-file runtime/selfhost/compose.env -f deploy/selfhost/compose.yaml build
     for s in index-pvf index-items index-quests index-professions schema; do
       docker compose --env-file runtime/selfhost/compose.env -f deploy/selfhost/compose.yaml --profile setup run --rm "$s"
     done
     docker compose --env-file runtime/selfhost/compose.env -f deploy/selfhost/compose.yaml up -d gateway gm edge
     ```
   - 验收：`https://players.purplemagic.test:8443/api/status` 与 `/launcher/v2/bootstrap.json` 均返回成功；`https://gm.purplemagic.test/console/#query` 用生成的 `admin-token.txt` 能登录并搜索物品与账号。

4. **在 Windows 主力机打包登录器并跑只读探测**
   - 把 `profile.json` 放到 Windows 侧 `PurpleMagic\runtime\launcher-input\`，准备 `background.webp` 和 `announcement.webp`，构建：
     ```bat
     BUILD_FLUTTER.bat --flutter <flutter路径> --dotnet dotnet --profile-dir runtime/launcher-input --output dist/PurpleMagic-1.0.0
     BUILD_PORTABLE.bat --bundle dist/PurpleMagic-1.0.0.zip --output dist/PurpleMagic.exe --dotnet dotnet
     dotnet run --project launcher/Probe -- runtime/launcher-input/profile.json --channel-only
     ```
   - 确认 `Probe` 对证书固定、账号接口、频道握手与代表性游戏端口全部通过。

5. **验证两条自动更新闭环（单机同置模式，与后续 1 台 CVM 完全一致）**
   - **登录器自更新（App 通道）**：构建高版本号 `-app-update.zip`（勿传便携 EXE），经 Hub 私有接口 `POST /admin/api/bundle/<版本>` 上传发布 → 启动旧版登录器验证自动下载、替换并重启到新版。
   - **客户端资源更新（Content 通道：`DNF.exe` / `Script.pvf` / `dstr.dat` / `ImagePacks2/*.npk`）**：
     - 直接复用 `edge` Nginx 的 `443` 端口暴露静态只读目录 `runtime/selfhost/content-source/www/`（`/channels/` 返回 `no-store` 的 RSA-SHA256 PKCS#1 v1.5 签名清单，`/blobs/{64位hex}` 返回不可变 gzip 块并原生支持 `HEAD/GET/Range 206`），独立签名私钥 `content-source/signing-key.pem` 不挂载到 Nginx。
     - 启动时附带覆盖文件 `compose.content-source.yaml`（给 `edge` 只读挂载 `content-source/www:/srv/content-source:ro`，给 `gateway` 加 `extra_hosts` 以便本机检查来源）：
       ```sh
       docker compose --env-file runtime/selfhost/compose.env \
         -f deploy/selfhost/compose.yaml \
         -f runtime/selfhost/compose.content-source.yaml \
         up -d gateway gm edge
       ```
     - 日常更新客户端文件时运行 `runtime/selfhost/publish-content-source.py` 自动压缩生成不可变 blob、递增 `Sequence` 并重签 `manifest.signed.json`：
       ```sh
       python3 runtime/selfhost/publish-content-source.py \
         --channel stable --version "<版本号>" \
         --exe "/mnt/e/s5a4/assets/DNF.exe" \
         --pvf "/mnt/e/s5a4/assets/Script.pvf"
       ```
     - 在 GM 控制台“公告与下载源”选择已配置的来源（如 `r9p-local` / `https://gm.purplemagic.test`）→ 检查来源生成候选 → 确认兼容后发布。
     - 使用放有旧版 `DNF.exe` 或旧版 `Script.pvf` 的隔离客户端目录打开登录器：验证自动下载、原子替换、SHA256 校验、版本标识更新；二次检查下载计划必须为 **0 项**；随后登录进城实测。

---

## 第二段：迁移至腾讯云开群服（公网部署与零返工切换）

在 `r9p` 跑通上述完整闭环后，迁移到腾讯云 Linux 服务器（CVM / 轻量）按下列步骤执行即可，无需重新设计架构。

### 2.1 服务端 `ServerS5A3` 公网配置

1. 在腾讯云 Linux 主机拉取权威源码（`https://github.com/Cec1c/ServerS5A3.git` `master`），记录拉取前后 SHA，运行 `python3 scripts/check_channel_table.py` 校验 120 频道基线。
2. 构建并准备配置时，**保留私网网卡地址作为 `--host-ip`，并显式传入腾讯云公网 IPv4 作为 `--public-host`**：
   ```sh
   sh deploy/docker/manage.sh build
   sh deploy/docker/manage.sh prepare \
     --pvf "/srv/dnf-assets/Script.pvf" \
     --channel-info "go-server/internal/services/dnfbridge/testdata/channel_info.etc" \
     --host-ip <腾讯云内网IP> \
     --public-host <腾讯云公网IP>
   ```
   - 确认 `runtime/docker/instance.json` 中 `joust_event_enabled` 为 `false`，并配置强随机 `player_admin_secret` 与 `DNFBRIDGE_PLAYER_PROXY_SECRET`（均 ≥32 字节）后执行 `sh deploy/docker/manage.sh up`。
   - 原生频道引导口（`BootstrapPort`）若供外网客户端直连，需确保绑定并映射到玩家可达地址；账号 API（`17002`）与内部管理（`18111`）始终保持仅监听 `127.0.0.1`，由 PurpleMagic 网关代理或本机访问。

### 2.2 腾讯云安全组与端口收敛

| 端口 / 协议 | 是否对公网放行 | 用途 |
| --- | --- | --- |
| `443/tcp` | 按需放行（建议限管理员 IP 或强 Token） | PurpleMagic Nginx（GM Web `/console/` + Hub `/admin/`） |
| `8443/tcp` | **放行（玩家）** | `PlayerGateway` HTTPS（注册、登录、签名 `bootstrap.json`、下载入口） |
| `10006..10508/tcp`（120 频道实际端口） | **放行（玩家）** | `ServerS5A3` 游戏频道 TCP 直连 |
| `BootstrapPort/tcp` | **放行（玩家）** | 原生频道目录引导口 |
| `30000..30063/udp` | **放行（玩家）** | 嵌入式组队 UDP 中继 |
| `3306` / `17002` / `18080` / `18081` / `18111` / `18444` | **严格禁止公网放行** | 数据库、游戏内部接口、GM/PVF 私有管理通道（仅 `127.0.0.1` 或 SSH 隧道） |

### 2.3 域名、正式证书与下载源选型

- **正式域名与证书**：准备两个正式域名（如 `gm.<你的域名>` 与 `players.<你的域名>`）及正规 CA 签发的完整证书链（叶证书在前）。
  - 注意：`PurpleMagic` 登录器对 `players` 域名的叶证书做 `CertificateSha256` 固定，换证书会改变指纹，建议预留换证窗口或提前通过登录器自更新推送新证书指纹。
- **公网内容下载源（单 CVM 共置，无需额外买机）**：
  - **方案 A（单 CVM 最简，直接沿用 `r9p` 同构方案）**：继续由同一台 CVM 的 `edge` Nginx 在 `443` 端口托管 `/channels/` 与 `/blobs/{sha256}`（使用 `publish-content-source.py` 生成 gzip 压缩块，`DNF.exe` 约压缩至 33%）；公网环境建议把更新源挂在独立子域名（如 `updates.<你的域名>`，同一台 CVM 的同一个 Nginx 新增一个 `server` 块即可）以便日后把 GM 后台 `gm.<你的域名>` 限管理员 IP 时不影响玩家下载更新。
  - **方案 B（带宽敏感时再升级，零改登录器）**：后续玩家增多、CVM 带宽吃紧时，直接把 `content-source/www/` 同步到腾讯云 COS + CDN，在 GM 后台把来源地址切换到 CDN 域名并发布一次即可，无需重新打包登录器。

### 2.4 数据与密钥整体迁移清单

若需要把本地测试/已有存档与运营数据平滑带到腾讯云，成套备份并恢复以下内容（备份前暂停管理写入）：

1. **MariaDB 完整逻辑备份**（`mariadb-dump`）：包含玩家存档、账号表、福利规则及永久领取回执表，导入新库后再启动服务。
2. **PurpleMagic 持久目录与信任根**：
   - `runtime/selfhost/private/signing-key.pem`（更新签名私钥；保留它可维持签名信任根和递增序列）
   - `runtime/selfhost/gm/`（管理会话与持久邮件队列）
   - `runtime/selfhost/hub/` 与 `releases/`（签名发布状态、公告、已发布包）
   - `assets/Script.pvf`（与客户端完全一致的 SHA256，并在新机重新运行 4 条离线索引命令校验）
3. **重生成正式版 `profile.json` 并打包群服登录器**：
   - 修改 `server.json` 为正式 `ApiUrl`（`https://players.<你的域名>:8443`）与腾讯云公网 `GameHost`，传入正式玩家 TLS 证书链，重新运行 `prepare_launcher_profile.py`。
   - 在 Windows 构建机重新执行 `BUILD_FLUTTER.bat` 与 `BUILD_PORTABLE.bat`，产出正式群服版 `PurpleMagic.exe` 分发给群友。

### 2.5 群服开服前最终验收清单

1. **外网可达性**：从手机热点或其他外网环境运行 `dotnet run --project launcher/Probe -- <正式profile.json> --channel-only`，确认 TLS 指纹、账号状态、频道目录与游戏端口全部通过。
2. **下载与更新验哈**：在独立空目录用正式版 `PurpleMagic.exe` 走一遍完整下载/更新，核对签名序列、文件长度和 SHA256；再次检查更新计划为 **0 项下载**。
3. **频道与活动状态读回**：确认线上容器挂载的 `channel.override.etc` 摘要为统一 120 频道基线，`joust_event_enabled=false`、`joust_event_catalog_includes_2365=false`。
4. **实机游戏验收**：外网实测注册/登录（确认服务端日志 `account_from_token=true`）、建角进城、普通/团队频道切换、组队副本及 GM 查人/发邮件/福利去重回执正常。
