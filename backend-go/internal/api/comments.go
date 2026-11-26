package api

import (
	"encoding/json"
	"net/http"
	"os"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterCommentRoutes registers /api/v1/comments collection endpoints and PATCH and DELETE for individual comments.
func (s *Server) RegisterCommentRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/comments/{$}", s.listComments)
	mux.HandleFunc("POST /api/v1/comments/{$}", s.createComment)
	mux.HandleFunc("PATCH /api/v1/comments/{comment_id}", s.updateComment)
	mux.HandleFunc("DELETE /api/v1/comments/{comment_id}", s.deleteComment)
}

type commentResponse struct {
	ID         string  `json:"id"`
	EntityType string  `json:"entity_type"`
	EntityID   string  `json:"entity_id"`
	AuthorID   string  `json:"author_id"`
	Content    string  `json:"content"`
	ParentID   *string `json:"parent_id"`
	CreatedAt  string  `json:"created_at"`
	AuthorName *string `json:"author_name"`
}

func commentJSON(c store.Comment) commentResponse {
	return commentResponse{c.ID, c.EntityType, c.EntityID, c.AuthorID, c.Content, c.ParentID, pythonDateTime(c.CreatedAt), c.AuthorName}
}
func commentEmailConfig() store.CommentEmailConfig {
	base, ok := os.LookupEnv("RDTOOLS_EMAIL__APP_BASE_URL")
	if !ok {
		base = "http://localhost:5173"
	}
	return store.CommentEmailConfig{Enabled: strings.TrimSpace(os.Getenv("RDTOOLS_EMAIL__SMTP_HOST")) != "" && strings.TrimSpace(os.Getenv("RDTOOLS_EMAIL__SMTP_FROM")) != "", AppBaseURL: base}
}
func commentEntity(w http.ResponseWriter, r *http.Request) (string, string, bool) {
	q := r.URL.Query()
	for _, name := range []string{"entity_type", "entity_id"} {
		if !q.Has(name) {
			writeFieldErrors(w, missingField("query", name))
			return "", "", false
		}
	}
	id := q.Get("entity_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(queryLoc("entity_id"), id))
		return "", "", false
	}
	return q.Get("entity_type"), id, true
}
func decodeCommentBody(w http.ResponseWriter, r *http.Request, create bool) (string, *string, bool) {
	body := readBody(r)
	if len(body) == 0 {
		writeFieldErrors(w, missingField("body"))
		return "", nil, false
	}
	raw, err := decodeRawObject(body)
	if err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return "", nil, false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "model_attributes_type", Loc: []any{"body"}, Msg: "Input should be a valid dictionary or object to extract fields from"})
		return "", nil, false
	}
	value, ok := raw["content"]
	if !ok {
		writeFieldErrors(w, missingField("body", "content"))
		return "", nil, false
	}
	var content string
	if isNull(value) || json.Unmarshal(value, &content) != nil {
		writeFieldErrors(w, fieldError{Type: "string_type", Loc: bodyLoc("content"), Msg: "Input should be a valid string"})
		return "", nil, false
	}
	var parent *string
	if value, ok := raw["parent_id"]; create && ok && !isNull(value) {
		var id string
		if json.Unmarshal(value, &id) != nil || !uuidPattern.MatchString(id) {
			writeFieldErrors(w, uuidField(bodyLoc("parent_id"), id))
			return "", nil, false
		}
		parent = &id
	}
	return content, parent, true
}
func (s *Server) listComments(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	kind, id, ok := commentEntity(w, r)
	if !ok {
		return
	}
	comments, err := s.store.ListComments(r.Context(), user, kind, id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result := make([]commentResponse, 0, len(comments))
	for _, c := range comments {
		result = append(result, commentJSON(c))
	}
	writeJSON(w, 200, result)
}
func (s *Server) createComment(w http.ResponseWriter, r *http.Request) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	kind, id, ok := commentEntity(w, r)
	if !ok {
		return
	}
	content, parent, ok := decodeCommentBody(w, r, true)
	if !ok {
		return
	}
	c, err := s.store.CreateComment(r.Context(), user, kind, id, content, parent, commentEmailConfig())
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, commentJSON(c))
}
func (s *Server) updateComment(w http.ResponseWriter, r *http.Request) { s.mutateComment(w, r, false) }
func (s *Server) deleteComment(w http.ResponseWriter, r *http.Request) { s.mutateComment(w, r, true) }
func (s *Server) mutateComment(w http.ResponseWriter, r *http.Request, remove bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return
	}
	id := r.PathValue("comment_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("comment_id"), id))
		return
	}
	content := ""
	if !remove {
		var ok bool
		content, _, ok = decodeCommentBody(w, r, false)
		if !ok {
			return
		}
	}
	c, err := s.store.MutateComment(r.Context(), user, id, content, remove, commentEmailConfig())
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if remove {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(204)
		return
	}
	writeJSON(w, 200, commentJSON(c))
}
