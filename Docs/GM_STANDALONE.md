# GM 已迁往独立仓库

本仓库仅维护游戏服务端，不再内嵌 GM Web 面板。现行推荐的一体化登录器、玩家网关与独立 Web GM 位于：

- **推荐现行工具链**：https://github.com/Cec1c/PurpleMagic （含玩家登录器、更新网关、独立 Web GM 与同代 PVF 索引部署）
- **独立 GM 历史仓库**：https://github.com/Cec1c/DNF90GM

安装与构建见对应仓库 README；旧部署迁移见 `DNF90GM` 的 `docs/MIGRATION.md` 或 `PurpleMagic` 的 `docs/DEPLOYMENT.zh-CN.md`。
服务端仅保留私有 `POST /api/game/admin` v1 契约、账号/角色初始化及游戏邮件/资产事务。
`signupbenefits` 保留原政策表、注册快照和入账回执，游戏不运行 GM 任务或福利扫描。

## 现有部署

仓库迁移本身不会改变正在运行的 GM 或数据库。旧 `gm_enabled=true` profile 在重新生成前会明确拒绝，避免静默丢失 GM 服务配置。
先按迁移说明保留 GM 配置、状态目录、MariaDB 福利记录和回退材料；迁出 GM 后，再移除游戏 profile 的 GM 设置。
游戏 profile 可独立设置 `player_admin_secret` 供外部管理工具调用；管理接口仍保持私有，不加入玩家网关。
不要删除旧福利表、发放回执或用空数据库替代原库。

## 本机单人环境（DNF90GM 独立进程）

本机（`S:\90cn`）已按独立 GM 方式接入，服务端不再内置网页 GM：

- 程序与配置：`S:\90cn\DNF90GM\DNF90GM.exe`、`S:\90cn\DNF90GM\runtime\gm.json`；管理台地址 `http://127.0.0.1:18112/`。
- 数据库位于 Docker 私有网络（`10.253.90.3:3306`），主机无法直连；容器 `dnf90gm-dbproxy`（alpine/socat）把 `127.0.0.1:3307` 转发到它，`gm.json` 的两个 DSN 都走该端口。
- 启动：双击 `S:\90cn\DNF90GM\START_GM.bat`（先确保代理容器在跑，再执行 `DNF90GM.exe --config runtime\gm.json --init-schema`）；停止：`STOP_GM.bat`。`--init-schema` 只补建缺失的 GM 表，可重复执行。
- 校验配置：`DNF90GM.exe --config runtime\gm.json --check`。
- 鉴权：`runtime\gm.json` 的 `gameToken` 必须与 `runtime\docker\instance.json` 的 `player_admin_secret` 完全一致；生成器会把它写成 `runtime\docker\server.env` 的 `DNFBRIDGE_PLAYER_ADMIN_SECRET`。改动后需重新执行 `DOCKER.bat up` 重建 server 容器才生效。
- 无令牌访问 `POST /api/game/admin` 返回 404 属预期（隐藏路由）；带正确令牌返回 200 与 `{"version":1,...}`。
- 若 `player_admin_secret` 缺失，GM 活动管理/在线查询提示“游戏活动接口不可用”，数据库类功能（账号、角色、邮件、物品发放）仍可用。
- 每次重启游戏服务后不需要重启 GM，但 GM 页面需刷新以读取新的在线状态。
- 更新服务端后 `DOCKER.bat up` 若报 `Existing runtime channel table differs or is missing`，说明运行目录里的频道表与仓库 120 频道基线不同：先备份并移出 `runtime\docker\data\channel.override.etc`，再显式执行 `DOCKER.bat up --channel-info "go-server\internal\services\dnfbridge\testdata\channel_info.etc"`（流程见 [CHANNEL_TABLE_DEPLOYMENT.md](CHANNEL_TABLE_DEPLOYMENT.md)）。2026-11-25 的旧表备份位于 `runtime\docker\backup\20261125-channel-migration`，不在活动路径内。
- 客户端与服务端一起更新时，`runtime\gm.json` 的 `pvfSha256` 必须同步改成本机实际加载的 `Script.pvf` 摘要，重启 GM 后确认 `item index ready items=<N>`；完整顺序见 [客户端与服务端更新手册](CLIENT_SERVER_UPDATE_PLAYBOOK.md)。2026-11-25 的 PVF 迁移备份位于 `runtime\docker\backup\20261125-pvf-migration`，同样不在活动路径内。
