package api

import (
	"context"
	"encoding/json"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/rql"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

type rqlSearchRequest struct {
	RQL      string `json:"rql"`
	Page     int    `json:"page"`
	PageSize int    `json:"page_size"`
}

type rqlSearchResponse struct {
	RQL      string             `json:"rql"`
	Total    int                `json:"total"`
	Page     int                `json:"page"`
	PageSize int                `json:"page_size"`
	Items    []workItemResponse `json:"items"`
}

type searchResultItem struct {
	EntityType    string  `json:"entity_type"`
	EntityID      string  `json:"entity_id"`
	Title         string  `json:"title"`
	SourceVersion *string `json:"source_version"`
	Snippet       *string `json:"snippet"`
	ProjectID     *string `json:"project_id"`
	Status        *string `json:"status"`
	UpdatedAt     *string `json:"updated_at"`
	Score         float64 `json:"score"`
}

type searchResponse struct {
	Query         string             `json:"query"`
	Total         int                `json:"total"`
	Results       []searchResultItem `json:"results"`
	RetrievalMode string             `json:"retrieval_mode"`
}

func toSearchResultItem(hit store.SearchHit) searchResultItem {
	item := searchResultItem{
		EntityType:    hit.EntityType,
		EntityID:      hit.EntityID,
		Title:         hit.Title,
		SourceVersion: hit.SourceVersion,
		Snippet:       hit.Snippet,
		ProjectID:     hit.ProjectID,
		Status:        hit.Status,
		Score:         hit.Score,
	}
	if hit.UpdatedAt != nil {
		formatted := pythonDateTime(*hit.UpdatedAt)
		item.UpdatedAt = &formatted
	}
	return item
}

func writeRqlError(w http.ResponseWriter, err *rql.Error) {
	writeJSON(w, http.StatusBadRequest, map[string]any{
		"detail": map[string]any{"message": err.Message, "position": err.Position},
	})
}

func (s *Server) rqlSearchWorkItems(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body rqlSearchRequest
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	if body.Page == 0 {
		body.Page = 1
	}
	if body.PageSize == 0 {
		body.PageSize = 25
	}
	query, err := rql.Parse(body.RQL)
	if err != nil {
		s.writeRQLFailure(w, err)
		return
	}
	compiled, err := rql.Compile(query, rql.Scope{UserID: user.ID, IsAdmin: user.Role == "admin"})
	if err != nil {
		s.writeRQLFailure(w, err)
		return
	}
	if err := s.scopeRQLToOrganization(r.Context(), user, compiled); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	offset := (body.Page - 1) * body.PageSize
	total, items, err := s.store.SearchWorkItemsRQL(r.Context(), compiled.Where, compiled.Args, compiled.Order, body.PageSize, offset)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response := rqlSearchResponse{
		RQL: body.RQL, Total: total, Page: body.Page, PageSize: body.PageSize,
		Items: make([]workItemResponse, 0, len(items)),
	}
	for _, item := range items {
		response.Items = append(response.Items, toWorkItemResponse(item))
	}
	if err := s.attachSprints(r.Context(), response.Items); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, response)
}

func (s *Server) writeRQLFailure(w http.ResponseWriter, err error) {
	var rqlErr *rql.Error
	if ok := asRqlError(err, &rqlErr); ok {
		writeRqlError(w, rqlErr)
		return
	}
	s.writeWorkItemError(w, err)
}

// scopeRQLToOrganization appends the strict-organization row filter to a
// cross-project RQL query. RQL search and export take no project_id, so the
// visibility clause alone would let a member of two organizations read the
// other tenant's work items (and unattributed items) under strict isolation.
// An empty organization (administrator or non-strict deployment) leaves the
// compiled query untouched.
func (s *Server) scopeRQLToOrganization(ctx context.Context, user store.User, compiled *rql.Compiled) error {
	org, err := s.store.OrgScope(ctx, principal(user))
	if err != nil {
		return err
	}
	if org == "" {
		return nil
	}
	compiled.Args = append(compiled.Args, org)
	compiled.Where = "(" + compiled.Where + ") AND w.project_id IN (SELECT pr.id FROM projects pr WHERE pr.organization_id=$" + strconv.Itoa(len(compiled.Args)) + "::uuid)"
	return nil
}

func asRqlError(err error, target **rql.Error) bool {
	converted, ok := err.(*rql.Error)
	if ok {
		*target = converted
	}
	return ok
}

func (s *Server) rqlSearchExport(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	var body struct {
		RQL string `json:"rql"`
	}
	if err := json.Unmarshal(readBody(r), &body); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return
	}
	query, err := rql.Parse(body.RQL)
	if err != nil {
		s.writeRQLFailure(w, err)
		return
	}
	compiled, err := rql.Compile(query, rql.Scope{UserID: user.ID, IsAdmin: user.Role == "admin"})
	if err != nil {
		s.writeRQLFailure(w, err)
		return
	}
	if err := s.scopeRQLToOrganization(r.Context(), user, compiled); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	content, err := s.store.SearchRQLCSV(r.Context(), compiled.Where, compiled.Args, compiled.Order, 10000)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	filename := "work_items_search_" + time.Now().Format("20060102") + ".csv"
	w.Header().Set("Content-Type", "text/csv; charset=utf-8")
	w.Header().Set("Content-Disposition", `attachment; filename="`+filename+`"`)
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write([]byte(content))
}

func (s *Server) rqlSuggest(w http.ResponseWriter, r *http.Request) {
	if _, failure := s.currentUser(r); failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	query := r.URL.Query()
	rawPrefix := query.Get("q")
	prefix := strings.ToLower(strings.TrimSpace(rawPrefix))
	fieldParam, hasField := query["field"]
	field := ""
	if hasField && len(fieldParam) > 0 {
		field = fieldParam[0]
	}
	if field != "" {
		values := append([]string{}, rql.SuggestValues[field]...)
		switch field {
		case "assignee", "reporter", "sprint", "created", "updated", "due", "text":
			values = append(values, rql.Functions...)
		}
		matched := []string{}
		for _, value := range values {
			if prefix == "" || strings.Contains(strings.ToLower(value), prefix) {
				matched = append(matched, value)
			}
		}
		writeJSON(w, http.StatusOK, map[string]any{"field": field, "suggestions": matched})
		return
	}
	matched := []string{}
	for _, candidate := range rql.Fields {
		if prefix == "" || strings.HasPrefix(strings.ToLower(candidate), prefix) {
			matched = append(matched, candidate)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"field": nil, "suggestions": matched})
}

// globalSearch validates search filters, checks project view access, and queries using the authenticated caller's scope.
func (s *Server) globalSearch(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	params := r.URL.Query()
	query := params.Get("q")
	projectID := params.Get("project_id")
	if len([]rune(query)) < 1 {
		writeFieldErrors(w, missingField("query", "q"))
		return
	}
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), projectID))
		return
	}
	limit := 50
	if raw := params.Get("limit"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("limit"), raw))
			return
		}
		if parsed < 1 {
			writeFieldErrors(w, greaterEqual(queryLoc("limit"), parsed, 1))
			return
		}
		if parsed > 200 {
			writeFieldErrors(w, lessEqual(queryLoc("limit"), parsed, 200))
			return
		}
		limit = parsed
	}
	offset := 0
	if raw := params.Get("offset"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("offset"), raw))
			return
		}
		if parsed < 0 {
			writeFieldErrors(w, greaterEqual(queryLoc("offset"), parsed, 0))
			return
		}
		offset = parsed
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
		&projectID, authz.ResourceAnalytics, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	entityTypes := []string{}
	if raw := params.Get("entity_types"); raw != "" {
		for _, candidate := range strings.Split(raw, ",") {
			if candidate != "" {
				entityTypes = append(entityTypes, candidate)
			}
		}
	} else {
		entityTypes = []string{"work_item", "requirement", "wiki_page", "issue", "comment"}
	}
	hits, total, err := s.store.GlobalSearch(r.Context(), query, entityTypes, projectID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if offset > len(hits) {
		offset = len(hits)
	}
	page := hits[offset:]
	if len(page) > limit {
		page = page[:limit]
	}
	results := make([]searchResultItem, 0, len(page))
	for _, hit := range page {
		results = append(results, toSearchResultItem(hit))
	}
	writeJSON(w, http.StatusOK, searchResponse{
		Query: query, Total: total, Results: results, RetrievalMode: "keyword",
	})
}

func (s *Server) quickSearch(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	params := r.URL.Query()
	query := params.Get("q")
	projectID := params.Get("project_id")
	if len([]rune(query)) < 1 {
		writeFieldErrors(w, missingField("query", "q"))
		return
	}
	if !uuidPattern.MatchString(projectID) {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), projectID))
		return
	}
	limit := 10
	if raw := params.Get("limit"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil {
			writeFieldErrors(w, intField(queryLoc("limit"), raw))
			return
		}
		if parsed < 1 {
			writeFieldErrors(w, greaterEqual(queryLoc("limit"), parsed, 1))
			return
		}
		if parsed > 50 {
			writeFieldErrors(w, lessEqual(queryLoc("limit"), parsed, 50))
			return
		}
		limit = parsed
	}
	if err := authz.EnsureProjectPermission(r.Context(), s.poolQuerier(), principal(user),
		&projectID, authz.ResourceAnalytics, authz.ActionView); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if err := s.store.EnsureProjectOrgAccess(r.Context(), principal(user), projectID); err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	hits, err := s.store.QuickSearch(r.Context(), query, projectID, limit)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	results := make([]searchResultItem, 0, len(hits))
	for _, hit := range hits {
		results = append(results, toSearchResultItem(hit))
	}
	writeJSON(w, http.StatusOK, results)
}
