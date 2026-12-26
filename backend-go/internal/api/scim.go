package api

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strconv"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterSCIMRoutes registers the SCIM 2.0 provisioning surface. Every route
// is guarded by the dedicated SCIM service token (RDTOOLS_SCIM__TOKEN), never by
// an administrator JWT: when SCIM is disabled the whole surface answers 404 and
// a missing or wrong bearer token answers 401 with WWW-Authenticate: Bearer.
func (s *Server) RegisterSCIMRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/scim/v2/ServiceProviderConfig", s.scimServiceProviderConfig)
	mux.HandleFunc("GET /api/v1/scim/v2/Users", s.scimListUsers)
	mux.HandleFunc("POST /api/v1/scim/v2/Users", s.scimCreateUser)
	mux.HandleFunc("GET /api/v1/scim/v2/Users/{user_id}", s.scimGetUser)
	mux.HandleFunc("PATCH /api/v1/scim/v2/Users/{user_id}", s.scimPatchUser)
	mux.HandleFunc("DELETE /api/v1/scim/v2/Users/{user_id}", s.scimDeleteUser)
	mux.HandleFunc("GET /api/v1/scim/v2/Groups", s.scimListGroups)
	mux.HandleFunc("POST /api/v1/scim/v2/Groups", s.scimCreateGroup)
	mux.HandleFunc("GET /api/v1/scim/v2/Groups/{group_id}", s.scimGetGroup)
	mux.HandleFunc("PATCH /api/v1/scim/v2/Groups/{group_id}", s.scimPatchGroup)
	mux.HandleFunc("DELETE /api/v1/scim/v2/Groups/{group_id}", s.scimDeleteGroup)
}

// writeSCIMError renders a SCIM 2.0 Error body. The detail key keeps the
// repository's {"detail": ...} convention while status is the SCIM string form.
func writeSCIMError(w http.ResponseWriter, status int, detail string) {
	if status == http.StatusUnauthorized {
		w.Header().Set("WWW-Authenticate", "Bearer")
	}
	writeJSON(w, status, map[string]any{
		"schemas": []string{"urn:ietf:params:scim:api:messages:2.0:Error"},
		"detail":  detail,
		"status":  strconv.Itoa(status),
	})
}

// requireSCIM enforces the SCIM service-token guard: disabled → 404, missing or
// wrong bearer token → 401. An administrator JWT is not a SCIM credential and
// therefore also lands on 401.
func (s *Server) requireSCIM(w http.ResponseWriter, r *http.Request) bool {
	if !s.cfg.SCIM.Enabled {
		writeDetail(w, http.StatusNotFound, "SCIM 未启用", nil)
		return false
	}
	token := ""
	if scheme, value, present := strings.Cut(r.Header.Get("Authorization"), " "); present && strings.EqualFold(scheme, "bearer") {
		token = strings.TrimSpace(value)
	}
	if !s.cfg.SCIM.Authorize(token) {
		writeSCIMError(w, http.StatusUnauthorized, "SCIM 服务令牌无效")
		return false
	}
	return true
}

// scimStoreError maps a store failure onto a SCIM error body.
func (s *Server) scimStoreError(w http.ResponseWriter, err error) {
	var rule store.RuleError
	switch {
	case errors.As(err, &rule):
		writeSCIMError(w, rule.Status, rule.Detail)
	case errors.Is(err, store.ErrNotFound):
		writeSCIMError(w, http.StatusNotFound, "SCIM 用户不存在")
	default:
		writeSCIMError(w, http.StatusInternalServerError, "数据库错误")
	}
}

func (s *Server) scimServiceProviderConfig(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"schemas":          []string{"urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"},
		"documentationUri": "https://tools.ietf.org/specs/rfc7643.html",
		"patch":            map[string]any{"supported": true},
		"bulk":             map[string]any{"supported": false, "maxOperations": 0, "maxPayloadSize": 0},
		"filter":           map[string]any{"supported": true, "maxResults": 200},
		"changePassword":   map[string]any{"supported": false},
		"sort":             map[string]any{"supported": false},
		"etag":             map[string]any{"supported": false},
		"authenticationSchemes": []map[string]any{{
			"type": "oauthbearertoken", "name": "OAuth Bearer Token",
			"description": "SCIM 服务令牌", "primary": true,
		}},
		"meta": map[string]any{"resourceType": "ServiceProviderConfig", "location": "/api/v1/scim/v2/ServiceProviderConfig"},
	})
}

// parseSCIMFilter accepts only the two equality filters the contract lists:
// userName eq X and externalId eq X. Anything else is a 400.
func parseSCIMFilter(raw string) (field, value string, err error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" {
		return "", "", nil
	}
	parts := strings.SplitN(trimmed, " ", 3)
	if len(parts) != 3 || !strings.EqualFold(parts[1], "eq") {
		return "", "", fmt.Errorf("仅支持 userName eq X 或 externalId eq X 过滤")
	}
	field = strings.ToLower(parts[0])
	if field != "username" && field != "externalid" {
		return "", "", fmt.Errorf("仅支持 userName eq X 或 externalId eq X 过滤")
	}
	return field, strings.Trim(strings.TrimSpace(parts[2]), "\""), nil
}

// scimPaging reads startIndex (>=1, default 1) and count (1..200, default 100).
func scimPaging(r *http.Request) (int, int, error) {
	start := 1
	count := 100
	if raw := r.URL.Query().Get("startIndex"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed < 1 {
			return 0, 0, fmt.Errorf("startIndex 必须为不小于 1 的整数")
		}
		start = parsed
	}
	if raw := r.URL.Query().Get("count"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed < 1 || parsed > 200 {
			return 0, 0, fmt.Errorf("count 必须为 1 到 200 之间的整数")
		}
		count = parsed
	}
	return start, count, nil
}

func scimListResponse(resources []store.SCIMUserResource, total, startIndex int) map[string]any {
	return map[string]any{
		"schemas":      []string{store.SCIMListSchema},
		"totalResults": total,
		"startIndex":   startIndex,
		"itemsPerPage": len(resources),
		"Resources":    resources,
	}
}

func (s *Server) scimListUsers(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	field, value, err := parseSCIMFilter(r.URL.Query().Get("filter"))
	if err != nil {
		writeSCIMError(w, http.StatusBadRequest, err.Error())
		return
	}
	start, count, err := scimPaging(r)
	if err != nil {
		writeSCIMError(w, http.StatusBadRequest, err.Error())
		return
	}
	filter := store.SCIMUserFilter{OrganizationID: s.cfg.SCIM.OrganizationID, StartIndex: start, Count: count}
	switch field {
	case "username":
		filter.UserName = value
	case "externalid":
		filter.ExternalID = value
	}
	users, total, err := s.store.ListSCIMUsers(r.Context(), filter)
	if err != nil {
		s.scimStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, scimListResponse(users, total, start))
}

func (s *Server) scimCreateUser(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	var input store.SCIMUserInput
	if err := json.Unmarshal(readBody(r), &input); err != nil {
		writeSCIMError(w, http.StatusBadRequest, "请求体不是有效的 SCIM User")
		return
	}
	resource, err := s.store.UpsertSCIMUser(r.Context(), input, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, resource)
}

func (s *Server) scimGetUser(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	userID := r.PathValue("user_id")
	if !uuidPattern.MatchString(userID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 用户不存在")
		return
	}
	resource, err := s.store.GetSCIMUser(r.Context(), userID, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, resource)
}

// scimPatchUser applies a SCIM PatchOp limited to the active attribute. Only
// "replace"/"add" on path "active" (or a path-less replace carrying an active
// member) is accepted; every other operation is refused with 400 so an IdP
// cannot silently assume a change took effect.
func (s *Server) scimPatchUser(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	userID := r.PathValue("user_id")
	if !uuidPattern.MatchString(userID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 用户不存在")
		return
	}
	var body struct {
		Schemas    []string `json:"schemas"`
		Operations []struct {
			Op    string `json:"op"`
			Path  string `json:"path"`
			Value any    `json:"value"`
		} `json:"Operations"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeSCIMError(w, http.StatusBadRequest, "请求体不是有效的 SCIM PatchOp")
		return
	}
	if len(body.Operations) == 0 {
		writeSCIMError(w, http.StatusBadRequest, "PatchOp 至少需要一个 operation")
		return
	}
	var active *bool
	for _, operation := range body.Operations {
		op := strings.ToLower(strings.TrimSpace(operation.Op))
		if op != "replace" && op != "add" {
			writeSCIMError(w, http.StatusBadRequest, "仅支持 replace 或 add 操作")
			return
		}
		path := strings.ToLower(strings.TrimSpace(operation.Path))
		switch path {
		case "", "active":
			switch value := operation.Value.(type) {
			case bool:
				active = &value
			case map[string]any:
				raw, present := value["active"]
				flag, ok := raw.(bool)
				if !present || !ok {
					writeSCIMError(w, http.StatusBadRequest, "仅支持 active 属性")
					return
				}
				active = &flag
			default:
				writeSCIMError(w, http.StatusBadRequest, "仅支持 active 属性")
				return
			}
		default:
			writeSCIMError(w, http.StatusBadRequest, "仅支持 active 属性")
			return
		}
	}
	if active == nil {
		writeSCIMError(w, http.StatusBadRequest, "PatchOp 未包含 active 属性")
		return
	}
	resource, err := s.store.SetSCIMUserActive(r.Context(), userID, *active, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, resource)
}

func (s *Server) scimDeleteUser(w http.ResponseWriter, r *http.Request) {
	if !s.requireSCIM(w, r) {
		return
	}
	userID := r.PathValue("user_id")
	if !uuidPattern.MatchString(userID) {
		writeSCIMError(w, http.StatusNotFound, "SCIM 用户不存在")
		return
	}
	// DELETE deprovisions: a user that is already inactive is treated as gone so
	// a repeated DELETE answers 404 like a deleted resource.
	existing, err := s.store.GetSCIMUser(r.Context(), userID, s.cfg.SCIM.OrganizationID)
	if err != nil {
		s.scimStoreError(w, err)
		return
	}
	if !existing.Active {
		writeSCIMError(w, http.StatusNotFound, "SCIM 用户不存在")
		return
	}
	if _, err := s.store.DisableSCIMUser(r.Context(), userID, s.cfg.SCIM.OrganizationID); err != nil {
		s.scimStoreError(w, err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}
