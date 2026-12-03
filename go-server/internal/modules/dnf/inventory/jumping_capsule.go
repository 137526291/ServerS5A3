package inventory

import (
	"context"
	"math"
	"strconv"
	"strings"
	"time"

	"longheng.io/server/internal/modules/dnf/jobmap"
	"longheng.io/server/internal/modules/dnf/profession"
	"longheng.io/server/internal/modules/dnf/progression"
	"longheng.io/server/internal/modules/dnf/quest"
	repo "longheng.io/server/internal/modules/dnf/repository"
	"longheng.io/server/internal/modules/dnf/skill"
)

// JumpingCapsule is the server reading of a `[jumping lv]` item.
// LevelUpByTable's three numbers are the usable level band and the absolute target.
type JumpingCapsule struct {
	ItemID                     int64
	PVFPath                    string
	MinimumLevel, MaximumLevel int
	TargetLevel                int
	Places                     []string
}

type JumpingCapsuleRequest struct {
	AccountID, CharacterID string
	Slot                   int16
	Target                 byte
	Capsule                JumpingCapsule
	LevelCap               int
	Profiles               *profession.Profiles
	Skills                 *skill.Table
	Quests                 *quest.Catalog
	Tables                 *progression.Tables
	PointBaseline          func(repo.CharacterRecord) (repo.SkillPointState, error)
	Revalidate             func() bool
}

// ApplyJumpingCapsule consumes one capsule, raises the character to the PVF target
// level, and commits the selected first grow type. The character must still be
// unclassed; the client's job picker is that first grow type.
func ApplyJumpingCapsule(ctx context.Context, g repo.Group, req JumpingCapsuleRequest, now time.Time) (ProfessionChangeResult, error) {
	d := req.Capsule
	if g.CharacterSettlement == nil || req.Profiles == nil || req.Skills == nil || req.Quests == nil || req.Tables == nil || req.PointBaseline == nil || req.Revalidate == nil || now.IsZero() ||
		req.AccountID == "" || req.CharacterID == "" || req.Slot < 0 || req.Target == 0 || req.Target > 15 || req.LevelCap < 1 ||
		d.ItemID <= 0 || d.PVFPath == "" || d.MinimumLevel < 1 || d.MaximumLevel < d.MinimumLevel || d.MaximumLevel >= d.TargetLevel || d.TargetLevel > req.LevelCap {
		return ProfessionChangeResult{}, ErrProfessionChange
	}
	var result ProfessionChangeResult
	err := g.CharacterSettlement.WithinCharacterSettlement(ctx, req.CharacterID, func(tx repo.Group) error {
		if tx.Character == nil || tx.Skill == nil || tx.Quest == nil || tx.Inventory == nil || !req.Revalidate() {
			return ErrProfessionChange
		}
		c, found, err := tx.Character.Load(ctx, req.CharacterID)
		if err != nil {
			return err
		}
		if !found || c.CharacterID != req.CharacterID || c.AccountID != req.AccountID || c.Stats["delete_flag"] != 0 || c.Stats["is_hardcore_mode"] != 0 || c.Level < d.MinimumLevel || c.Level > d.MaximumLevel {
			return ErrProfessionChange
		}
		job, err := strconv.Atoi(c.Job)
		grow, valid := repo.CharacterGrowTypeInDomain(c)
		if err != nil || !jobmap.Valid(job) || !valid {
			return ErrProfessionChange
		}
		first, stage := profession.Decode(byte(grow))
		if first != 0 || stage != 0 {
			return ErrProfessionChange
		}
		bag, found, err := tx.Inventory.Load(ctx, req.CharacterID)
		if err != nil {
			return err
		}
		if !found || bag.CharacterID != req.CharacterID {
			return ErrProfessionChange
		}
		key := slotKey(listTypeMain, req.Slot)
		stack, found := bag.Slots[key]
		if !found || stack.ItemID != d.ItemID || !levelUpTicketStackUsable(stack, now) {
			return ErrProfessionChange
		}
		if p := strings.TrimSpace(stack.Extra["pvf_path"]); p != "" && !strings.EqualFold(strings.ReplaceAll(p, "\\", "/"), d.PVFPath) {
			return ErrProfessionChange
		}
		skillRec, found, err := tx.Skill.Load(ctx, req.CharacterID)
		if err != nil {
			return err
		}
		if !found || skillRec.CharacterID != req.CharacterID {
			return ErrProfessionChange
		}
		exp, present := c.Stats["exp"]
		if !present || exp < 0 || exp > math.MaxUint32 {
			return progression.ErrExperienceOutOfRange
		}
		next, err := req.Tables.ThresholdToNext(c.Level)
		if err != nil {
			return err
		}
		if uint32(exp) >= next {
			return progression.ErrExperienceOutOfRange
		}
		total, err := req.Tables.ThresholdToNext(d.TargetLevel - 1)
		if err != nil || total <= uint32(exp) {
			return ErrProfessionChange
		}
		plan, err := req.Tables.PlanExperienceAndSkillPoints(c.Level, uint32(exp), total-uint32(exp), req.LevelCap, skillRec.Points)
		if err != nil || plan.Experience.NewLevel != d.TargetLevel || plan.Experience.Saturated {
			return ErrProfessionChange
		}
		c, skillRec, bag = repo.CloneCharacter(c), repo.CloneSkill(skillRec), repo.CloneInventory(bag)
		if err := progression.ApplyCharacterExperience(&c, &skillRec, d.TargetLevel, plan.Experience.NewExperience, plan.SkillPoints.New, now); err != nil {
			return err
		}
		transition, err := req.Profiles.PlanTransition(byte(job), byte(grow), profession.Request{Kind: profession.KindClassChange, ChainType: 1, GrowNumber: req.Target, JobChangeQuest: 1})
		if err != nil {
			return err
		}
		points, err := req.PointBaseline(c)
		if err != nil || points.SyncedLevel != c.Level {
			return ErrProfessionChange
		}
		points.RemainingSP, points.RemainingTP = points.TotalSP, points.TotalTP
		skillRec, err = req.Profiles.ApplySkillTransition(req.Skills, byte(job), c.Level, transition, skillRec, points)
		if err != nil {
			return err
		}
		q, found, err := tx.Quest.Load(ctx, req.CharacterID)
		if err != nil {
			return err
		}
		if !found {
			q = repo.QuestRecord{CharacterID: req.CharacterID}
		}
		if q.CharacterID != req.CharacterID {
			return ErrProfessionChange
		}
		q, err = req.Quests.PlanBranchChangeQuests(q, job, int(transition.NewGrowType), c.Level, true, now)
		if err != nil {
			return err
		}
		c.Stats["grow_type"] = int64(transition.NewGrowType)
		stack = cloneStack(stack)
		stack.Count--
		if stack.Count == 0 {
			delete(bag.Slots, key)
		} else {
			updateStackRawAmount(&stack)
			bag.Slots[key] = stack
		}
		bag.UpdatedAt = now
		c.UpdatedAt, skillRec.UpdatedAt = now, now
		if err := repo.SaveInventoryFields(ctx, tx.Inventory, bag, repo.InventoryFieldSlots); err != nil {
			return err
		}
		if err := repo.SaveCharacterFields(ctx, tx.Character, c, repo.CharacterFieldBase, repo.CharacterFieldStats); err != nil {
			return err
		}
		if err := repo.SaveSkillFields(ctx, tx.Skill, skillRec, repo.SkillFieldSkills, repo.SkillFieldLayouts, repo.SkillFieldCooldowns, repo.SkillFieldPoints, repo.SkillFieldTrees); err != nil {
			return err
		}
		if err := repo.SaveQuestFields(ctx, tx.Quest, q, repo.QuestFieldStates, repo.QuestFieldProgress); err != nil {
			return err
		}
		if !req.Revalidate() {
			return ErrProfessionChange
		}
		result = ProfessionChangeResult{Character: c, Skill: skillRec, Quest: q, Transition: transition, ChangedSlots: []int16{req.Slot}}
		return nil
	})
	if err != nil {
		return ProfessionChangeResult{}, err
	}
	return result, nil
}
