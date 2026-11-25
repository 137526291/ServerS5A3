---
category: 功能修复
---

# 本地启动器配对 2026-11-23 客户端并按同一份 PVF 启动服务端

## 变更

- `deploy/windows/local_client.py` 的 `SUPPORTED_EXE` 改为 `2111a6ea61395a51ed96ef5b3701f78e1b61b638d56c23f9168493ccb2df935d`（2026-11-23 `DNF.exe`），旧的 v56 `bc613e36…` 与 V212 `69ea3a8b…` 摘要保留为注释；EXE 不匹配的提示改为「与当前配对客户端不一致，更新 `SUPPORTED_EXE` 前需先验证启动协议」，不再指向已废弃的 v56。
- `deploy/docker/manage.py` 的 `BUFF_GROUP_CLIENTS` 登记该 EXE 为 `off`（未验证 Buff 组协议），使 `--client-dir` 准备流程可直接识别它而不是要求显式覆盖。
- `Docs/DOCKER_LOCAL.md` 改为指向 `SUPPORTED_EXE` 作为唯一白名单来源，并记录当前 EXE/PVF 配对；`runtime/docker/backup/20261125-pvf-migration/README.md` 记录本次 PVF 迁移、验证结果与回滚步骤。
- 运行时侧（不进仓库）：服务端改加载客户端同源 `Script.pvf`（`e080b3b58204ebf616b4a055333c5d73de1135948ef3fdb2e6c3947a228c5f04`，130,557,639 字节），旧 PVF `936cb6c0…` 备份到 `runtime/docker/backup/20261125-pvf-migration`；`gm.json` 的 `pvfSha256` 同步更新。频道表未变（仍为 120 频道基线 `5630b099…`）。

## 验证

- `python -m py_compile deploy/windows/local_client.py deploy/docker/manage.py` 通过；直接调用模块比对确认客户端 `DNF.exe`/`Script.pvf` 分别命中 `SUPPORTED_EXE` 与 `runtime/docker/data/manifest.json` 的 `pvf_sha256`。
- `DOCKER.bat up --pvf "S:\90cn\新客户端\client\Script.pvf"` 由 `DNF90Assets` 从新 PVF 重新解析出 120 频道，`manifest.json` 记录新 PVF 摘要；`docker restart` 后 `dnfbridge started`，`/api/status` 返回 `dnf90 account api ready`，日志无 PVF 解析错误。
- 独立 GM 重建索引：`item index ready items=155067`（旧基线 154,875），`indexReady=true`，`--check` 输出 `GM configuration valid`。
- 本地启动器实测：频道目录下发 93/114 条，`channel_id=187` 建立 game 会话并绑定登录令牌，选角后下发 csharp init 流、加载宠物 PVF 目录，在线快照返回 `members=[characterId 1]`；客户端目录内容未做任何修改，仍可被原 Flutter 启动器使用。
