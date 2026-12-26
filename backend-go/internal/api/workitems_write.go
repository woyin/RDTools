package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

var (
	workItemTypes = map[string]bool{
		"requirement": true, "epic": true, "story": true, "subtask": true, "bug": true,
		"change": true, "task": true, "idea": true, "decision_follow_up": true,
		"technical_debt": true,
	}
	workItemPriorities  = map[string]bool{"critical": true, "high": true, "medium": true, "low": true}
	workItemResolutions = map[string]bool{
		"done": true, "wont_do": true, "duplicate": true, "cannot_reproduce": true, "obsolete": true,
	}
	uuidPattern = regexp.MustCompile(`^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$`)
)

// validationError marks a request that must answer 422 like FastAPI.
type validationError struct{ detail string }

// Error returns the validation failure detail used in the HTTP response.
func (e validationError) Error() string { return e.detail }

type transitionTargetResponse struct {
	ToStatus   string `json:"to_status"`
	ToCategory string `json:"to_category"`
	Source     string `json:"source"`
}

type transitionsResponse struct {
	WorkItemID      string                     `json:"work_item_id"`
	CurrentStatus   string                     `json:"current_status"`
	CurrentCategory string                     `json:"current_category"`
	Transitions     []transitionTargetResponse `json:"transitions"`
}

func decodeRawObject(body []byte) (map[string]json.RawMessage, error) {
	if len(body) == 0 {
		return nil, validationError{detail: "body required"}
	}
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(body, &raw); err != nil {
		// Keep the decoder error attached: the 422 body reports its offset.
		return nil, fmt.Errorf("body must be an object: %w", err)
	}
	return raw, nil
}

func isNull(raw json.RawMessage) bool {
	return string(raw) == "null"
}

// stringValue reads a JSON string, rejecting other types like Pydantic does.
func stringValue(raw json.RawMessage) (string, error) {
	var value string
	if err := json.Unmarshal(raw, &value); err != nil {
		return "", validationError{detail: "expected a string"}
	}
	return value, nil
}

func optionalString(raw json.RawMessage) (*string, error) {
	if isNull(raw) {
		return nil, nil
	}
	value, err := stringValue(raw)
	if err != nil {
		return nil, err
	}
	return &value, nil
}

func optionalUUID(raw json.RawMessage) (*string, error) {
	value, err := optionalString(raw)
	if err != nil {
		return nil, err
	}
	if value != nil && !uuidPattern.MatchString(*value) {
		return nil, validationError{detail: "invalid uuid"}
	}
	return value, nil
}

func optionalFloat(raw json.RawMessage, minimum *float64) (*float64, error) {
	if isNull(raw) {
		return nil, nil
	}
	var value float64
	if err := json.Unmarshal(raw, &value); err != nil {
		return nil, validationError{detail: "expected a number"}
	}
	if minimum != nil && value < *minimum {
		return nil, validationError{detail: "value out of range"}
	}
	return &value, nil
}

func optionalDate(raw json.RawMessage) (*time.Time, error) {
	value, err := optionalString(raw)
	if err != nil {
		return nil, err
	}
	if value == nil {
		return nil, nil
	}
	parsed, parseErr := time.Parse("2006-01-02", *value)
	if parseErr != nil {
		return nil, validationError{detail: "invalid date"}
	}
	return &parsed, nil
}

func optionalInt(raw json.RawMessage, minimum int) (*int, error) {
	if isNull(raw) {
		return nil, nil
	}
	var value int
	if err := json.Unmarshal(raw, &value); err != nil {
		return nil, validationError{detail: "expected an integer"}
	}
	if value < minimum {
		return nil, validationError{detail: "value out of range"}
	}
	return &value, nil
}

func enumValue(raw json.RawMessage, allowed map[string]bool) (string, error) {
	value, err := stringValue(raw)
	if err != nil {
		return "", err
	}
	if !allowed[value] {
		return "", validationError{detail: "invalid enum value"}
	}
	return value, nil
}

func rawJSONValue(raw json.RawMessage) ([]byte, error) {
	if len(raw) == 0 {
		return nil, nil
	}
	return raw, nil
}

// buildCreateInput applies work-item defaults and validates supplied fields, including the date range, before building the store input.
func buildCreateInput(raw map[string]json.RawMessage) (store.WorkItemCreate, error) {
	input := store.WorkItemCreate{
		Type:           "requirement",
		Status:         "needs_triage",
		Priority:       "medium",
		Clarifications: json.RawMessage("[]"),
	}
	title, ok := raw["title"]
	if !ok {
		return input, validationError{detail: "title is required"}
	}
	parsedTitle, err := stringValue(title)
	if err != nil {
		return input, err
	}
	input.Title = parsedTitle
	if value, ok := raw["type"]; ok && !isNull(value) {
		enum, err := enumValue(value, workItemTypes)
		if err != nil {
			return input, err
		}
		input.Type = enum
	}
	if value, ok := raw["priority"]; ok && !isNull(value) {
		enum, err := enumValue(value, workItemPriorities)
		if err != nil {
			return input, err
		}
		input.Priority = enum
	}
	if value, ok := raw["status"]; ok && !isNull(value) {
		status, err := stringValue(value)
		if err != nil {
			return input, err
		}
		input.Status = status
	}
	for name, target := range map[string]**string{
		"description":           &input.Description,
		"acceptance_criteria":   &input.AcceptanceCriteria,
		"risk":                  &input.Risk,
		"tags":                  &input.Tags,
		"source_summary":        &input.SourceSummary,
		"execution_constraints": &input.ExecutionConstraints,
		"requirement_kind":      &input.RequirementKind,
		"business_value":        &input.BusinessValue,
		"value_outcome":         &input.ValueOutcome,
		"value_metric":          &input.ValueMetric,
		"stakeholder":           &input.Stakeholder,
	} {
		value, ok := raw[name]
		if !ok {
			continue
		}
		parsed, err := optionalString(value)
		if err != nil {
			return input, err
		}
		*target = parsed
	}
	if err := workItemCreatePlanning(raw, &input); err != nil {
		return input, err
	}
	if err := workItemCreateLists(raw, &input); err != nil {
		return input, err
	}
	if input.StartDate != nil && input.DueDate != nil && input.StartDate.After(*input.DueDate) {
		return input, validationError{detail: "开始日期不能晚于截止日期"}
	}
	return input, nil
}

// buildUpdateInput turns the PUT body into column changes, mirroring
// WorkItemUpdate(exclude_unset=True).
func buildUpdateInput(raw map[string]json.RawMessage) (store.WorkItemUpdate, error) {
	input := store.WorkItemUpdate{Fields: map[string]any{}}
	for name, value := range raw {
		switch name {
		case "title":
			parsed, err := stringValue(value)
			if err != nil {
				return input, err
			}
			input.Fields["title"] = parsed
		case "type":
			enum, err := enumValue(value, workItemTypes)
			if err != nil {
				return input, err
			}
			input.Fields["type"] = enum
		case "priority":
			enum, err := enumValue(value, workItemPriorities)
			if err != nil {
				return input, err
			}
			input.Fields["priority"] = enum
		case "status":
			if isNull(value) {
				continue
			}
			status, err := stringValue(value)
			if err != nil {
				return input, err
			}
			input.Status = &status
		case "resolution":
			if isNull(value) {
				input.Fields["resolution"] = nil
				continue
			}
			enum, err := enumValue(value, workItemResolutions)
			if err != nil {
				return input, err
			}
			input.Fields["resolution"] = enum
		case "description", "acceptance_criteria", "risk", "tags", "source_summary",
			"execution_constraints", "requirement_kind", "business_value", "value_outcome",
			"value_metric", "stakeholder":
			parsed, err := optionalString(value)
			if err != nil {
				return input, err
			}
			if parsed == nil {
				input.Fields[name] = nil
			} else {
				input.Fields[name] = *parsed
			}
		default:
			if err := workItemUpdateDetails(&input, name, value); err != nil {
				return input, err
			}
		}
	}
	return input, nil
}

func (s *Server) writeWorkItemError(w http.ResponseWriter, err error) {
	var transition store.TransitionError
	var statusErr store.StatusError
	var invalid validationError
	var rule store.RuleError
	var conflict *store.AdmissionError
	switch {
	case errors.As(err, &conflict):
		writeJSON(w, http.StatusConflict, conflict.Response())
	case errors.As(err, &invalid):
		writeJSON(w, http.StatusUnprocessableEntity, errorBody{Detail: []any{}})
	case errors.As(err, &rule):
		writeDetail(w, rule.Status, rule.Detail, nil)
	case errors.As(err, &transition):
		writeDetail(w, http.StatusUnprocessableEntity, transition.Detail, nil)
	case errors.As(err, &statusErr):
		writeDetail(w, http.StatusUnprocessableEntity, statusErr.Detail, nil)
	case errors.Is(err, store.ErrNotFound):
		writeDetail(w, http.StatusNotFound, "事项不存在", nil)
	case errors.Is(err, authz.ErrNotProjectMember), errors.Is(err, authz.ErrProjectNotFound):
		writeDetail(w, http.StatusForbidden, "当前用户不是项目成员", nil)
	case errors.Is(err, authz.ErrPermissionDenied):
		writeDetail(w, http.StatusForbidden, "当前角色没有执行该操作的权限", nil)
	case errors.Is(err, store.ErrNoItemAccess):
		writeDetail(w, http.StatusForbidden, "无权访问该事项", nil)
	case errors.Is(err, store.ErrRevisionConflict):
		writeDetail(w, http.StatusConflict, "事项已被其他人更新，请刷新后重试", nil)
	default:
		log.Printf("work item write failed: %v", err)
		writeDetail(w, http.StatusInternalServerError, "数据库错误", nil)
	}
}

func (s *Server) loadWorkItem(w http.ResponseWriter, r *http.Request, id, action string) (store.WorkItem, store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return store.WorkItem{}, store.User{}, false
	}
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("work_item_id"), id))
		return store.WorkItem{}, store.User{}, false
	}
	item, err := s.store.WorkItemByID(r.Context(), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	if err := store.EnsureWorkItemAccess(r.Context(), s.poolQuerier(), user.ID, user.Role == "admin", item, action); err != nil {
		s.writeWorkItemError(w, err)
		return store.WorkItem{}, store.User{}, false
	}
	return item, user, true
}

func (s *Server) createWorkItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	input, err := buildCreateInput(raw)
	if err != nil {
		writeFieldErrors(w, invalidValue(bodyLoc("body"), nil, ""))
		return
	}
	item, err := s.store.CreateWorkItem(r.Context(), user.ID, user.Role == "admin", input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeWorkItemWithSprint(w, r, http.StatusCreated, item)
}

func (s *Server) getWorkItem(w http.ResponseWriter, r *http.Request) {
	item, _, ok := s.loadWorkItem(w, r, r.PathValue("id"), "view")
	if !ok {
		return
	}
	s.writeWorkItemWithSprint(w, r, http.StatusOK, item)
}

func (s *Server) updateWorkItem(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	input, err := buildUpdateInput(raw)
	if err != nil {
		writeFieldErrors(w, invalidValue(bodyLoc("body"), nil, ""))
		return
	}
	input.Email = store.CommentEmailConfig{Enabled: strings.TrimSpace(s.cfg.Email.SMTPHost) != "" && strings.TrimSpace(s.cfg.Email.SMTPFrom) != "", AppBaseURL: s.cfg.Email.AppBaseURL}
	item, err := s.store.UpdateWorkItem(r.Context(), user.ID, user.Role == "admin", r.PathValue("id"), input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeWorkItemWithSprint(w, r, http.StatusOK, item)
}

// stringList parses a required JSON array of strings (labels).
func stringList(raw json.RawMessage) ([]string, error) {
	var values []string
	if err := json.Unmarshal(raw, &values); err != nil {
		return nil, validationError{detail: "expected a list of strings"}
	}
	return values, nil
}

func (s *Server) updateWorkItemStatus(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	raw, err := decodeRawObject(readBody(r))
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	statusRaw, ok := raw["status"]
	if !ok || isNull(statusRaw) {
		writeFieldErrors(w, missingField("body", "status"))
		return
	}
	status, err := stringValue(statusRaw)
	if err != nil {
		writeFieldErrors(w, invalidValue(bodyLoc("status"), nil, ""))
		return
	}
	var expected *int
	if value, ok := raw["expected_revision"]; ok {
		parsed, err := optionalInt(value, 1)
		if err != nil {
			writeFieldErrors(w, intField(bodyLoc("expected_revision"), string(value)))
			return
		}
		expected = parsed
	}
	item, err := s.store.TransitionWorkItem(r.Context(), user.ID, user.Role == "admin", r.PathValue("id"), status, expected)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeWorkItemWithSprint(w, r, http.StatusOK, item)
}

func (s *Server) workItemTransitions(w http.ResponseWriter, r *http.Request) {
	item, user, ok := s.loadWorkItem(w, r, r.PathValue("id"), "view")
	if !ok {
		return
	}
	targets, err := s.store.AllowedTransitions(r.Context(), user.ID, user.Role == "admin", item)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	category, err := s.store.StatusCategory(r.Context(), item)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response := transitionsResponse{
		WorkItemID:      item.ID,
		CurrentStatus:   item.Status,
		CurrentCategory: category,
		Transitions:     make([]transitionTargetResponse, 0, len(targets)),
	}
	sort.Slice(targets, func(i, j int) bool { return targets[i].ToStatus < targets[j].ToStatus })
	for _, target := range targets {
		response.Transitions = append(response.Transitions, transitionTargetResponse{
			ToStatus: target.ToStatus, ToCategory: target.ToCategory, Source: target.Source,
		})
	}
	writeJSON(w, http.StatusOK, response)
}

func readBody(r *http.Request) []byte {
	if r.Body == nil {
		return nil
	}
	buffer := make([]byte, 0, 1024)
	chunk := make([]byte, 4096)
	for {
		n, err := r.Body.Read(chunk)
		buffer = append(buffer, chunk[:n]...)
		if err != nil {
			break
		}
	}
	return buffer
}

func (s *Server) poolQuerier() store.Querier { return s.store }

// workItemCreatePlanning validates optional work-item references, dates, estimates, and progress fields.
func workItemCreatePlanning(raw map[string]json.RawMessage, input *store.WorkItemCreate) error {
	for name, target := range map[string]**string{
		"project_id":           &input.ProjectID,
		"portfolio_id":         &input.PortfolioID,
		"team_id":              &input.TeamID,
		"milestone_id":         &input.MilestoneID,
		"parent_id":            &input.ParentID,
		"owner_id":             &input.OwnerID,
		"target_repository_id": &input.TargetRepositoryID,
	} {
		value, ok := raw[name]
		if !ok {
			continue
		}
		parsed, err := optionalUUID(value)
		if err != nil {
			return err
		}
		*target = parsed
	}
	for name, target := range map[string]**time.Time{
		"due_date":   &input.DueDate,
		"start_date": &input.StartDate,
	} {
		value, ok := raw[name]
		if !ok {
			continue
		}
		parsed, err := optionalDate(value)
		if err != nil {
			return err
		}
		*target = parsed
	}
	zero := 0.0
	for name, target := range map[string]**float64{
		"original_estimate":  &input.OriginalEstimate,
		"remaining_estimate": &input.RemainingEstimate,
		"story_points":       &input.StoryPoints,
	} {
		value, ok := raw[name]
		if !ok {
			continue
		}
		parsed, err := optionalFloat(value, &zero)
		if err != nil {
			return err
		}
		*target = parsed
	}
	if value, ok := raw["completion_percentage"]; ok && !isNull(value) {
		parsed, err := optionalFloat(value, nil)
		if err != nil {
			return err
		}
		if parsed != nil {
			input.CompletionPercentage = *parsed
		}
	}
	if value, ok := raw["resolution"]; ok && !isNull(value) {
		enum, err := enumValue(value, workItemResolutions)
		if err != nil {
			return err
		}
		input.Resolution = &enum
	}
	return nil
}

// workItemUpdateDetails decodes optional references, scheduling fields, lists, and revision constraints while preserving null update semantics.
func workItemUpdateDetails(input *store.WorkItemUpdate, name string, value json.RawMessage) error {
	switch name {
	case "owner_id", "milestone_id", "parent_id", "portfolio_id", "team_id", "target_repository_id", "project_id":
		parsed, err := optionalUUID(value)
		if err != nil {
			return err
		}
		if parsed == nil {
			input.Fields[name] = nil
		} else {
			input.Fields[name] = *parsed
		}
	case "due_date", "start_date":
		parsed, err := optionalDate(value)
		if err != nil {
			return err
		}
		if parsed == nil {
			input.Fields[name] = nil
		} else {
			input.Fields[name] = *parsed
		}
	case "original_estimate", "remaining_estimate", "story_points":
		zero := 0.0
		parsed, err := optionalFloat(value, &zero)
		if err != nil {
			return err
		}
		if parsed == nil {
			input.Fields[name] = nil
		} else {
			input.Fields[name] = *parsed
		}
	case "completion_percentage":
		parsed, err := optionalFloat(value, nil)
		if err != nil {
			return err
		}
		if parsed != nil {
			input.Fields[name] = *parsed
		}
	case "clarification_questions", "acceptance_items":
		if isNull(value) {
			input.Fields[name] = nil
			return nil
		}
		input.Fields[name] = string(value)
	case "expected_revision":
		parsed, err := optionalInt(value, 1)
		if err != nil {
			return err
		}
		input.ExpectedRevision = parsed
	case "labels":
		if isNull(value) {
			return nil
		}
		parsed, err := stringList(value)
		if err != nil {
			return err
		}
		input.Labels = &parsed
	}
	return nil
}

func workItemCreateLists(raw map[string]json.RawMessage, input *store.WorkItemCreate) error {
	for name, target := range map[string]*json.RawMessage{
		"clarification_questions": &input.Clarifications,
		"acceptance_items":        &input.AcceptanceItems,
	} {
		value, ok := raw[name]
		if !ok || isNull(value) {
			continue
		}
		encoded, err := rawJSONValue(value)
		if err != nil {
			return err
		}
		if len(encoded) > 0 && !strings.HasPrefix(string(encoded), "[") {
			return validationError{detail: "expected a list"}
		}
		*target = encoded
	}
	if labels, ok := raw["labels"]; ok && !isNull(labels) {
		parsed, err := stringList(labels)
		if err != nil {
			return err
		}
		input.Labels = parsed
	}
	return nil
}
