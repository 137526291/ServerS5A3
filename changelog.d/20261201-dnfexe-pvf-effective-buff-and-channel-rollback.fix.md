---
category: 功能修复
---

# 指纹对齐工具按合并集合判断 Buff 组协议，并让频道表随 PVF 一起回滚

## 变更

- `deploy/windows/backup_and_update_dnfexe_pvf.py` 改用 `manage.py` 的真实解析结果（`BUFF_GROUP_CLIENTS` 合并 `RAID_SHOP_CLIENTS`/`TAG_BUFF_CLIENTS`/`WEDDING_FEMALE_CLIENTS`）判断客户端协议。已由合并集合置为 `"on"` 的客户端不再插入显式 `"off"` 条目（那种条目会被 `**{...}` 覆盖，`--check` 也会报出与运行行为不符的值）；此时显式 `--buff-group-sync on|off` 直接报错并提示改集合。
- 备份集合增加 `channel.override.etc`/`channel_info.etc`。`prepare` 会把频道提取结果写回外部表，中途失败原来只还原 PVF，可能留下摘要不同、后续 `prepare` 直接拒绝的死状态；现在 PVF、manifest 与频道表一并按备份回滚。
- `gm.json` 的 `pvfSha256` 沿用文件原有大小写风格，GM 写成大写时不再被改回小写。
- 手册补充合并集合免登记、频道表备份与失败回滚说明。

## 验证

- `python -m unittest discover -s deploy/windows -p 'test_backup_and_update_dnfexe_pvf.py'` 16 项通过；新增合并集合免覆盖、`gm.json` 大小写保持、频道表进入备份、`prepare` 失败同时还原 PVF 与频道表四类用例。
- `python -m unittest discover -s deploy/windows -p 'test_*.py'` 90 项通过；`python -m py_compile` 通过。
- 真实客户端 `S:\90cn\新客户端\client`（V217 累计包）上执行 `BACKUP_AND_UPDATE_DNFEXE_PVF.bat --deploy`：备份 9 个文件到 `runtime/docker/backup/20261201-dnfexe-pvf`，`SUPPORTED_EXE` 更新为 `19233532…`（旧值留注释），`BUFF_GROUP_CLIENTS` 判定为 `on` 未改，`manage.py up` 用新 PVF 重建 120 频道 manifest 后 `docker restart`，容器 `healthy`（日志 `dnfbridge started`、`game_ports=120`）。
- 读回 `--check` 五项全部 `ok`（退出码 0）：`SUPPORTED_EXE 19233532…`、服务端 PVF `40c123c5…`、`manifest.json` `entries=1126605`、`gm.json` `pvfSha256=40C123C5…`（保持大写）、`BUFF_GROUP_CLIENTS on`。启动器与游戏内验收待用户执行。
