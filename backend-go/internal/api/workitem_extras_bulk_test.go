package api

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func TestWorkItemBatchFailureStatusPrecedence(t *testing.T) {
	mixed := []store.WorkItemBatchFailure{
		{ID: "id-1", Code: "invalid_transition", Reason: "not allowed"},
		{ID: "id-2", Code: "revision_conflict", Reason: "stale revision"},
	}
	if got := workItemBatchFailureStatus(mixed); got != http.StatusConflict {
		t.Fatalf("expected 409 when revision_conflict is present, got %d", got)
	}
	workflowOnly := []store.WorkItemBatchFailure{
		{ID: "id-1", Code: "invalid_transition", Reason: "not allowed"},
		{ID: "id-3", Code: "not_found", Reason: "missing"},
	}
	if got := workItemBatchFailureStatus(workflowOnly); got != http.StatusUnprocessableEntity {
		t.Fatalf("expected 422 for workflow/not_found failures without revision conflict, got %d", got)
	}
}

func TestWriteWorkItemError403NonDisclosure(t *testing.T) {
	s := &Server{}
	for _, err := range []error{store.ErrNoItemAccess, authz.ErrNotProjectMember, authz.ErrPermissionDenied} {
		rec := httptest.NewRecorder()
		s.writeWorkItemError(rec, err)
		if rec.Code != http.StatusForbidden {
			t.Fatalf("expected 403 for %v, got %d", err, rec.Code)
		}
		if strings.Contains(rec.Body.String(), "errors") {
			t.Fatalf("403 response must not disclose per-item error list: %s", rec.Body.String())
		}
	}
}
