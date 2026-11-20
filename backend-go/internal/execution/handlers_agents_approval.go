package execution

import (
	"context"
	"encoding/json"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// applyApprovedWorkItem uses the same transaction and work-item effects as HTTP writes.
func (h agentJobHandler) applyApprovedWorkItem(ctx context.Context, tx pgx.Tx, binding store.ApprovalResumeBinding) (string, error) {
	raw, err := json.Marshal(binding.Arguments)
	if err != nil {
		return "", err
	}
	var args struct {
		Title       string  `json:"title"`
		Description *string `json:"description"`
		Type        string  `json:"item_type"`
		Priority    string  `json:"priority"`
		WorkItem    string  `json:"work_item_id"`
		Assignee    string  `json:"assignee_id"`
		Status      string  `json:"new_status"`
		Revision    *int    `json:"expected_revision"`
	}
	if err = json.Unmarshal(raw, &args); err != nil {
		return "", err
	}
	p := binding.Initiator
	const entrypoint = "agent_approval_resume"
	var item store.WorkItem
	switch binding.Tool {
	case "create_test_case":
		if err := authz.EnsureProjectPermission(ctx, tx, p, &binding.ProjectID, authz.ResourceTesting, authz.ActionCreate); err != nil {
			return "", err
		}
		title := strings.TrimSpace(args.Title)
		if title == "" {
			return "", errors.New("empty test case title")
		}
		data := map[string]any{"project_id": binding.ProjectID, "title": title, "priority": "medium", "type": "functional", "status": "draft", "ai_generated": false, "covered_acceptance_item_ids": []string{}}
		for _, key := range []string{"description", "preconditions", "steps", "expected_result"} {
			if value := binding.Arguments[key]; value != nil {
				data[key] = value
			}
		}
		if args.WorkItem != "" {
			var id string
			if err := tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid FOR SHARE`, args.WorkItem, binding.ProjectID).Scan(&id); err != nil {
				return "", err
			}
			if err := authz.EnsureProjectPermission(ctx, tx, p, &binding.ProjectID, authz.ResourceWorkItems, authz.ActionView); err != nil {
				return "", err
			}
			data["work_item_id"] = id
		}
		created, err := store.CreateAgentTestCaseTx(ctx, tx, data)
		if err != nil {
			return "", err
		}
		receipt, err := json.Marshal(map[string]any{"test_case_id": created["id"]})
		return string(receipt), err
	case "create_work_item":
		args.Title = strings.TrimSpace(args.Title)
		if args.Title == "" {
			return "", errors.New("empty work item title")
		}
		if args.Type == "" {
			args.Type = "task"
		}
		if args.Priority == "" {
			args.Priority = "medium"
		}
		item, err = h.db.CreateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, store.WorkItemCreate{Entrypoint: entrypoint, Title: args.Title, Description: args.Description, Type: args.Type, Status: "needs_triage", Priority: args.Priority, ProjectID: &binding.ProjectID})
	case "assign_work_item", "update_work_item_status":
		var id string
		if err = tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid FOR UPDATE`, args.WorkItem, binding.ProjectID).Scan(&id); err != nil {
			return "", err
		}
		if binding.Tool == "assign_work_item" {
			item, err = h.db.UpdateWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, id, store.WorkItemUpdate{Entrypoint: entrypoint, ExpectedRevision: args.Revision, Fields: map[string]any{"owner_id": args.Assignee}})
		} else {
			item, err = h.db.TransitionWorkItemTx(ctx, tx, p.UserID, p.IsAdmin, id, args.Status, args.Revision, entrypoint)
		}
	default:
		return "", errors.New("approved tool has no registered executor")
	}
	if err != nil {
		return "", err
	}
	receipt, err := json.Marshal(map[string]string{"work_item_id": item.ID})
	return string(receipt), err
}
