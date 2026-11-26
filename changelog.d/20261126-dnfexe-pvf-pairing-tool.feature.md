---
category: 功能修复
---

# 新增 DNF.exe/Script.pvf 成对备份与三处指纹对齐工具

## 变更

- 新增 `deploy/windows/backup_and_update_dnfexe_pvf.py` 和根目录入口 `BACKUP_AND_UPDATE_DNFEXE_PVF.bat`：先备份客户端成对的 `DNF.exe`/`Script.pvf`、服务端 `Script.pvf`、`manifest.json`、`instance.json`、`server.env`、`compose.json` 与独立 GM 的 `gm.json`，再按 `Docs/CLIENT_SERVER_UPDATE_PLAYBOOK.md` 对齐 `SUPPORTED_EXE`、`manifest.json` 的 `pvf_sha256`、`gm.json` 的 `pvfSha256`。
- 服务端 PVF 复用 `manage.py prepare|up --pvf`（不带 `--client-dir`），仅在文件或 manifest 摘要不一致时执行；`prepare`/`up` 失败会把备份的旧 PVF 放回原位，不留半换状态。
- 默认只读客户端目录，只有 `--source-dir` 才把成对文件复制进客户端，且 `DNF.exe` 正在运行时直接拒绝。新 EXE 未登记时自动以 `"off"` 写入 `BUFF_GROUP_CLIENTS`（已有登记不会被默认值改写，`--buff-group-sync` 才显式改写），`SUPPORTED_EXE` 旧值保留为注释，`gm.json` 只在 `pvfPath` 仍指向服务端 PVF 时改摘要。
- 每次运行在备份目录写 `README.md`（备份清单与回滚命令）和 `runs.log`；`--check` 只比对三处指纹、不写文件。手册补充脚本用法，CI 增加对应单元测试。
- 用真实客户端跑一次 `--skip-prepare`：`SUPPORTED_EXE` 归一为 `c2ddf100…`（旧值留注释），`manage.py` 的 `BUFF_GROUP_CLIENTS` 登记同一 EXE 为 `"off"`；服务端 PVF 与 GM 摘要待 `--deploy` 对齐。

## 验证

- `python -m py_compile deploy/windows/backup_and_update_dnfexe_pvf.py deploy/windows/test_backup_and_update_dnfexe_pvf.py` 通过。
- `python -m unittest discover -s deploy/windows -p 'test_backup_and_update_dnfexe_pvf.py' -v` 13 项通过：`SUPPORTED_EXE`/`BUFF_GROUP_CLIENTS` 改写（含大小写归一与显式改写）、备份去重、`gm.json` 摘要与 `pvfPath` 守卫在临时文件上验证；`prepare` 失败回滚、`--skip-prepare`、已对齐分支用 mock 验证，未触碰 Docker。对真实 `deploy/docker/manage.py` 的副本做插入与改写后 `py_compile` 通过。
- 本机实际执行 `--skip-prepare`：备份 8 个文件到 `runtime/docker/backup/20261126-dnfexe-pvf`（含客户端成对文件、服务端 PVF、`manifest.json`、`instance.json`、`server.env`、`compose.json`、`gm.json`），`SUPPORTED_EXE` 归一为 `c2ddf100…`、`BUFF_GROUP_CLIENTS` 登记 `off`；第二次运行不再改写任一文件。`--check` 余下仅 `manifest.json` 与 `gm.json` 仍记着上一份 PVF 的 `e080b3b5…`，本次未执行 `prepare`、容器重启或游戏内验收。
