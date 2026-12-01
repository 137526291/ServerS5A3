---
category: 功能修复
---

# 回装 2026-11-30 私有累计客户端对，并留下公开 V217 配套的真子集证据

## 变更

- 客户端与服务端换回 2026-11-30 的私有累计对：`DNF.exe` `38be38e7c89049ac8e08248a20a613aa34d356fbc378fd30a0dd57bc124e212e`（114,130,944 字节）与 `Script.pvf` `57ebdaed858d0b6188207fc637232aaf3e7c06f3f23d3cff58b7665773d8b9fa`（136,453,790 字节）。资源来自当日备份 `runtime/docker/backup/20261130-dnfexe-pvf/`，按原名暂存到 `runtime/staging/20261201-1130-pair/` 后用 `BACKUP_AND_UPDATE_DNFEXE_PVF.bat --source-dir … --deploy` 回装。
- `deploy/windows/local_client.py` 的 `SUPPORTED_EXE` 指回 `38be38e7…`，被替换的 `19233532…`（V217 公共）保留为注释。`deploy/docker/manage.py` 既有的 `38be38e7… = "off"` 沿用，没有插入新覆盖行。
- 手册新增「按原样回装某一对 EXE/PVF」与「EXE、PVF、界面 NPK 必须同代」两条操作规则。

## 原因

换上 V217 公共配套（EXE `19233532…` + PVF `40c123c5…`）后实机出现界面错位、艾肯只剩 1 张图。取证结论：

- 公共 PVF `40c123c5…` 是私有 PVF `57ebdaed…` 的真子集：1,126,605 对 1,170,050 个条目。`pvfdiff -fast` 报告「私有相对公共多 43,445 条、零缺失、416 条不同」，差异集中在 `town/town.lst`、`worldmap/{granfloris,northmyre,shonan,timegate}.wdm` 和各资源 `.lst` 索引。
- 两份 PVF 的 `map/legend/ekern/*` 条目数相同（各 9,450 条），所以艾肯地图本体不缺；缺的是世界地图 `.wdm` 里的副本槽位定义与私有索引。
- 客户端 `ImagePacks2` 里 11/27 的 `sprite_worldmap_selectdungeonslot_superekern.NPK`（超艾肯副本槽位）和 11/29 的 `sprite_interface2_ui_skillshop.NPK` 都晚于 V217 的 11/23 构建，公共 EXE 不含对应渲染逻辑。只对齐公开 EXE/PVF 摘要就会把私有资源与索引一起换掉。

## 验证

- `--source-dir … --deploy` 运行结果：备份 9 个文件、替换客户端 2 个文件、`SUPPORTED_EXE` 更新为 `38be38e7…`、`manage.py` 判定 `38be38e7… = off` 未改、`manage.py up` 用私有 PVF 重建 120 频道 manifest、容器重启后 `healthy`。
- 读回 `--check` 五项全部 `ok`（退出码 0）：`SUPPORTED_EXE 38be38e7…`、服务端 PVF `57ebdaed…`、`manifest.json pvf_sha256 57ebdaed…`、`gm.json pvfSha256 57ebdaed…`、`BUFF_GROUP_CLIENTS off`。
- `manifest.json`：`channels=120`、`entries=1170050`、频道表 `5630b099…bfe7d7`；容器日志出现 `dnfbridge started`、`game_ports=120`、`channel_info=data/dnf/channel.override.etc`，无 `panic`/`level=ERROR`。
- 差分在 Docker `golang:1.26.5` 内用仓库自带 `go-server/cmd/scratch/pvfdiff -fast` 完成（`internal/platform/pvf` 需要 `golang.org/x/text`，容器内用镜像源拉取后编译）。PVF 路径表本身已编码，直接做字节串扫描取不到条目。

## 范围与风险

- 只换资源与三处指纹，不改服务端代码、数据库和频道表基线（仍是 `5630b099…bfe7d7` 的 120 频道表）。
- V217 那一对完整留在 `runtime/docker/backup/20261201-dnfexe-pvf/`（`DNF.exe.19233532`、`Script.pvf.40c123c5`、`Script.pvf.client.40c123c5`），可按手册回滚流程原路换回。
- 界面与艾肯副本槽位仍需玩家实机确认；GM 要重启才会读取新的 `pvfSha256`。
