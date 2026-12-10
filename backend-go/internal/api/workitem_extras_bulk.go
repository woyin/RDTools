package api

import (
	"encoding/json"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// workItemBatch validates and normalizes bulk requests before passing the actor and revision checks to the store.
func (s *Server) workItemBatch(statusOnly bool) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		user, ok := s.requireDraftUser(w, r)
		if !ok {
			return
		}
		var input store.WorkItemBatchEdit
		if json.Unmarshal(readBody(r), &input) != nil || len(input.IDs) == 0 || (!statusOnly && len(input.IDs) > 500) {
			writeDetail(w, 422, "批量请求格式无效", nil)
			return
		}
		for i, id := range input.IDs {
			if !uuidPattern.MatchString(id) {
				writeDetail(w, 422, "ids 必须包含有效事项 ID", nil)
				return
			}
			input.IDs[i] = strings.ToLower(id)
		}
		revisions := make(map[string]int, len(input.Expected))
		for id, revision := range input.Expected {
			if !uuidPattern.MatchString(id) || revision < 1 {
				writeDetail(w, 422, "expected_revisions 无效", nil)
				return
			}
			revisions[strings.ToLower(id)] = revision
		}
		input.Expected = revisions
		if statusOnly && input.Status == nil {
			writeDetail(w, 422, "status 为必填字段", nil)
			return
		}
		if !statusOnly && !workItemBatchEditFields(w, &input) {
			return
		}
		items, failures, err := s.store.ApplyWorkItemBatch(r.Context(), store.Principal(user.ID, user.Role == "admin"), input, statusOnly)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		if len(failures) > 0 {
			writeJSON(w, workItemBatchFailureStatus(failures), errorBody{Detail: map[string]any{"errors": failures}})
			return
		}
		responses := make([]workItemResponse, 0, len(items))
		for _, item := range items {
			responses = append(responses, toWorkItemResponse(item))
		}
		if err = s.attachSprints(r.Context(), responses); err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		writeJSON(w, 200, responses)
	}
}

func workItemBatchFailureStatus(failures []store.WorkItemBatchFailure) int {
	for _, failure := range failures {
		if failure.Code == "revision_conflict" {
			return http.StatusConflict
		}
	}
	return http.StatusUnprocessableEntity
}

func cleanBatchLabels(labels []string) []string {
	result := make([]string, 0, len(labels))
	for _, label := range labels {
		if label = strings.TrimSpace(label); label != "" {
			result = append(result, label)
		}
	}
	return result
}

func workItemBatchEditFields(w http.ResponseWriter, input *store.WorkItemBatchEdit) bool {
	var invalid bool
	input.AddLabels = cleanBatchLabels(input.AddLabels)
	input.RemoveLabels = cleanBatchLabels(input.RemoveLabels)
	for _, id := range []*string{input.Owner, input.Sprint, input.Component} {
		invalid = invalid || (id != nil && !uuidPattern.MatchString(*id))
	}
	if input.Priority != nil {
		switch *input.Priority {
		case "critical", "high", "medium", "low":
		default:
			invalid = true
		}
	}
	if invalid {
		writeDetail(w, 422, "批量编辑参数无效", nil)
		return false
	}
	if input.Status == nil && input.Owner == nil && input.Priority == nil && input.Sprint == nil && input.Component == nil && len(input.AddLabels) == 0 && len(input.RemoveLabels) == 0 {
		writeJSON(w, 422, errorBody{Detail: map[string]any{"errors": []store.WorkItemBatchFailure{{ID: input.IDs[0], Code: "invalid_transition", Reason: "批量编辑至少需要一个编辑操作"}}}})
		return false
	}
	return true
}
