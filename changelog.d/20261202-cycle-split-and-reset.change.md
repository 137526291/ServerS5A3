---
category: 功能修复
---

# 艾肯与超艾肯每日次数分开 + 临时重置入口

## 变更

- `dungeon_cycle_protocol.go` 的 `cycleAdmissionForRows` 之前只按 Order 分组，导致艾肯（5097/5098，GroupKey=-1）和超艾肯（3570/3571，GroupKey=0）共享同一份每日 3 次。现在按 (WorldMapIndex, GroupKey, Order) 三元组分组：5097 自己 3 次，3570 自己 3 次；5098 只以 5097 为前置，3571 只以 3570 为前置。
- `player_admin.go` 新增 `reset_cycle` 动作：`POST /api/player/admin`，`{"Action":"reset_cycle","Account":"登录账号"}`，清空该账号下所有角色的 `dungeon_cycle_entry_*` 与 `dungeon_daily_entry_*` 统计，方便测试重置当日副本次数。走 `Bearer` 鉴权，与既有 `list`/`reset`/`kick` 同一入口。

## 验证

- 更新 `cycle_protocol_test.go`：5097 与 3570 各自独立 1 条 DungeonID，不再共享；5098 前置只有 5097，3571 前置只有 3570。
- `GOOS=linux go build ./internal/services/dnfbridge/` 通过。macOS 无法执行 Linux 二进制，未在本地跑测试。
- `reset_cycle` 走 `repositoryGroup().Character.ListByAccount` + `SaveCharacterFields(CharacterFieldStats)`，与活跃度重置同一写入口。
