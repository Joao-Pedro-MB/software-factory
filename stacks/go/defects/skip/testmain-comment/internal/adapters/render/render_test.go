package render_test

import (
	"testing"

	"app/internal/adapters/render"
	"app/internal/domain"
)

func TestLabelNamesAKind(t *testing.T) {
	t.Parallel()
	if render.Label(domain.KindRefund) == "" {
		t.Fatal("no label")
	}
}
