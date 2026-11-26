package api

import (
	"encoding/json"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// legacyWorkItemBulk validates legacy bulk operation input and passes the authenticated actor to the store.
func (s *Server) legacyWorkItemBulk(w http.ResponseWriter, r *http.Request) {
	user, ok := s.requireDraftUser(w, r)
	if !ok {
		return
	}
	var body struct {
		Project   json.RawMessage              `json:"project_id"`
		Team      json.RawMessage              `json:"team_id"`
		Portfolio json.RawMessage              `json:"portfolio_id"`
		Create    []map[string]json.RawMessage `json:"create"`
		Update    []map[string]json.RawMessage `json:"update"`
		Delete    []struct {
			ID string `json:"id"`
		} `json:"delete"`
	}
	if json.Unmarshal(readBody(r), &body) != nil {
		writeDetail(w, 422, "批量请求格式无效", nil)
		return
	}
	var input store.LegacyWorkItemBulk
	for _, scope := range []struct {
		value json.RawMessage
		dest  **string
	}{{body.Project, &input.Project}, {body.Team, &input.Team}, {body.Portfolio, &input.Portfolio}} {
		if len(scope.value) == 0 {
			continue
		}
		value, err := optionalUUID(scope.value)
		if err != nil {
			writeDetail(w, 422, "批量请求范围 ID 无效", nil)
			return
		}
		*scope.dest = value
	}
	for _, row := range body.Create {
		raw := map[string]json.RawMessage{"type": json.RawMessage(`"task"`)}
		for _, key := range []string{"title", "description", "type", "priority", "owner_id", "parent_id", "tags"} {
			if value, ok := row[key]; ok {
				raw[key] = value
			}
		}
		item, err := buildCreateInput(raw)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		item.ProjectID, item.TeamID, item.PortfolioID = input.Project, input.Team, input.Portfolio
		input.Create = append(input.Create, item)
	}
	for _, row := range body.Update {
		id, err := stringValue(row["id"])
		if err != nil || !uuidPattern.MatchString(id) {
			writeDetail(w, 422, "更新事项 ID 无效", nil)
			return
		}
		raw := map[string]json.RawMessage{}
		for _, key := range []string{"title", "description", "type", "status", "priority", "owner_id", "tags", "due_date", "start_date", "original_estimate", "remaining_estimate", "completion_percentage", "expected_revision"} {
			if value, ok := row[key]; ok {
				raw[key] = value
			}
		}
		item, err := buildUpdateInput(raw)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		input.Update = append(input.Update, store.LegacyWorkItemUpdate{ID: id, Change: item})
	}
	for _, row := range body.Delete {
		if !uuidPattern.MatchString(row.ID) {
			writeDetail(w, 422, "删除事项 ID 无效", nil)
			return
		}
		input.Delete = append(input.Delete, row.ID)
	}
	result, err := s.store.ApplyLegacyWorkItemBulk(r.Context(), store.Principal(user.ID, user.Role == "admin"), input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	created, updated := make([]workItemResponse, 0, len(result.Created)), make([]workItemResponse, 0, len(result.Updated))
	for _, item := range result.Created {
		created = append(created, toWorkItemResponse(item))
	}
	for _, item := range result.Updated {
		updated = append(updated, toWorkItemResponse(item))
	}
	if err = s.attachSprints(r.Context(), created); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err = s.attachSprints(r.Context(), updated); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, map[string]any{"created": created, "updated": updated, "deleted": result.Deleted, "errors": result.Errors})
}
