package dnfbridge

import (
	"encoding/binary"
	"encoding/hex"
	"fmt"
	"slices"
	"strconv"

	"longheng.io/server/internal/modules/dnf/dnfenum"
	"longheng.io/server/internal/modules/dnf/inventory"
	"longheng.io/server/internal/modules/dnf/progression"
	dnfpvf "longheng.io/server/internal/modules/dnf/pvf"
	repo "longheng.io/server/internal/modules/dnf/repository"
)

// The live client sends the job picked in the capsule window as op515 action 190.
// The 19-byte body is slot, list, one parameter, action, and two more parameters.
const jumpingCapsuleActionIndex uint32 = 190

// currentJumpingCapsule reads `[jumping lv]` plus `[levelUpByTable] min max target`.
// The second return is false when the document is some other consumable.
func currentJumpingCapsule(id int64, path string, doc *dnfpvf.Document) (inventory.JumpingCapsule, bool, error) {
	out := inventory.JumpingCapsule{ItemID: id, PVFPath: path}
	if doc == nil {
		return out, false, nil
	}
	action, found := doc.Section("action type")
	if !found || len(action) != 1 || action[0].Value != "[jumping lv]" {
		return out, false, nil
	}
	status, found := doc.Section("increase status type")
	if !found || len(status) != 4 || status[0].Value != "[levelUpByTable]" || status[1].Kind != dnfpvf.TokenInt || status[2].Kind != dnfpvf.TokenInt || status[3].Kind != dnfpvf.TokenInt {
		return out, true, inventory.ErrProfessionChange
	}
	out.MinimumLevel = int(status[1].Int)
	out.MaximumLevel = int(status[2].Int)
	out.TargetLevel = int(status[3].Int)
	if maxLevel, ok := doc.Section("maximum level"); ok {
		if len(maxLevel) != 1 || maxLevel[0].Kind != dnfpvf.TokenInt || int(maxLevel[0].Int) != out.MaximumLevel {
			return out, true, inventory.ErrProfessionChange
		}
	}
	out.Places = doc.Texts("action usable place")
	if len(out.Places) == 0 || out.MinimumLevel < 1 || out.MaximumLevel < out.MinimumLevel || out.TargetLevel <= out.MaximumLevel || out.TargetLevel > currentAdventureCharacterLevelCap {
		return out, true, inventory.ErrProfessionChange
	}
	return out, true, nil
}

func (s *Service) commitJumpingCapsule(p *gameSession, op uint16, identity boundGameSessionCharacter, slot int16, target byte, capsule inventory.JumpingCapsule) error {
	reject := func(reason any) error {
		s.logGameEvent(p, "成长胶囊被拒绝", "opcode", op, "item_id", capsule.ItemID, "source_slot", slot, "target", target, "reason", reason)
		if op == uint16(dnfenum.CmdPacketUseStackableAction) {
			return s.sendGameUpperRawClass(p, op, inventory.BuildStackableActionFailure(slot, 0, byte(jumpingCapsuleActionIndex), 1), 1)
		}
		return s.sendGameUpperFailure(p, op, currentProfessionChangeBookFailureCode)
	}
	ctx, cancel := s.currentGuildContext()
	defer cancel()
	profiles, skills, err := s.currentProfessionResources(ctx)
	if err != nil {
		return reject(err)
	}
	quests, err := s.loadQuestCatalog(ctx)
	if err != nil {
		return reject(err)
	}
	items, err := s.currentPVFItemCatalog()
	if err != nil || items == nil || items.source == nil {
		return reject("当前PVF不可用")
	}
	tables, err := progression.Load(ctx, items.source)
	if err != nil {
		return reject(err)
	}
	g, ok := s.repositoryGroup()
	if !ok || g.CharacterSettlement == nil {
		return reject("角色结算仓储不可用")
	}
	if !p.townMu.TryLock() {
		return reject("城镇场景正在变更")
	}
	if !p.dungeon.mu.TryLock() {
		p.townMu.Unlock()
		return reject("场景正在变更")
	}
	if !s.pvpMu.TryLock() {
		p.dungeon.mu.Unlock()
		p.townMu.Unlock()
		return reject("决斗状态正在变更")
	}
	result, err := func() (inventory.ProfessionChangeResult, error) {
		defer s.pvpMu.Unlock()
		defer p.dungeon.mu.Unlock()
		defer p.townMu.Unlock()
		if p.dungeon.runtime != nil || p.pvpRoom != nil || p.townSceneReadyCharacterID != identity.character || !p.townPositionSnapshot.PositionValid {
			return inventory.ProfessionChangeResult{}, fmt.Errorf("成长胶囊需要在城镇使用")
		}
		area, known := s.townArea(int64(p.townPositionSnapshot.TownID), int64(p.townPositionSnapshot.AreaID))
		if !known || area.MapPath == "" {
			return inventory.ProfessionChangeResult{}, inventory.ErrProfessionChange
		}
		place := "[village]"
		if townMapPathLooksLikeSeria(area.MapPath) {
			place = "[seria room]"
		}
		if !slices.Contains(capsule.Places, place) {
			return inventory.ProfessionChangeResult{}, fmt.Errorf("成长胶囊只能在指定地点使用")
		}
		return inventory.ApplyJumpingCapsule(ctx, g, inventory.JumpingCapsuleRequest{
			AccountID: s.accountIDForSession(p), CharacterID: fmt.Sprint(identity.character), Slot: slot, Target: target,
			Capsule: capsule, LevelCap: currentAdventureCharacterLevelCap, Profiles: profiles, Skills: skills, Quests: quests, Tables: tables,
			PointBaseline: func(c repo.CharacterRecord) (repo.SkillPointState, error) {
				return s.currentPVFSkillPointTarget(ctx, c)
			},
			Revalidate: func() bool { return s.boundGameSessionCharacterCurrent(identity) && p.dungeon.runtime == nil },
		}, s.gameplayNow())
	}()
	if err != nil {
		return reject(err)
	}
	pending := &currentProfessionChangePending{identity: identity, op: op, result: result}
	s.logGameEvent(p, "成长胶囊已提交", "opcode", op, "item_id", capsule.ItemID, "character_id", identity.character, "level", result.Character.Level, "grow_after", result.Transition.NewGrowType)
	return s.finishCurrentProfessionChange(p, pending)
}

// jumpingCapsuleSelectedGrow reads the job chosen in the capsule window.
// The client puts that job in exactly one of the three parameter fields and leaves the other two at zero.
func jumpingCapsuleSelectedGrow(fieldA, fieldB, fieldC uint32) (byte, bool) {
	var target uint32
	seen := 0
	for _, field := range []uint32{fieldA, fieldB, fieldC} {
		if field == 0 {
			continue
		}
		if field > 15 {
			return 0, false
		}
		seen++
		target = field
	}
	if seen != 1 {
		return 0, false
	}
	return byte(target), true
}

func (s *Service) handleJumpingCapsuleAction(p *gameSession, body []byte) (bool, error) {
	if len(body) != 19 || binary.LittleEndian.Uint32(body[7:11]) != jumpingCapsuleActionIndex {
		return false, nil
	}
	slot := int16(binary.LittleEndian.Uint16(body[:2]))
	listType := body[2]
	fieldA := binary.LittleEndian.Uint32(body[3:7])
	fieldB := binary.LittleEndian.Uint32(body[11:15])
	fieldC := binary.LittleEndian.Uint32(body[15:19])
	target, targetOK := jumpingCapsuleSelectedGrow(fieldA, fieldB, fieldC)
	s.logGameEvent(p, "成长胶囊请求", "slot", slot, "list", listType, "field_a", fieldA, "field_b", fieldB, "field_c", fieldC, "target", target, "body_hex", hex.EncodeToString(body))
	fail := func(reason any) (bool, error) {
		s.logGameEvent(p, "成长胶囊被拒绝", "slot", slot, "list", listType, "reason", reason, "body_hex", hex.EncodeToString(body))
		ackSlot := slot
		if ackSlot < 0 {
			ackSlot = 0
		}
		return true, s.sendGameUpperRawClass(p, uint16(dnfenum.CmdPacketUseStackableAction), inventory.BuildStackableActionFailure(ackSlot, listType, byte(jumpingCapsuleActionIndex), 1), 1)
	}
	if p == nil || listType != 0 || slot < 0 || !targetOK {
		return fail("请求字段不符合成长胶囊")
	}
	p.professionChangeMu.Lock()
	defer p.professionChangeMu.Unlock()
	identity, bound := s.boundGameSessionCharacterSnapshot(p)
	if !bound || identity.generation == 0 {
		return fail("角色未绑定")
	}
	ctx, cancel := s.currentGuildContext()
	defer cancel()
	items, err := s.currentPVFItemCatalog()
	if err != nil || items == nil || items.source == nil {
		return fail("当前PVF不可用")
	}
	g, ok := s.repositoryGroup()
	if !ok || g.Inventory == nil {
		return fail("背包仓储不可用")
	}
	characterID := strconv.Itoa(int(identity.character))
	bag, found, err := g.Inventory.Load(ctx, characterID)
	if err != nil || !found {
		return fail("来源背包不可用")
	}
	stack, found := bag.Slots["0:"+strconv.Itoa(int(slot))]
	if !found || stack.ItemID <= 0 || stack.ItemID > 0xffffffff {
		return fail("来源胶囊不存在")
	}
	def, err := items.ResolveItem(uint32(stack.ItemID))
	if err != nil || def.Kind != dungeonDropItemStackable {
		return fail("来源不是堆叠道具")
	}
	doc, err := parseDungeonCardPVFDocument(items.source, def.PVFPath)
	if err != nil {
		return fail(err)
	}
	capsule, ok, err := currentJumpingCapsule(stack.ItemID, def.PVFPath, doc)
	if err != nil || !ok {
		return fail("来源不是成长胶囊")
	}
	if err := s.commitJumpingCapsule(p, uint16(dnfenum.CmdPacketUseStackableAction), identity, slot, target, capsule); err != nil {
		return true, err
	}
	return true, nil
}
