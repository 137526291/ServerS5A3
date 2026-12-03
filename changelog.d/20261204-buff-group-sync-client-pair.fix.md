---
category: 功能修复
---

# 配对 2026-12-03 客户端启用 Buff 双组登记同步

## 变更

- 现象与成因：2026-12-03 客户端（`DNF.exe` SHA256 `8df745005c3725546b8f5dcf4b1d693080ee95efd179929795a3669b29d0891e`）已包含配对双组 Buff 钩子（`0x994D20 -> 0x06F888B0` 在 `op1426` 发送 8 字节 `0xB7` 组号载荷，`0x99861E -> 0x06F889B0` 与 `0x9987DD -> 0x06F88AB0` 在 `op1367` 消费 170 字节 `0xFE` 组号回包，并含 `0x145DD7E/0x145DE52/0x145E0BA` 帝国双组 `op1393` 接收钩子）。服务端未开启 `DNFBRIDGE_BUFF_GROUP_SYNC` 时，登记请求退回无组号路径并回发 `op1368` 完整快照，触发客户端 `0x997210` 管理器重置，导致切换技能或登记每件装备时 Buff 强化窗口自动关闭。
- 修复内容：在 `deploy/docker/manage.py` 的 `TAG_BUFF_CLIENTS` 中登记该客户端 SHA256（联动纳入 `BUFF_GROUP_CLIENTS` 为 `"on"`），并在目标 Docker 实例 `runtime/docker/instance.json` 配置 `buff_group_sync: "on"`、`buff_swap_reapply: "on"`、`tag_buff_group_sync: "auto"`，通过 `manage.py up` 重新生成 `server.env` 并重建服务容器，使 `op1426` 走配对双组登记并回发 `op1367`。

## 验证

- 静态与单测：核对实机 `DNF.exe` 钩子字节；Windows 端执行 `scripts/check_channel_table.py`（120 频道基线 SHA256 `5630b099ef98e322806c35cec25be7c7aae699ebfbc8f16e60f1a70d12bfe7d7`）通过；`deploy/docker` 单元测试 85 项通过（9 项仅 Linux 隔离根测试跳过）；`scripts/ci/changelog_fragments.py check` 校验通过。
- 部署读回：Windows 端 `servers5a3-local-server-1` 重建后状态 `healthy`，容器 PID 1 环境读回 `DNFBRIDGE_BUFF_GROUP_SYNC=on`、`DNFBRIDGE_BUFF_SWAP_REAPPLY=on`、`DNFBRIDGE_TAG_BUFF_GROUP_SYNC=on`，运行 PVF（`102f243e...`）与频道表未变。
- 实机验收：用户已在游戏内实测 Buff 强化登记，确认修复完成。
