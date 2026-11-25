---
category: 功能修复
---

# 补充客户端与服务端同步更新的手动处理手册

## 变更

新增 `Docs/CLIENT_SERVER_UPDATE_PLAYBOOK.md`，记录客户端与服务端整体更新后的手动处理顺序：更新前备份 `runtime/docker/backup/<日期>-pvf-migration`、记录新旧 EXE/PVF 摘要、`DOCKER.bat build`、先移走旧 PVF 再 `DOCKER.bat up --pvf <client>/Script.pvf`、`docker restart` 让进程重载 PVF、核对 `manifest.json`、更新启动器 `SUPPORTED_EXE` 与 `manage.py` 的 Buff 组登记、同步 GM `pvfSha256` 并重建道具索引、启动与验收清单、报错对照、回滚，以及只更新一侧时的处理方式。`Docs/DOCKER_LOCAL.md` 与 `Docs/GM_STANDALONE.md` 增加指向该手册的说明，强调客户端目录只读、频道表不与 PVF 一起替换。

## 验证

核对手册中的命令、参数与错误文本与 `deploy/docker/manage.py`、`deploy/windows/local_client.py`、`DOCKER.bat`、`START_GM.bat` 及 2026-11-25 实际迁移日志一致；文档未包含真实管理令牌或数据库口令。
