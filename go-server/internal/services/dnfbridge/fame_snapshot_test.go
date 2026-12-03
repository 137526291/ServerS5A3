package dnfbridge

import (
	"encoding/binary"
	"testing"
	"time"

	repo "longheng.io/server/internal/modules/dnf/repository"
)

func TestFameBlockUsesItemPartsInsteadOfCharacterStats(t *testing.T) {
	now := time.Date(2026, 12, 3, 9, 0, 0, 0, time.UTC)
	raw := make([]byte, currentItemListEntryWireSize)
	binary.LittleEndian.PutUint32(raw[2:], 190000001)
	raw[0x0A] = 12
	raw[0x13] = 1
	binary.LittleEndian.PutUint16(raw[0x14:], 10)
	raw[currentEquipmentVectorOffset] = 2
	binary.LittleEndian.PutUint32(raw[currentEquipmentVectorOffset+1:], 5001)
	binary.LittleEndian.PutUint32(raw[currentEquipmentVectorOffset+5:], 0xFFFFFFFF)
	equipment := repo.EquipmentRecord{Entries: map[string]repo.EquipmentEntry{
		"weapon": {
			SlotIndex: 12,
			ItemID:    190000001,
			RawEntry:  append([]byte(nil), raw...),
			Extra: map[string]string{
				"current_exe_equipment_type": "12",
				"current_exe_runtime_move":   "1",
				"enchant_card_id":            "490000001",
			},
		},
		"hat": {
			SlotIndex: 0,
			ItemID:    200000001,
			Extra: map[string]string{
				"current_exe_equipment_type": "0",
				"current_exe_runtime_move":   "1",
			},
		},
	}}
	resolve := func(itemID uint32) fameItemFacts {
		switch itemID {
		case 190000001:
			return fameItemFacts{rarity: 4, known: true}
		case 490000001:
			return fameItemFacts{rarity: 3, known: true}
		case 5001:
			return fameItemFacts{rarity: 2, known: true}
		case 200000001:
			return fameItemFacts{grade: 3, known: true}
		default:
			return fameItemFacts{}
		}
	}
	parts := equippedFame(equipment, now, resolve)
	if parts.equipment > 2000 || parts.craft > 1000 || parts.enchant > 400 || parts.emblem > 200 || parts.avatar > 400 {
		t.Fatalf("fame parts are character-stat sized: %+v", parts)
	}
	if parts.equipment == 0 || parts.craft == 0 || parts.enchant == 0 || parts.emblem == 0 || parts.avatar == 0 {
		t.Fatalf("worn gear did not fill fame parts: %+v", parts)
	}

	body := make([]byte, 512)
	putFameBlock(body, parts)
	if string(body[0x1E0:0x1E4]) != "FAM1" || body[0x1EA] != 1 {
		t.Fatalf("fame header = %x", body[0x1E0:0x1EC])
	}
	total := binary.LittleEndian.Uint32(body[0x1E4:])
	core := binary.LittleEndian.Uint32(body[0x1FC:])
	if total > 20000 || core == 0 || core > total {
		t.Fatalf("total %d core %d", total, core)
	}
	if got := binary.LittleEndian.Uint16(body[0x1EC:]); got != fameUint16(parts.equipment) {
		t.Fatalf("equipment line %d", got)
	}
}

func TestFameRankFollowsClientThresholds(t *testing.T) {
	for _, tc := range []struct {
		total uint32
		rank  uint16
	}{{0, 0}, {2499, 0}, {2500, 1}, {14499, 5}, {14500, 6}, {90000, 6}} {
		if got := fameRank(tc.total); got != tc.rank {
			t.Fatalf("total %d rank %d, want %d", tc.total, got, tc.rank)
		}
	}
}
