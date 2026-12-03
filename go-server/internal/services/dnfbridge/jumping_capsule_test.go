package dnfbridge

import (
	"testing"

	dnfpvf "longheng.io/server/internal/modules/dnf/pvf"
)

func TestCurrentJumpingCapsuleReadsYuyouDefinition(t *testing.T) {
	text := "[name]\n`宇尤的黄金成长胶囊`\n[stackable type]\n`[etc]` 0\n[maximum level]\n10\n[action type]\n`[jumping lv]`\n[/action type]\n[increase status type]\n`[levelUpByTable]` 1 10 85\n[/increase status type]\n[action usable place]\n`[seria room]`\n[/action usable place]\n"
	doc, err := dnfpvf.Parse("stackable/cash/chn_490702738.stk", text)
	if err != nil {
		t.Fatal(err)
	}
	got, ok, err := currentJumpingCapsule(490702738, "stackable/cash/chn_490702738.stk", doc)
	if err != nil || !ok || got.MinimumLevel != 1 || got.MaximumLevel != 10 || got.TargetLevel != 85 || len(got.Places) != 1 || got.Places[0] != "[seria room]" {
		t.Fatalf("capsule=%+v ok=%t err=%v", got, ok, err)
	}
}

func TestJumpingCapsuleSelectedGrowUsesTheOnlyParameter(t *testing.T) {
	got, ok := jumpingCapsuleSelectedGrow(4, 0, 0)
	if !ok || got != 4 {
		t.Fatalf("first field target=%d ok=%t", got, ok)
	}
	if _, ok := jumpingCapsuleSelectedGrow(4, 2, 0); ok {
		t.Fatal("two job fields must be rejected")
	}
	if _, ok := jumpingCapsuleSelectedGrow(0, 0, 0); ok {
		t.Fatal("missing job must be rejected")
	}
}

func TestCurrentJumpingCapsuleIgnoresClassChangeBooks(t *testing.T) {
	doc, err := dnfpvf.Parse("book.stk", "[action type]\n`[class change]`\n[/action type]\n")
	if err != nil {
		t.Fatal(err)
	}
	if _, ok, err := currentJumpingCapsule(1, "book.stk", doc); err != nil || ok {
		t.Fatalf("book recognized as capsule ok=%t err=%v", ok, err)
	}
}
