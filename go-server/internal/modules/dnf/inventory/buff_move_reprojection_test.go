package inventory

import (
	"context"
	"testing"

	"longheng.io/server/internal/modules/dnf/alignedcmd"
	"longheng.io/server/internal/modules/dnf/buffswap"
	"longheng.io/server/internal/modules/dnf/dnfenum"
	repo "longheng.io/server/internal/modules/dnf/repository"
	"longheng.io/server/internal/modules/dnf/repository/memory"
)

func TestBuffSwapBagSwapRequestsRefreshAndPreservesInstance(t *testing.T) {
	ctx := context.Background()
	repos := memory.NewMemoryGroup()
	if err := repos.Account.Save(ctx, repo.AccountRecord{
		AccountID: "account77",
		Metadata:  map[string]string{"account_cargo_created": "true", "account_cargo_level": "8"},
	}); err != nil {
		t.Fatal(err)
	}
	if err := repos.Character.Save(ctx, repo.CharacterRecord{
		CharacterID: "77",
		AccountID:   "account77",
	}); err != nil {
		t.Fatal(err)
	}
	if err := repos.Inventory.Save(ctx, repo.InventoryRecord{
		CharacterID: "77",
		Slots: map[string]repo.ItemStack{
			"0:12": {ItemID: 100110119, Count: 1, Extra: map[string]string{"item_kind": "equipment"}},
			"0:16": {ItemID: 106000090, Count: 1, Extra: map[string]string{"item_kind": "equipment"}},
			"0:18": {ItemID: 106000090, Count: 1, Extra: map[string]string{"item_kind": "equipment"}},
		},
		Warehouse: map[string]repo.ItemStack{
			"2:0": {ItemID: 9001, Count: 1, Extra: map[string]string{"item_kind": "equipment"}},
		},
	}); err != nil {
		t.Fatal(err)
	}
	if err := buffswap.ApplyCurrent(ctx, repos, "77", "account77", buffswap.Command{
		Skill: 306,
		Slot:  12,
		List:  listTypeMain,
		Index: 16,
	}); err != nil {
		t.Fatal(err)
	}
	before, err := buffswap.LoadResolvedOwned(ctx, repos, "77", "account77")
	if err != nil {
		t.Fatal(err)
	}
	instance := before.State.Slots[12].Instance
	if instance == "" || before.State.Slots[12].Index != 16 {
		t.Fatalf("fixture registration=%+v", before.State)
	}

	handler := NewHandler()
	// Swap registered item B (0:16) with different equipment A (0:12).
	swapRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypeMain, 16, 106000090, 1, listTypeMain, 12, 100110119, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !swapRes.Handled || !swapRes.ResponseAllowed || !swapRes.RefreshSelectedBuffRegistration {
		t.Fatalf("bag swap did not request Buff reprojection: %+v", swapRes)
	}
	afterSwap, err := buffswap.LoadResolvedOwned(ctx, repos, "77", "account77")
	if err != nil {
		t.Fatal(err)
	}
	if got := afterSwap.State.Slots[12]; got.Instance != instance || got.ItemID != 106000090 || got.List != listTypeMain || got.Index != 12 {
		t.Fatalf("resolved registration after bag swap=%+v, want B at 0:12", got)
	}

	// Swap registered item B (0:12) with same-template item (0:18).
	sameTemplateRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypeMain, 12, 106000090, 1, listTypeMain, 18, 106000090, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !sameTemplateRes.Handled || !sameTemplateRes.ResponseAllowed || !sameTemplateRes.RefreshSelectedBuffRegistration {
		t.Fatalf("same-template bag swap did not request Buff reprojection: %+v", sameTemplateRes)
	}
	afterSame, err := buffswap.LoadResolvedOwned(ctx, repos, "77", "account77")
	if err != nil {
		t.Fatal(err)
	}
	if got := afterSame.State.Slots[12]; got.Instance != instance || got.List != listTypeMain || got.Index != 18 {
		t.Fatalf("resolved registration after same-template swap=%+v, want B at 0:18", got)
	}

	// Noop move (same slot) must not request Buff refresh.
	noopRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypeMain, 18, 106000090, 1, listTypeMain, 18, 106000090, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if noopRes.RefreshSelectedBuffRegistration {
		t.Fatalf("noop move unexpectedly requested Buff reprojection: %+v", noopRes)
	}

	// Personal cargo internal move cannot move a Buff-registered slot.
	cargoRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypePersonalCargo, 0, 9001, 1, listTypePersonalCargo, 1, 0, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !cargoRes.Handled || !cargoRes.ResponseAllowed || cargoRes.RefreshSelectedBuffRegistration {
		t.Fatalf("personal cargo internal move unexpectedly requested Buff reprojection: %+v", cargoRes)
	}

	// Main bag <-> account cargo move must request Buff reprojection on both legs.
	toCargoRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypeMain, 18, 106000090, 1, listTypeAccountCargo, 0, 0, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !toCargoRes.Handled || !toCargoRes.ResponseAllowed || !toCargoRes.RefreshSelectedBuffRegistration {
		t.Fatalf("bag->account cargo move did not request Buff reprojection: %+v", toCargoRes)
	}
	fromCargoRes, err := handler.Handle(ctx, alignedcmd.Request{
		Opcode:              uint16(dnfenum.CmdPacketMoveItemspace),
		Body:                currentMoveItemspaceBody(listTypeAccountCargo, 0, 106000090, 1, listTypeMain, 20, 0, 0, -1),
		AccountID:           "account77",
		SelectedCharacterID: 77,
		Repositories:        repos,
	})
	if err != nil {
		t.Fatal(err)
	}
	if !fromCargoRes.Handled || !fromCargoRes.ResponseAllowed || !fromCargoRes.RefreshSelectedBuffRegistration {
		t.Fatalf("account cargo->bag move did not request Buff reprojection: %+v", fromCargoRes)
	}
	afterReturn, err := buffswap.LoadResolvedOwned(ctx, repos, "77", "account77")
	if err != nil {
		t.Fatal(err)
	}
	if got := afterReturn.State.Slots[12]; got.Instance != instance || got.List != listTypeMain || got.Index != 20 {
		t.Fatalf("resolved registration after cargo roundtrip=%+v, want B at 0:20", got)
	}
}
