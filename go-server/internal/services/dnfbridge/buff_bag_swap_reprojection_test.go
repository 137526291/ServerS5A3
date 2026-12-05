package dnfbridge

import (
	"context"
	"encoding/binary"
	"reflect"
	"testing"

	"longheng.io/server/internal/modules/dnf/alignedcmd"
	"longheng.io/server/internal/modules/dnf/buffswap"
	"longheng.io/server/internal/modules/dnf/dnfenum"
	dnfinventory "longheng.io/server/internal/modules/dnf/inventory"
	dnfproto "longheng.io/server/internal/modules/dnf/protocol"
	dnfrepo "longheng.io/server/internal/modules/dnf/repository"
)

func buildTestMoveItemspaceBody(srcList byte, srcSlot int16, srcInst int32, count int32, dstList byte, dstSlot int16, dstInst int32, dstStack int32, actor int32) []byte {
	body := make([]byte, 28)
	body[0] = srcList
	binary.LittleEndian.PutUint16(body[1:3], uint16(srcSlot))
	binary.LittleEndian.PutUint32(body[3:7], uint32(srcInst))
	binary.LittleEndian.PutUint32(body[7:11], uint32(count))
	body[11] = dstList
	binary.LittleEndian.PutUint16(body[12:14], uint16(dstSlot))
	binary.LittleEndian.PutUint32(body[14:18], uint32(dstInst))
	binary.LittleEndian.PutUint32(body[18:22], uint32(dstStack))
	binary.LittleEndian.PutUint32(body[22:26], uint32(actor))
	return body
}

func TestAlignedBagSwapRefreshesBuffRegistrationAfterOp19Ack(t *testing.T) {
	for _, groupSync := range []string{"on", "off"} {
		t.Run("buff_group_sync="+groupSync, func(t *testing.T) {
			t.Setenv(buffSwapReapplyEnv, "on")
			t.Setenv("DNFBRIDGE_BUFF_GROUP_SYNC", groupSync)

			f := newRefreshCostFixture(t)
			f.warmUp(t)
			f.service.options.currentClientVersion = "official-24.9"
			ctx := context.Background()

			inv, found, err := f.group.Inventory.Load(ctx, "19")
			if err != nil || !found {
				t.Fatalf("inventory found=%t err=%v", found, err)
			}
			inv.Slots = map[string]dnfrepo.ItemStack{
				"0:12": {
					ItemID: 100110119,
					Count:  1,
					Extra: map[string]string{
						"item_kind":      "equipment",
						"pvf_path":       "equipment/weapon/item_a.equ",
						"equipment_type": "[weapon]",
					},
				},
				"0:16": {
					ItemID: 106000090,
					Count:  1,
					Extra: map[string]string{
						"item_kind":      "equipment",
						"pvf_path":       "equipment/weapon/item_b.equ",
						"equipment_type": "[weapon]",
					},
				},
				"0:20": {
					ItemID: 9001,
					Count:  1,
					Extra: map[string]string{
						"item_kind":      "equipment",
						"pvf_path":       "equipment/weapon/item_c.equ",
						"equipment_type": "[weapon]",
					},
				},
			}
			if err := f.group.Inventory.Save(ctx, inv); err != nil {
				t.Fatal(err)
			}

			// Register Equipment B at 0:16 in group 0 (skill 306, slot 12).
			if groupSync == "on" {
				if err := buffswap.ApplyCurrentGroupWithWornResolver(ctx, f.group, "19", "dnf:1", 0, buffswap.Command{
					Skill: 306,
					Slot:  12,
					List:  0,
					Index: 16,
				}, currentEXEActorEquipmentSlot); err != nil {
					t.Fatal(err)
				}
			} else {
				if err := buffswap.ApplyCurrent(ctx, f.group, "19", "dnf:1", buffswap.Command{
					Skill: 306,
					Slot:  12,
					List:  0,
					Index: 16,
				}); err != nil {
					t.Fatal(err)
				}
			}
			if err := f.service.sendBuffSwapReapply(f.session, "bag_swap_fixture_initial"); err != nil {
				t.Fatal(err)
			}

			// Swap registered Equipment B (0:16) with Equipment A (0:12).
			swapReq := alignedcmd.Request{
				Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
				Body:                buildTestMoveItemspaceBody(0, 16, 106000090, 1, 0, 12, 100110119, 0, -1),
				AccountID:           "dnf:1",
				SelectedCharacterID: 19,
				Repositories:        f.group,
			}
			res, err := dnfinventory.NewHandler().Handle(ctx, swapReq)
			if err != nil {
				t.Fatal(err)
			}
			if !res.Handled || !res.ResponseAllowed || !res.RefreshSelectedBuffRegistration {
				t.Fatalf("bag swap result=%+v", res)
			}

			f.buffer.write.Reset()
			if err := f.service.sendAlignedUpperResponses(f.session, res); err != nil {
				t.Fatal(err)
			}
			frames := splitSortLockFrames(t, f.buffer.write.Bytes())

			ackAt := -1
			var buffFrames []dnfproto.ChannelPacket
			buffAt := -1
			for i, frame := range frames {
				if frame.Header.Classification == 1 && frame.Header.MsgID == uint16(dnfenum.CmdPacketMoveItemspace) {
					ackAt = i
				}
				if frame.Header.Classification == 0 && (frame.Header.MsgID == currentBuffSwapRowsID || frame.Header.MsgID == currentBuffSwapSnapshotID) {
					if buffAt < 0 {
						buffAt = i
					}
					buffFrames = append(buffFrames, frame)
				}
			}
			if ackAt < 0 || buffAt < 0 || ackAt >= buffAt {
				t.Fatalf("expected op19 ACK before op1367, ackAt=%d buffAt=%d frames=%v", ackAt, buffAt, sortFrameMsgIDs(frames))
			}

			wantRow := []byte{1, 12, 0, 12, 0} // active=1, slot=12, list=0, index=12 (B's new slot)
			if groupSync == "on" {
				if len(buffFrames) != 2 {
					t.Fatalf("group sync expected 2 op1367 frames (group 0 & 1), got %d", len(buffFrames))
				}
				g0 := buffFrames[0]
				if g0.Header.MsgID != currentBuffSwapRowsID {
					t.Fatalf("group 0 msg_id=%d, want 1367", g0.Header.MsgID)
				}
				body := g0.Body
				if len(body) >= 3 && body[0] == 0 && body[1] == 0 && body[2] == 0 {
					body = body[3:]
				}
				if len(body) != 5+buffswap.SlotCount*5 || body[0] != 0xfe || body[1] != 0 || binary.LittleEndian.Uint16(body[2:4]) != 306 || body[4] != buffswap.SlotCount {
					t.Fatalf("unexpected group 0 1367 header: len=%d head=%x", len(body), body[:min(len(body), 8)])
				}
				gotRow := body[5+12*5 : 5+13*5]
				if !reflect.DeepEqual(gotRow, wantRow) {
					t.Fatalf("group 0 slot 12 row=%x, want %x", gotRow, wantRow)
				}
			} else {
				if len(buffFrames) != 1 || buffFrames[0].Header.MsgID != currentBuffSwapRowsID {
					t.Fatalf("legacy mode expected 1 row-only op1367 frame, got %+v", buffFrames)
				}
				gotRow := r195SortBuffRegistrationRow(t, buffFrames[0], 12)
				if !reflect.DeepEqual(gotRow, wantRow) {
					t.Fatalf("legacy slot 12 row=%x, want %x", gotRow, wantRow)
				}

				// Moving an unrelated item in legacy mode must stay suppressed by replay dedupe.
				unrelatedReq := alignedcmd.Request{
					Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
					Body:                buildTestMoveItemspaceBody(0, 20, 9001, 1, 0, 21, 0, 0, -1),
					AccountID:           "dnf:1",
					SelectedCharacterID: 19,
					Repositories:        f.group,
				}
				unrelRes, err := dnfinventory.NewHandler().Handle(ctx, unrelatedReq)
				if err != nil {
					t.Fatal(err)
				}
				f.buffer.write.Reset()
				if err := f.service.sendAlignedUpperResponses(f.session, unrelRes); err != nil {
					t.Fatal(err)
				}
				for _, frame := range splitSortLockFrames(t, f.buffer.write.Bytes()) {
					if frame.Header.Classification == 0 && (frame.Header.MsgID == currentBuffSwapRowsID || frame.Header.MsgID == currentBuffSwapSnapshotID) {
						t.Fatalf("unrelated bag move emitted unexpected Buff frame %d", frame.Header.MsgID)
					}
				}
			}
		})
	}
}
