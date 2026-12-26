package api

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// scimGroupError maps a store failure onto a SCIM Group error body.
func (s *Server) scimGroupError(w http.ResponseWriter, err error) {
	var rule store.RuleError
	switch {
	case errors.As(err, &rule):
		writeSCIMError(w, rule.Status, rule.Detail)
	case errors.Is(err, store.ErrNotFound):
		writeSCIMError(w, http.StatusNotFound, "SCIM 组不存在")
	default:
		writeSCIMError(w, http.StatusInternalServerError, "数据库错误")
	}
}

// parseSCIMGroupFilter accepts only the two equality filters for groups:
// displayName eq X (team name) and externalId eq X (team key).
func parseSCIMGroupFilter(raw string) (field, value string, err error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return "", "", nil
	}
	parts := strings.SplitN(trimmed, " ", 3)
	if len(parts) != 3 || !strings.EqualFold(parts[1], "eq") {
		return "", "", fmt.Errorf("仅支持 displayName eq X 或 externalId eq X 过滤")
	}
	field = strings.ToLower(parts[0])
	if field != "displayname" && field != "externalid" {
		return "", "", fmt.Errorf("仅支持 displayName eq X 或 externalId eq X 过滤")
	}
	return field, strings.Trim(strings.TrimSpace(parts[2]), "\""), nil
}

func scimGroupListResponse(resources []store.SCIMGroupResource, total, startIndex int) map[string]any {
	return map[string]any{
		"schemas":      []string{store.SCIMListSchema},
		"totalResults": total,
		"startIndex":   startIndex,
		"itemsPerPage": len(resources),
		"Resources":    resources,
	}
}

// scimListGroups lists the teams that provably belong to the token's
// organization, each as a SCIM Group. Unprovable or ambiguous ownership stays
// invisible rather than leaking cross-organization structure.
func (s *Server) scimListGroups(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	field, value, err := parseSCIMGroupFilter(r.URL.Query().Get("filter"))
	if err != nil {
		writeSCIMError(w, http.StatusBadRequest, err.Error())
		return
	}
	start, count, err := scimPaging(r)
	if err != nil {
		writeSCIMError(w, http.StatusBadRequest, err.Error())
		return
	}
	filter := store.SCIMGroupFilter{OrganizationID: s.cfg.SCIM.OrganizationID, StartIndex: start, Count: count}
	switch field {
	case "displayname":
		filter.DisplayName = value
	case "externalid":
		filter.ExternalID = value
	}
	groups, total, err := s.store.ListSCIMGroups(r.Context(), filter)
	if err != nil {
		s.scimGroupError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, scimGroupListResponse(groups, total, start))
}

func (s *Server) scimGetGroup(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	groupID := r.PathValue("group_id")
	if !uuidPattern.MatchString(groupID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 组不存在")
		return
	}
	resource, err := s.store.GetSCIMGroup(r.Context(), groupID, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimGroupError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, resource)
}

// scimCreateGroup creates a SCIM-provisioned team plus its explicit
// organization mapping. Duplicate delivery of the same externalId returns the
// existing group instead of creating a second team.
func (s *Server) scimCreateGroup(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	var body struct {
		ExternalID  string `json:"externalId"`
		DisplayName string `json:"displayName"`
		Members     any    `json:"members"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeSCIMError(w, http.StatusBadRequest, "请求体不是有效的 SCIM Group")
		return
	}
	input := store.SCIMGroupInput{ExternalID: body.ExternalID, DisplayName: body.DisplayName}
	if body.Members != nil {
		ids, err := scimMemberIDsFromValue(body.Members)
		if err != nil {
			writeSCIMError(w, http.StatusBadRequest, err.Error())
			return
		}
		if err := scimValidateMemberIDs(ids); err != nil {
			var patchErr scimPatchError
			if errors.As(err, &patchErr) {
				writeSCIMError(w, patchErr.status, patchErr.detail)
				return
			}
			writeSCIMError(w, http.StatusBadRequest, err.Error())
			return
		}
		input.Members = ids
	}
	resource, created, err := s.store.CreateSCIMGroup(r.Context(), input, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimGroupError(w, err)
		return
	}
	status := http.StatusOK
	if created {
		status = http.StatusCreated
	}
	writeJSON(w, status, resource)
}

// scimDeleteGroup removes a SCIM-provisioned group; manual teams and teams
// holding manual members are refused with 409.
func (s *Server) scimDeleteGroup(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	groupID := r.PathValue("group_id")
	if !uuidPattern.MatchString(groupID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 组不存在")
		return
	}
	if err := s.store.DeleteSCIMGroup(r.Context(), groupID, s.cfg.SCIM.OrganizationID); err != nil {
		s.scimGroupError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// scimMemberIDsFromValue accepts a SCIM members value as a single object, an
// array of objects, or a bare UUID string, and returns the user ids.
func scimMemberIDsFromValue(value any) ([]string, error) {
	switch typed := value.(type) {
	case []any:
		if len(typed) == 0 {
			return nil, fmt.Errorf("members 至少需要一个成员")
		}
		ids := make([]string, 0, len(typed))
		for _, item := range typed {
			id, err := scimMemberIDFromValue(item)
			if err != nil {
				return nil, err
			}
			ids = append(ids, id)
		}
		return ids, nil
	case map[string]any, string:
		id, err := scimMemberIDFromValue(typed)
		if err != nil {
			return nil, err
		}
		return []string{id}, nil
	default:
		return nil, fmt.Errorf("members 必须包含 value（用户 UUID）")
	}
}

func scimMemberIDFromValue(item any) (string, error) {
	switch typed := item.(type) {
	case map[string]any:
		raw, ok := typed["value"].(string)
		if !ok || strings.TrimSpace(raw) == "" {
			return "", fmt.Errorf("成员缺少 value（用户 UUID）")
		}
		return strings.TrimSpace(raw), nil
	case string:
		if strings.TrimSpace(typed) == "" {
			return "", fmt.Errorf("成员缺少 value（用户 UUID）")
		}
		return strings.TrimSpace(typed), nil
	default:
		return "", fmt.Errorf("成员必须是包含 value 的对象")
	}
}

// parseSCIMMemberPathID extracts the user id from a SCIM path such as
// members[value eq "uuid"].
func parseSCIMMemberPathID(path string) (string, error) {
	trimmed := strings.TrimSpace(path)
	if len(trimmed) <= len("members[") || !strings.EqualFold(trimmed[:len("members[")], "members[") || !strings.HasSuffix(trimmed, "]") {
		return "", fmt.Errorf("不支持的成员过滤路径")
	}
	inner := trimmed[len("members[") : len(trimmed)-1]
	parts := strings.SplitN(inner, " ", 3)
	if len(parts) != 3 || !strings.EqualFold(strings.TrimSpace(parts[0]), "value") || !strings.EqualFold(strings.TrimSpace(parts[1]), "eq") {
		return "", fmt.Errorf("仅支持 members[value eq \"uuid\"] 过滤")
	}
	return strings.Trim(strings.TrimSpace(parts[2]), "\""), nil
}

// scimPatchOperation is one SCIM PatchOp entry.
type scimPatchOperation struct {
	Op    string `json:"op"`
	Path  string `json:"path"`
	Value any    `json:"value"`
}

// scimPatchError carries a SCIM error status and detail out of a patch step.
type scimPatchError struct {
	status int
	detail string
}

// Error implements the error interface.
func (e scimPatchError) Error() string { return e.detail }

// scimValidateMemberIDs rejects any member id that is not a user UUID.
func scimValidateMemberIDs(ids []string) error {
	for _, id := range ids {
		if !uuidPattern.MatchString(id) {
			return scimPatchError{status: http.StatusBadRequest, detail: "成员 value 必须为用户 UUID"}
		}
	}
	return nil
}

// scimPatchMemberIDs resolves the target member ids for an add/remove op. A
// whole-list add or a bare remove path reads members from the value; a
// members[value eq "uuid"] remove path names one id.
func scimPatchMemberIDs(operation scimPatchOperation, lowerPath, path string, adding bool) ([]string, error) {
	if adding || lowerPath == "members" {
		ids, err := scimMemberIDsFromValue(operation.Value)
		if err != nil {
			return nil, scimPatchError{status: http.StatusBadRequest, detail: err.Error()}
		}
		return ids, nil
	}
	id, err := parseSCIMMemberPathID(path)
	if err != nil {
		return nil, scimPatchError{status: http.StatusBadRequest, detail: err.Error()}
	}
	return []string{id}, nil
}

// applySCIMGroupOperation applies one PatchOp entry (rename, add members or
// remove members) and returns the updated group resource.
func (s *Server) applySCIMGroupOperation(ctx context.Context, groupID, org string, operation scimPatchOperation) (store.SCIMGroupResource, error) {
	op := strings.ToLower(strings.TrimSpace(operation.Op))
	path := strings.TrimSpace(operation.Path)
	lowerPath := strings.ToLower(path)
	switch {
	case (op == "replace" || op == "add") && lowerPath == "displayname":
		name, ok := operation.Value.(string)
		if !ok || strings.TrimSpace(name) == "" {
			return store.SCIMGroupResource{}, scimPatchError{status: http.StatusBadRequest, detail: "displayName 必须为非空字符串"}
		}
		return s.store.RenameSCIMGroup(ctx, groupID, name, org)
	case op == "add" && lowerPath == "members":
		ids, err := scimPatchMemberIDs(operation, lowerPath, path, true)
		if err != nil {
			return store.SCIMGroupResource{}, err
		}
		if err := scimValidateMemberIDs(ids); err != nil {
			return store.SCIMGroupResource{}, err
		}
		var current store.SCIMGroupResource
		for _, id := range ids {
			resource, _, err := s.store.AddSCIMGroupMember(ctx, groupID, id, org)
			if err != nil {
				return store.SCIMGroupResource{}, err
			}
			current = resource
		}
		return current, nil
	case op == "remove" && (lowerPath == "members" || strings.HasPrefix(lowerPath, "members[")):
		ids, err := scimPatchMemberIDs(operation, lowerPath, path, false)
		if err != nil {
			return store.SCIMGroupResource{}, err
		}
		if err := scimValidateMemberIDs(ids); err != nil {
			return store.SCIMGroupResource{}, err
		}
		var current store.SCIMGroupResource
		for _, id := range ids {
			resource, err := s.store.RemoveSCIMGroupMember(ctx, groupID, id, org)
			if err != nil {
				return store.SCIMGroupResource{}, err
			}
			current = resource
		}
		return current, nil
	default:
		return store.SCIMGroupResource{}, scimPatchError{status: http.StatusBadRequest, detail: "仅支持 replace displayName 与 add/remove members 操作"}
	}
}

// scimPatchGroup applies a SCIM PatchOp limited to displayName and members.
// Member changes are additive/removal only; a replace of the whole member list
// is refused so SCIM cannot silently drop manual grants.
func (s *Server) scimPatchGroup(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	groupID := r.PathValue("group_id")
	if !uuidPattern.MatchString(groupID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 组不存在")
		return
	}
	var body struct {
		Schemas    []string             `json:"schemas"`
		Operations []scimPatchOperation `json:"Operations"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeSCIMError(w, http.StatusBadRequest, "请求体不是有效的 SCIM PatchOp")
		return
	}
	if len(body.Operations) == 0 {
		writeSCIMError(w, http.StatusBadRequest, "PatchOp 至少需要一个 operation")
		return
	}
	org := s.cfg.SCIM.OrganizationID
	var current store.SCIMGroupResource
	for _, operation := range body.Operations {
		resource, err := s.applySCIMGroupOperation(r.Context(), groupID, org, operation)
		if err != nil {
			var patchErr scimPatchError
			if errors.As(err, &patchErr) {
				writeSCIMError(w, patchErr.status, patchErr.detail)
				return
			}
			s.scimGroupError(w, err)
			return
		}
		current = resource
	}
	writeJSON(w, http.StatusOK, current)
}
