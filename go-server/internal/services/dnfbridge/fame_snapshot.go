package dnfbridge

import (
	"encoding/binary"
	"time"

	repo "longheng.io/server/internal/modules/dnf/repository"
)

// The character panel reads eight fame parts from the version-2 CFR1 body.
// Offset 0x1E0 is the ASCII marker FAM1. 0x1E4 is the total, 0x1E8 is the
// badge rank, 0x1EA bit 0 marks the block valid, 0x1EC holds the eight
// uint16 parts, and 0x1FC is the core total shown under 核心名望.
//
// Rank bounds are the client's own table: 2500, 5000, 7500, 10000, 12500, 14500.
const (
	fameBlockOffset = 0x1E0
	fameBlockBytes  = 0x20
)

var fameRankThresholds = [...]uint32{2500, 5000, 7500, 10000, 12500, 14500}

type fameItemFacts struct {
	rarity int64
	grade  int64
	known  bool
}

type fameResolver func(itemID uint32) fameItemFacts

type fameParts struct {
	equipment uint32
	craft     uint32
	enchant   uint32
	emblem    uint32
	avatar    uint32
	pet       uint32
	medal     uint32
	collect   uint32
}

func (s *Service) writeEquippedFame(b []byte, eq repo.EquipmentRecord, now time.Time) {
	if len(b) < fameBlockOffset+fameBlockBytes {
		return
	}
	var resolve fameResolver
	if catalog, err := s.currentPVFItemCatalog(); err == nil && catalog != nil {
		resolve = func(itemID uint32) fameItemFacts {
			def, err := catalog.ResolveItem(itemID)
			if err != nil {
				return fameItemFacts{}
			}
			return fameItemFacts{rarity: def.Rarity, grade: def.Grade, known: true}
		}
	}
	putFameBlock(b, equippedFame(eq, now, resolve))
}

func equippedFame(eq repo.EquipmentRecord, now time.Time, resolve fameResolver) fameParts {
	var parts fameParts
	for _, entry := range eq.Entries {
		if entry.ItemID <= 0 || (!entry.ExpireAt.IsZero() && !entry.ExpireAt.After(now)) {
			continue
		}
		slot, ok := currentEXEActorEquipmentSlot(entry)
		if !ok {
			continue
		}
		row, ok := currentItemListEntryFromEquipment(entry)
		if !ok {
			continue
		}
		facts := fameItemFacts{}
		if resolve != nil {
			facts = resolve(uint32(entry.ItemID))
		}
		switch {
		case slot <= 10:
			addFame(&parts.avatar, fameAvatar(facts))
		case slot >= 12 && slot <= 23:
			addFame(&parts.equipment, fameEquipment(slot, facts))
			addFame(&parts.craft, fameCraft(row.data))
			addFame(&parts.enchant, fameEnchant(entry.Extra, resolve))
			addFame(&parts.emblem, fameEmblems(row.data, resolve))
		case slot >= 25 && slot <= 29:
			addFame(&parts.pet, famePet(slot, facts))
		case slot == 32:
			addFame(&parts.medal, fameMedal(facts))
		}
	}
	return parts
}

func putFameBlock(b []byte, parts fameParts) {
	copy(b[fameBlockOffset:], "FAM1")
	values := []uint32{parts.equipment, parts.craft, parts.enchant, parts.emblem, parts.avatar, parts.pet, parts.medal, parts.collect}
	core := parts.equipment + parts.craft + parts.enchant + parts.emblem
	total := core + parts.avatar + parts.pet + parts.medal + parts.collect
	binary.LittleEndian.PutUint32(b[0x1E4:], total)
	binary.LittleEndian.PutUint16(b[0x1E8:], fameRank(total))
	b[0x1EA] = 1
	b[0x1EB] = 0
	for i, value := range values {
		binary.LittleEndian.PutUint16(b[0x1EC+i*2:], fameUint16(value))
	}
	binary.LittleEndian.PutUint32(b[0x1FC:], core)
}

func fameRank(total uint32) uint16 {
	var rank uint16
	for _, threshold := range fameRankThresholds {
		if total < threshold {
			break
		}
		rank++
	}
	return rank
}

func addFame(dst *uint32, value uint32) {
	if value == 0 || *dst >= ^uint32(0)-value {
		if value > 0 {
			*dst = ^uint32(0)
		}
		return
	}
	*dst += value
}

func fameUint16(value uint32) uint16 {
	if value > 65535 {
		return 65535
	}
	return uint16(value)
}

func fameEquipment(slot uint64, facts fameItemFacts) uint32 {
	base := fameByRarity(facts, []uint32{15, 40, 100, 220, 480, 640, 800})
	if slot == 12 {
		base += base / 2
	}
	return base
}

func fameAvatar(facts fameItemFacts) uint32 {
	if !facts.known {
		return 40
	}
	switch {
	case facts.grade >= 4 || facts.rarity >= 4:
		return 360
	case facts.grade == 3:
		return 160
	case facts.grade == 2:
		return 60
	default:
		return 20
	}
}

func famePet(slot uint64, facts fameItemFacts) uint32 {
	base := fameByRarity(facts, []uint32{40, 80, 160, 280, 480, 640, 800})
	if slot != 25 {
		base /= 2
	}
	return base
}

func fameMedal(facts fameItemFacts) uint32 {
	return fameByRarity(facts, []uint32{30, 80, 150, 250, 400, 520, 640})
}

func fameByRarity(facts fameItemFacts, table []uint32) uint32 {
	if !facts.known {
		return table[0]
	}
	index := facts.rarity
	if index < 0 {
		index = 0
	}
	if index >= int64(len(table)) {
		index = int64(len(table) - 1)
	}
	return table[index]
}

func fameCraft(data [currentItemListEntryWireSize]byte) uint32 {
	upgrade := uint32(data[0x0A] & 31)
	score := upgrade * upgrade * 2
	if kind := data[0x13]; kind >= 1 && kind <= 4 {
		score += uint32(binary.LittleEndian.Uint16(data[0x14:])) * 12
	}
	return score
}

func fameEnchant(extra map[string]string, resolve fameResolver) uint32 {
	card, ok := sceneInventoryExtraUint(extra, "enchant_card_id")
	if !ok || card == 0 || card > 0xFFFFFFFF {
		return 0
	}
	if resolve == nil {
		return 150
	}
	facts := resolve(uint32(card))
	if !facts.known {
		return 150
	}
	return fameByRarity(facts, []uint32{40, 80, 120, 180, 260, 320, 400})
}

func fameEmblems(data [currentItemListEntryWireSize]byte, resolve fameResolver) uint32 {
	count := int(data[currentEquipmentVectorOffset])
	if count <= 0 {
		return 0
	}
	if count > 2 {
		count = 2
	}
	var score uint32
	for index := 0; index < count; index++ {
		id := binary.LittleEndian.Uint32(data[currentEquipmentVectorOffset+1+index*4:])
		if id == 0 || id == 0xFFFFFFFF {
			continue
		}
		if resolve == nil {
			addFame(&score, 80)
			continue
		}
		facts := resolve(id)
		if !facts.known {
			addFame(&score, 80)
			continue
		}
		addFame(&score, fameByRarity(facts, []uint32{20, 40, 80, 120, 180, 220, 260}))
	}
	return score
}
