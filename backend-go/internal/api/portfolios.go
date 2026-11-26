package api

import (
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/http"
)

type portfolioResponse struct {
	ID          string  `json:"id"`
	Name        string  `json:"name"`
	Key         string  `json:"key"`
	Description *string `json:"description"`
	Status      string  `json:"status"`
	CreatedAt   string  `json:"created_at"`
	UpdatedAt   string  `json:"updated_at"`
}

func portfolioJSON(p store.Portfolio) portfolioResponse {
	return portfolioResponse{p.ID, p.Name, p.Key, p.Description, p.Status, pythonDateTime(p.CreatedAt), pythonDateTime(p.UpdatedAt)}
}

// RegisterPortfolioRoutes registers portfolio collection and detail endpoints.
func (s *Server) RegisterPortfolioRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/portfolios/", s.listPortfolios)
	mux.HandleFunc("POST /api/v1/portfolios/", s.createPortfolio)
	mux.HandleFunc("GET /api/v1/portfolios/{portfolio_id}", s.getPortfolio)
	mux.HandleFunc("PUT /api/v1/portfolios/{portfolio_id}", s.updatePortfolio)
}
func (s *Server) portfolioUser(w http.ResponseWriter, r *http.Request, write bool) bool {
	user, ok := s.requireUser(w, r)
	if !ok {
		return false
	}
	if write && user.Role != "admin" && user.Role != "manager" {
		writeDetail(w, 403, "仅管理员或经理可执行此操作", nil)
		return false
	}
	return true
}
func (s *Server) listPortfolios(w http.ResponseWriter, r *http.Request) {
	if !s.portfolioUser(w, r, false) {
		return
	}
	rows, err := s.store.Portfolios(r.Context())
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	out := make([]portfolioResponse, 0, len(rows))
	for _, p := range rows {
		out = append(out, portfolioJSON(p))
	}
	writeJSON(w, 200, out)
}
func portfolioID(w http.ResponseWriter, r *http.Request) (string, bool) {
	id := r.PathValue("portfolio_id")
	if !uuidPattern.MatchString(id) {
		writeFieldErrors(w, uuidField(pathLoc("portfolio_id"), id))
		return "", false
	}
	return id, true
}
func (s *Server) writePortfolioError(w http.ResponseWriter, err error) {
	if errors.Is(err, pgx.ErrNoRows) {
		writeDetail(w, 404, "产品线/客户不存在", nil)
		return
	}
	s.writeWorkItemError(w, err)
}
func (s *Server) getPortfolio(w http.ResponseWriter, r *http.Request) {
	if !s.portfolioUser(w, r, false) {
		return
	}
	id, ok := portfolioID(w, r)
	if !ok {
		return
	}
	p, err := s.store.Portfolio(r.Context(), id)
	if err != nil {
		s.writePortfolioError(w, err)
		return
	}
	writeJSON(w, 200, portfolioJSON(p))
}

// decodePortfolio validates the portfolio request and applies creation defaults while preserving omitted update fields.
func decodePortfolio(w http.ResponseWriter, r *http.Request, create bool) (map[string]any, bool) {
	body := readBody(r)
	var raw map[string]json.RawMessage
	if err := json.Unmarshal(body, &raw); err != nil {
		writeFieldErrors(w, malformedJSON(err))
		return nil, false
	}
	if raw == nil {
		writeFieldErrors(w, fieldError{Type: "missing", Loc: []any{"body"}, Msg: "Field required"})
		return nil, false
	}
	problems := []fieldError{}
	values := map[string]any{}
	for _, name := range []string{"name", "key", "description", "status"} {
		value, present := raw[name]
		if !present {
			if create && (name == "name" || name == "key") {
				problems = append(problems, missingField("body", name))
			}
			continue
		}
		if isNull(value) {
			if !create || name == "description" {
				values[name] = nil
				continue
			}
		}
		var text string
		if isNull(value) || json.Unmarshal(value, &text) != nil {
			problem := fieldError{Type: "string_type", Loc: bodyLoc(name), Msg: "Input should be a valid string"}
			if name == "status" {
				problem = enumField(bodyLoc(name), string(value), []string{"active", "archived"})
			}
			problems = append(problems, problem)
			continue
		}
		if name == "status" && text != "active" && text != "archived" {
			problems = append(problems, enumField(bodyLoc(name), text, []string{"active", "archived"}))
			continue
		}
		values[name] = text
	}
	if len(problems) > 0 {
		writeFieldErrors(w, problems...)
		return nil, false
	}
	return values, true
}
func (s *Server) createPortfolio(w http.ResponseWriter, r *http.Request) {
	if !s.portfolioUser(w, r, true) {
		return
	}
	values, ok := decodePortfolio(w, r, true)
	if !ok {
		return
	}
	p := store.Portfolio{Name: values["name"].(string), Key: values["key"].(string), Status: "active"}
	if value, ok := values["description"].(string); ok {
		p.Description = &value
	}
	if value, ok := values["status"].(string); ok {
		p.Status = value
	}
	row, err := s.store.CreatePortfolio(r.Context(), p)
	if err != nil {
		s.writePortfolioError(w, err)
		return
	}
	writeJSON(w, 201, portfolioJSON(row))
}
func (s *Server) updatePortfolio(w http.ResponseWriter, r *http.Request) {
	if !s.portfolioUser(w, r, true) {
		return
	}
	id, ok := portfolioID(w, r)
	if !ok {
		return
	}
	values, ok := decodePortfolio(w, r, false)
	if !ok {
		return
	}
	row, err := s.store.UpdatePortfolio(r.Context(), id, values)
	if err != nil {
		s.writePortfolioError(w, err)
		return
	}
	writeJSON(w, 200, portfolioJSON(row))
}
