---
category: 功能修复
---

# 合入 V218 后移除 Buff 登记 8 字节尾部回退

## 变更

- 本地 `buff_swap_reapply.go` 曾在 8 字节登记体解析失败时直接取后 6 字节重试，不检查首字节和组号，组同步关闭时也会落库。合入上游后，`0xb8` 等无效信封和越界组号会写入他组登记，违反上游「无效信封不得写入」「未配对部署不得持久化 8 字节登记」两项合同。
- 本实例已运行 `DNFBRIDGE_BUFF_GROUP_SYNC=on`，`0xb7` 登记由上游配对路径处理，并在回退之前返回，因此移除回退后实际行为不变；按职业推导技能的本地逻辑保留。

## 验证

- 合入后 `TestBuffPairedInvalidEnvelopeCannotWriteOtherGroup`（on/off）与 `TestV212BuffRegistrationAndActorRebuildRequirePairedDeployment` 由失败转为通过；`go vet ./internal/services/dnfbridge` 与 `dnfbridge -run 'Buff|Bastet|…|Party'` 全部通过。
