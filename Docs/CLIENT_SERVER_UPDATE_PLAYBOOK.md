# 服务端与客户端一起更新时的手动处理手册

本手册针对本机 Docker 本地测试环境：`ServerS5A3`（Docker Linux 服务端）+ 独立 GM（`DNF90GM`）+ `S:\90cn\新客户端\client`。
官方或私服整体更新客户端后，按本手册顺序处理，可保持**同一个客户端目录**既能连本机 `ServerS5A3`，也能继续用 Flutter 启动器连原服。

## 三条硬约束

| 约束 | 原因 |
| --- | --- |
| 不改 `新客户端\client` 里的 `DNF.exe`、`Script.pvf`、DLL | 该客户端自带 ac-v1 启动协议和反外挂，改动文件后原服会判定客户端损坏；本手册只动服务端 |
| 服务端 PVF 必须与客户端 PVF 逐字节相同 | `deploy/windows/local_client.py` 会用客户端 `Script.pvf` 摘要比对 `runtime/docker/data/manifest.json` 的 `pvf_sha256` |
| 频道表与 PVF 分开维护 | `runtime/docker/data/channel.override.etc` 是独立的 120 频道基线（`5630b099…bfe7d7`），换 PVF 不得覆盖它，见[频道表部署](CHANNEL_TABLE_DEPLOYMENT.md) |

指纹一共有三处，必须同时指向同一套客户端，否则登录会在不同阶段被拒：

| 位置 | 字段 | 作用 |
| --- | --- | --- |
| `deploy/windows/local_client.py` | `SUPPORTED_EXE` | 启动器接受的 `DNF.exe` SHA256 |
| `runtime/docker/data/manifest.json` | `pvf_sha256` | 服务端当前 PVF 摘要，启动器用它校验客户端 PVF |
| `S:\90cn\DNF90GM\runtime\gm.json` | `pvfSha256` | GM 道具索引所依据的 PVF 摘要 |

## 一键脚本：备份 + 三处指纹对齐

`BACKUP_AND_UPDATE_DNFEXE_PVF.bat`（实现为 `deploy/windows/backup_and_update_dnfexe_pvf.py`）把第 0 步备份、第 3 步换 PVF、第 6 步白名单、第 7 步 GM 摘要合成一次运行；加 `--deploy` 时再执行第 4 步的容器切换：

```powershell
cd 'S:\90cn\ServerS5A3'
.\BACKUP_AND_UPDATE_DNFEXE_PVF.bat --check    # 只比对三处指纹，不写任何文件
.\BACKUP_AND_UPDATE_DNFEXE_PVF.bat            # 备份 + prepare 对齐（不重启容器）
.\BACKUP_AND_UPDATE_DNFEXE_PVF.bat --deploy   # 再加 manage.py up、docker restart，等 healthy
```

- 默认只读客户端目录；需要先用新客户端覆盖时才给 `--source-dir <目录>`，脚本会先备份成对的 `DNF.exe`/`Script.pvf` 再复制，`DNF.exe` 正在运行则直接拒绝。
- 服务端 PVF 仅在文件或 `manifest.json` 摘要不一致时重新 `prepare`，`prepare`/`up` 同样不带 `--client-dir`。PVF 走绑定挂载，`compose up` 未必重建容器，因此 `--deploy` 在 `up` 之后仍执行 `docker restart` 并等到 `healthy`；已对齐时也只重启，不重跑 `prepare`。
- 新 EXE 未登记时自动以 `"off"` 写入 `BUFF_GROUP_CLIENTS`；已有登记不会被默认值改写，确认 Buff 组协议后才用 `--buff-group-sync on|off` 显式改写该条（注释保留）。已由 `RAID_SHOP_CLIENTS`/`TAG_BUFF_CLIENTS`/`WEDDING_FEMALE_CLIENTS` 合并成 `"on"` 的客户端不再插入显式条目：脚本按 `manage.py` 真实解析结果判断，`--buff-group-sync` 想改成别的值时直接报错，避免写出被合并覆盖、与运行行为不符的假条目。
- **EXE、PVF 与界面 NPK 必须同代**：客户端 `ImagePacks2` 里的私有 NPK（例如 11/27 的 `sprite_worldmap_selectdungeonslot_superekern.NPK`、11/29 的 `sprite_interface2_ui_skillshop.NPK`）晚于公开 V217 的 11/23 构建，只把 EXE/PVF 对齐到公开摘要会出现界面错位、艾肯只剩 1 张图。公开 V217 的 PVF 是私有累计 PVF 的真子集（少 43,445 条，含 `worldmap/*.wdm` 槽位定义），换回前先确认整组资源同代。
- 需要回到某一对已备份的客户端时，把两个文件按原名放进一个目录，再用 `--source-dir` 回装；工具照常先备份当前一对，再改三处指纹。2026-12-01 就是这样回装 11/30 私有累计对（`38be38e7…` + `57ebdaed…`）：

```powershell
.\BACKUP_AND_UPDATE_DNFEXE_PVF.bat --source-dir 'S:\90cn\ServerS5A3\runtime\staging\20261201-1130-pair' --deploy
```

  回装同样受 `DNF.exe` 正在运行即拒绝、服务端 PVF/manifest 摘要不一致才重新 `prepare` 的约束；`--source-dir` 目录里只需要 `DNF.exe` 和 `Script.pvf` 两个文件。`gm.json` 摘要沿用文件里原有的大小写风格（GM 写大写就不改写成小写）。备份集合含 `channel.override.etc`/`channel_info.etc`，`prepare` 中途失败时 PVF 与频道表一起回滚，不留「频道表被改成 PVF 提取结果」的死状态。`--check` 发现差异时返回码为 1，可直接用于脚本判断；带参数运行时不会停在 `pause`。

脚本不替代第 1、2 步（确认客户端可用、`git pull` + `DOCKER.bat build`），也不替代第 5、8 步的读回核对与游戏内验收。

## 第 0 步：更新前备份

备份目录沿用「日期-事项」命名，例如 `runtime\docker\backup\20261127-pvf-migration`。以下命令在 PowerShell 中执行：

```powershell
$b = 'S:\90cn\ServerS5A3\runtime\docker\backup\20261127-pvf-migration'
New-Item -ItemType Directory -Path $b -Force | Out-Null
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\data\Script.pvf'   (Join-Path $b 'Script.pvf.old') -Force
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\data\manifest.json' $b -Force
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\instance.json'      $b -Force
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\server.env'         $b -Force
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\compose.json'       $b -Force
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\data\channel.override.etc' $b -Force
Copy-Item 'S:\90cn\DNF90GM\runtime\gm.json'                      $b -Force
Get-FileHash -Algorithm SHA256 (Join-Path $b 'Script.pvf.old') | Select-Object -ExpandProperty Hash
```

`Script.pvf` 有 120–130 MB，复制只要数秒；把这个旧摘要写进备份目录的 `README.md`，回滚时要用。
数据库在 Docker 卷 `servers5a3-local_database`，不参与本流程，也不要为了更新删除它。

## 第 1 步：记录新客户端的指纹

```powershell
Get-FileHash -Algorithm SHA256 'S:\90cn\新客户端\client\DNF.exe'    | Select-Object -ExpandProperty Hash
Get-FileHash -Algorithm SHA256 'S:\90cn\新客户端\client\Script.pvf' | Select-Object -ExpandProperty Hash
```

PowerShell 显示大写，写进仓库时统一用小写。先确认这个客户端能被原服正常启动；客户端自己都进不去原服时，先解决客户端问题，不要动服务端。

## 第 2 步：更新服务端代码并重建镜像

```powershell
cd 'S:\90cn\ServerS5A3'
git pull
.\DOCKER.bat build
```

- PVF 没变时，这一步之后直接 `.\DOCKER.bat up` 即可，不需要重做第 3 步（但仍要按第 4 步重启容器）。
- `git pull` 可能带来新的统一频道表基线。若之后 `up` 报频道表不一致，按[频道表部署](CHANNEL_TABLE_DEPLOYMENT.md)迁移，**不要**用 PVF 内置目录替代。

## 第 3 步：把服务端 PVF 换成客户端这一份

`prepare` 仅在目标 PVF 不存在时才复制；已存在且摘要不同会直接拒绝（`Existing PVF differs; back it up and explicitly remove the old copy first`）。
所以顺序必须是「先备份（第 0 步）→ 移走旧文件 → 再 `up`」：

```powershell
Remove-Item -LiteralPath 'S:\90cn\ServerS5A3\runtime\docker\data\Script.pvf'
cd 'S:\90cn\ServerS5A3'
.\DOCKER.bat up --pvf 'S:\90cn\新客户端\client\Script.pvf'
```

这条命令内部是 `prepare` + `docker compose up -d --wait`：

1. 复制新 PVF 到 `runtime\docker\data\Script.pvf`（以只读目录挂载进容器）。
2. 用容器内 `DNF90Assets` 从新 PVF 重新解析频道目录，校验仍是统一 120 频道，重写 `manifest.json`（含新 `pvf_sha256`）和 Compose 端口映射。130 MB PVF 首次解析需要几分钟，不要中途打断。
3. 启动并等待健康检查（`--wait-timeout 300`）。

两点注意：

- **不要加 `--client-dir`**。加了会把 `client_exe_sha256` 写进实例并触发 Buff 组协议选择；本次只换资源，保持 `client_version=official-24.9`、`body_codec=plaintext`、`server16` 等既有协议参数不变。
- 频道表 `channel.override.etc` 保持不变；`manifest.json` 里 `sha256` 仍是 `5630b099…bfe7d7`，只有 `pvf_sha256` 变。

## 第 4 步：重启游戏容器让进程真正加载新 PVF

`compose up` 判定配置未变时**不会重建已在运行的容器**，而服务端进程启动时就把 PVF 读进了内存。所以换完 PVF 必须重启一次：

```powershell
docker restart servers5a3-local-server-1
Start-Sleep -Seconds 30
docker ps --format '{{.Names}}|{{.Status}}'
docker logs --tail 60 servers5a3-local-server-1
```

要求 `Up … (healthy)`，日志出现 `dnfbridge started`、`channel_info=data/dnf/channel.override.etc`，且没有 PVF 解析错误。
判断容器是否真的重启过：`docker inspect -f '{{.State.StartedAt}}' servers5a3-local-server-1`，时间应晚于复制 PVF 的时刻。

## 第 5 步：核对资源与接口

```powershell
$m = Get-Content 'S:\90cn\ServerS5A3\runtime\docker\data\manifest.json' -Raw | ConvertFrom-Json
$m.pvf_sha256   # 应等于新客户端 Script.pvf 的 SHA256
$m.channels     # 应为 120
$m.sha256       # 应为频道表基线 5630b099ef98e322806c35cec25be7c7aae699ebfbc8f16e60f1a70d12bfe7d7
(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:17002/api/status').Content   # {"ok":true,"message":"dnf90 account api ready"}
```

在线状态用私有管理接口查看（token 是 `runtime\docker\server.env` 的 `DNFBRIDGE_PLAYER_ADMIN_SECRET`，不要把真实值写进文档或截图）：

```powershell
$h = @{ Authorization = 'Bearer <DNFBRIDGE_PLAYER_ADMIN_SECRET>' }
Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:17002/api/game/admin' -Method POST `
  -ContentType 'application/json' -Headers $h -Body '{"version":1,"action":"online_snapshot"}' |
  Select-Object -ExpandProperty Content
```

## 第 6 步：更新本地启动器的白名单

`deploy\windows\local_client.py` 只接受一个 `DNF.exe` 摘要，旧值保留为注释：

```python
# SUPPORTED_EXE = "bc613e368e8fd49c50c35163f2ed8a28564fc23342701a5a6c22b839f3bf6b7a"  # legacy v56
# SUPPORTED_EXE = "69ea3a8b38d70af340baed28ec03e88162e7d3e434f5f99c9d5b71dafc12f544"  # V212 2026-11-10
SUPPORTED_EXE = "<新 DNF.exe 的小写 SHA256>"
```

再把新摘要登记到 `deploy\docker\manage.py` 的 `BUFF_GROUP_CLIENTS`，未验证 Buff 组协议时写 `"off"`：

```python
"<新 DNF.exe 的小写 SHA256>": "off",  # 2026-11-27 client
```

该 EXE 若已在 `RAID_SHOP_CLIENTS`（或经它并入的 `TAG_BUFF_CLIENTS`/`WEDDING_FEMALE_CLIENTS`）里，就已经是 `"on"`，不用再写显式条目——`BACKUP_AND_UPDATE_DNFEXE_PVF.bat --check` 显示的就是这层合并后的真实结果，脚本也不会为它插入覆盖行。

作用：以后若带 `--client-dir` 执行 `prepare`，协议选择会直接命中已登记客户端，不会卡在 `buff_group_sync auto does not recognize DNF.exe`。

改完自检（两行都应为 `True`）：

```powershell
cd 'S:\90cn\ServerS5A3'
python -m py_compile deploy\windows\local_client.py deploy\docker\manage.py
python -c "import sys,hashlib,pathlib,json; sys.path.insert(0,'deploy/windows'); import local_client as lc; m=json.loads(pathlib.Path('runtime/docker/data/manifest.json').read_text(encoding='utf-8')); d=lambda p: hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest(); print('exe', lc.SUPPORTED_EXE==d(r'S:/90cn/新客户端/client/DNF.exe')); print('pvf', m['pvf_sha256']==d(r'S:/90cn/新客户端/client/Script.pvf'))"
```

> 白名单是唯一的 EXE 闸门，不能靠「看起来能启动」放行。若新客户端换了网络协议而不只是资源，`instance.json` 的 `client_version`、`body_codec`、`default_group_login_only` 等需要单独评估，那属于协议适配，不是本手册的常规更新。

## 第 7 步：让 GM 换用新 PVF 并重建索引

`runtime\gm.json` 的 `pvfPath` 一般仍指向 `S:/90cn/ServerS5A3/runtime/docker/data/Script.pvf`，只需改摘要：

```json
"pvfPath": "S:/90cn/ServerS5A3/runtime/docker/data/Script.pvf",
"pvfSha256": "<新 Script.pvf 的小写 SHA256>"
```

然后重启 GM（`START_GM.bat` 会确保 `dnf90gm-dbproxy` 在跑并执行 `--init-schema`）：

```powershell
& 'S:\90cn\DNF90GM\STOP_GM.bat'
& 'S:\90cn\DNF90GM\START_GM.bat'
```

GM 启动窗口里（若把输出重定向到 `runtime\gm.err`，则看该文件）应依次出现 `item index cache does not match the loaded PVF` 和 `item index ready items=<N>`（2026-11-25 那次是 155067，旧基线 154,875）。随后核对：

```powershell
cd 'S:\90cn\DNF90GM'
.\DNF90GM.exe --config 'runtime\gm.json' --check     # GM configuration valid
```

浏览器打开 `http://127.0.0.1:18112/`，要求 `/api/status` 返回 `indexReady=true`、`hasError=false`、`indexError=null`。GM 细节见 [GM_STANDALONE.md](GM_STANDALONE.md) 与 DNF90GM 仓库 `docs/DEPLOYMENT.md`。

## 第 8 步：启动与验收

启动顺序：容器 → GM → 客户端。

```powershell
cd 'S:\90cn\ServerS5A3'
.\DOCKER.bat up          # PVF 已就位，这里不需要再带 --pvf
& 'S:\90cn\DNF90GM\START_GM.bat'
.\LOCAL_CLIENT.bat       # 输入账号密码，点“登录并启动游戏”
```

也可以直接双击 `START_LOCAL.bat`：它会按需启动 Docker Desktop、执行 `DOCKER.bat up` 并打开启动器；但 GM 仍要单独用 `START_GM.bat` 拉起。

验收清单：

| 检查项 | 通过标准 |
| --- | --- |
| 容器 | `DOCKER.bat status` 中 `server`、`db` 均 healthy |
| 频道目录 | 日志 `dnfbridge channel directory advertised`，条目数 93/114（取决于频道组过滤） |
| 游戏会话 | 日志 `channel connection accepted` → `game connection accepted` → `login token bound game session` |
| 角色流程 | 选角后 `sending csharp init stream`，进图、移动正常 |
| 在线快照 | `members` 里能看到自己的 `characterId` |
| GM | `indexReady=true`，物品搜索有结果，账号/活动页面正常 |
| 稳定性 | 连续 5–10 分钟无 `panic`、无反复断线，`level=ERROR` 为空 |

日志里出现 `unhandled latest game command`（`ENUM_CMDPACKET_SECURITY_STATUS`、`ENUM_CMDPACKET_LOG_*`、`ENUM_CMDPACKET_COMPATIBILITY_INDEX` 等）是该客户端自带的统计/反外挂上报包，服务端按未知包忽略，**不影响登录**，不要据此回滚。
`level=WARN` 的 `party UDP relay native probe listener bound` 是内嵌中继的正常提示。

## 报错对照

| 报错 | 原因 | 处理 |
| --- | --- | --- |
| `Deployment stopped: Existing PVF differs; back it up and explicitly remove the old copy first` | 目标 PVF 已存在且摘要不同 | 先备份，再 `Remove-Item runtime\docker\data\Script.pvf`，然后带 `--pvf` 重跑 `up` |
| `Deployment stopped: Run prepare --pvf <client/Script.pvf> first` | PVF 被移走后没有指定来源 | 加 `--pvf "<客户端>\Script.pvf"` |
| `Deployment stopped: Existing runtime channel table differs or is missing; … --channel-info …` | 仓库频道基线变了，或运行表被删除 | 按[频道表部署](CHANNEL_TABLE_DEPLOYMENT.md)备份、移出旧表、显式 `--channel-info` |
| `Deployment stopped: Prepared channel catalog differs from the common 120-channel baseline` | 新 PVF 与频道表不匹配（常见于 PVF 来自别的服） | 确认用的是同一套客户端资源，核对 `manifest.json` 的 `channels` |
| `Deployment stopped: buff_group_sync auto does not recognize DNF.exe` | 带 `--client-dir` 但新 EXE 未登记 | 按第 6 步登记 `off`，或显式 `--buff-group-sync off` |
| 启动器：`DNF.exe does not match the paired client for this server` | `SUPPORTED_EXE` 还是旧值 | 第 6 步更新白名单 |
| 启动器：`Client and server PVF hashes differ` | 服务端 PVF/`manifest.json` 未更新，或容器没重启 | 第 3、4 步，再用第 5 步核对摘要 |
| 启动器：`DNF.exe is already running; close the existing client first` | 上一个客户端进程还活着 | `Get-Process DNF` 确认后关掉客户端再启动 |
| GM：`indexReady=false` 或 `indexError` 非空 | `gm.json` 的 `pvfSha256` 与文件不符，或 PVF 不可读 | 改摘要并重启 GM；确认 `pvfPath` 指向现存文件 |
| 频道目录有下发但客户端登录卡住/掉线 | 新客户端协议版本变了 | 停下评估 `instance.json` 的 `client_version`、`body_codec`、`game_upper_header` 等，不要只加白名单 |

## 回滚

```powershell
cd 'S:\90cn\ServerS5A3'
.\DOCKER.bat down
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\backup\20261127-pvf-migration\Script.pvf.old' `
          'S:\90cn\ServerS5A3\runtime\docker\data\Script.pvf' -Force
.\DOCKER.bat up            # 不带 --pvf，manifest 会用旧 PVF 重新解析
docker restart servers5a3-local-server-1
```

再恢复 `gm.json` 的 `pvfSha256` 与 `local_client.py` 的 `SUPPORTED_EXE`（备份目录里的 `gm.json` 可直接抄回），重启 GM。
数据库卷 `servers5a3-local_database` 全程不受影响，账号与角色不会丢。

## 只更新了一侧时怎么办

| 场景 | 处理 |
| --- | --- |
| 只更新服务端源码（PVF、客户端都没变） | `git pull` → `DOCKER.bat build` → `DOCKER.bat up` → `docker restart servers5a3-local-server-1`；不动 GM 与启动器 |
| 只更新客户端（原服发了新版本，本机还没跟） | 本机不会自动报错，但用新客户端跑 `LOCAL_CLIENT.bat` 会双指纹不匹配；此时必须走第 3–7 步，把服务端资源对齐到新客户端 |
| 服务端更新带来新频道表基线 | 先按[频道表部署](CHANNEL_TABLE_DEPLOYMENT.md)迁移频道表，再按本手册换 PVF；两件事不要合成一条命令 |
| 想换回旧客户端验证 | 用回滚流程 + 旧版客户端目录；不要在同一目录里混放两套 `Script.pvf` |

## 收尾：把改动记进仓库

- 改了 `local_client.py`、`manage.py`、文档，按[变更记录规范](CHANGELOG_WORKFLOW.md)新增 `changelog.d/YYYYMMDD-事项.fix.md`（纯文档用 `.docs.md`），格式见 `changelog.d/README.md`（UTF-8、LF、末尾换行）。
- 提交前自检：`python scripts/ci/changelog_fragments.py check --base <目标提交SHA>` 与 `python -m unittest discover -s scripts/ci -p test_changelog_fragments.py`。
- `runtime/` 下的 PVF、`manifest.json`、`instance.json`、`server.env` 和备份目录都被 `.gitignore` 的 `/runtime/` 覆盖，不要提交；独立 GM 的 `runtime/gm.json` 属于 DNF90GM 仓库的运行数据，同样不提交。
- 本次更新用的新摘要、备份目录名和验收结果，写进对应备份目录的 `README.md`，下次回滚或复查时直接看它。

## 命令速查

```powershell
# 0 备份
$b = 'S:\90cn\ServerS5A3\runtime\docker\backup\20261127-pvf-migration'
New-Item -ItemType Directory -Path $b -Force | Out-Null
Copy-Item 'S:\90cn\ServerS5A3\runtime\docker\data\Script.pvf' (Join-Path $b 'Script.pvf.old') -Force

# 1 指纹
Get-FileHash -Algorithm SHA256 'S:\90cn\新客户端\client\DNF.exe'
Get-FileHash -Algorithm SHA256 'S:\90cn\新客户端\client\Script.pvf'

# 2 服务端代码
cd 'S:\90cn\ServerS5A3'; git pull; .\DOCKER.bat build

# 3+4 换 PVF 并重启
Remove-Item -LiteralPath 'S:\90cn\ServerS5A3\runtime\docker\data\Script.pvf'
.\DOCKER.bat up --pvf 'S:\90cn\新客户端\client\Script.pvf'
docker restart servers5a3-local-server-1

# 5 核对
(Get-Content 'S:\90cn\ServerS5A3\runtime\docker\data\manifest.json' -Raw | ConvertFrom-Json) | Select-Object pvf_sha256, channels, sha256
(Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:17002/api/status').Content

# 6 启动器白名单：local_client.py 的 SUPPORTED_EXE + manage.py 的 BUFF_GROUP_CLIENTS
python -m py_compile deploy\windows\local_client.py deploy\docker\manage.py

# 7 GM
& 'S:\90cn\DNF90GM\STOP_GM.bat'; & 'S:\90cn\DNF90GM\START_GM.bat'

# 8 启动（GM 已在第 7 步拉起）
.\DOCKER.bat up; .\LOCAL_CLIENT.bat
```

重启电脑后容器不会自动拉起（Compose 使用 `restart: no`），按 `DOCKER.bat up` → `START_GM.bat` → `LOCAL_CLIENT.bat` 的顺序手动启动即可，此时不需要再带 `--pvf` 或 `--channel-info`。


