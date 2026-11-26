package api

import (
	"bytes"
	"encoding/json"
	"errors"
	"math"
	"net/http"

	"github.com/woyin/RDTools/backend-go/internal/store"
)

// RegisterCustomFieldRoutes registers /api/v1/custom-fields routes for definitions and work-item field values.
func (s *Server) RegisterCustomFieldRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/custom-fields/{$}", s.listCustomFields)
	mux.HandleFunc("POST /api/v1/custom-fields/{$}", s.createCustomField)
	mux.HandleFunc("PUT /api/v1/custom-fields/{field_id}", s.updateCustomField)
	mux.HandleFunc("DELETE /api/v1/custom-fields/{field_id}", s.deleteCustomField)
	mux.HandleFunc("GET /api/v1/custom-fields/work-items/{work_item_id}/values", s.getCustomFieldValues)
	mux.HandleFunc("POST /api/v1/custom-fields/work-items/{work_item_id}/values", s.setCustomFieldValues)
}

type customFieldResponse struct {
	ID           string         `json:"id"`
	ProjectID    string         `json:"project_id"`
	Name         string         `json:"name"`
	FieldKey     string         `json:"field_key"`
	FieldType    string         `json:"field_type"`
	Options      map[string]any `json:"options"`
	Required     bool           `json:"required"`
	DefaultValue *string        `json:"default_value"`
	Description  *string        `json:"description"`
	SortOrder    int            `json:"sort_order"`
	CreatedAt    string         `json:"created_at"`
	UpdatedAt    string         `json:"updated_at"`
}
type customFieldValueResponse struct {
	ID          string         `json:"id"`
	WorkItemID  string         `json:"work_item_id"`
	FieldID     string         `json:"field_id"`
	ValueText   *string        `json:"value_text"`
	ValueNumber *float64       `json:"value_number"`
	ValueDate   *string        `json:"value_date"`
	ValueJSON   map[string]any `json:"value_json"`
	CreatedAt   string         `json:"created_at"`
	UpdatedAt   string         `json:"updated_at"`
}

// Invalid persisted JSON becomes null, as the router does. Valid JSON of an
// incompatible type fails response validation instead of silently losing it.
func customFieldStoredDictionary(text *string, options bool) (map[string]any, error) {
	if text == nil {
		return nil, nil
	}
	raw := []byte(*text)
	if !json.Valid(raw) {
		return nil, nil
	}
	raw = bytes.TrimSpace(raw)
	if options && len(raw) > 0 && raw[0] == '"' {
		var nested string
		if json.Unmarshal(raw, &nested) == nil {
			raw = []byte(nested)
		}
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var result map[string]any
	if !json.Valid(raw) || decoder.Decode(&result) != nil {
		return nil, errors.New("stored custom field JSON is not a dictionary")
	}
	return result, nil
}
func customFieldJSON(f store.CustomField) (customFieldResponse, error) {
	options, err := customFieldStoredDictionary(f.Options, true)
	return customFieldResponse{f.ID, f.ProjectID, f.Name, f.FieldKey, f.FieldType, options, f.Required, f.DefaultValue, f.Description, f.SortOrder, pythonDateTime(f.CreatedAt), pythonDateTime(f.UpdatedAt)}, err
}
func customFieldValueJSON(v store.CustomFieldValue) (customFieldValueResponse, error) {
	object, err := customFieldStoredDictionary(v.ValueJSON, false)
	if v.ValueNumber != nil && (math.IsNaN(*v.ValueNumber) || math.IsInf(*v.ValueNumber, 0)) {
		return customFieldValueResponse{}, errors.New("stored custom field number is not JSON serializable")
	}
	var date *string
	if v.ValueDate != nil {
		text := v.ValueDate.Format("2006-01-02")
		date = &text
	}
	return customFieldValueResponse{v.ID, v.WorkItemID, v.FieldID, v.ValueText, v.ValueNumber, date, object, pythonDateTime(v.CreatedAt), pythonDateTime(v.UpdatedAt)}, err
}
func (s *Server) customFieldUser(w http.ResponseWriter, r *http.Request) (store.User, bool) {
	user, failure := s.currentUser(r)
	if failure != nil {
		writeDetail(w, failure.status, failure.detail, map[string]string{"WWW-Authenticate": "Bearer"})
		return user, false
	}
	return user, true
}
func customFieldPathID(w http.ResponseWriter, r *http.Request, name string) (string, bool) {
	text := r.PathValue(name)
	id, ok := customFieldUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(pathLoc(name), text))
	}
	return id, ok
}
func (s *Server) listCustomFields(w http.ResponseWriter, r *http.Request) {
	user, ok := s.customFieldUser(w, r)
	if !ok {
		return
	}
	if !r.URL.Query().Has("project_id") {
		writeFieldErrors(w, missingField("query", "project_id"))
		return
	}
	text := r.URL.Query().Get("project_id")
	project, ok := customFieldUUID(text)
	if !ok {
		writeFieldErrors(w, uuidField(queryLoc("project_id"), text))
		return
	}
	fields, err := s.store.ListCustomFields(r.Context(), principal(user), project)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	result := make([]customFieldResponse, 0, len(fields))
	for _, field := range fields {
		entry, err := customFieldJSON(field)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		result = append(result, entry)
	}
	writeJSON(w, 200, result)
}
func (s *Server) createCustomField(w http.ResponseWriter, r *http.Request) {
	user, ok := s.customFieldUser(w, r)
	if !ok {
		return
	}
	values, ok := decodeCustomFieldDefinition(w, r, true)
	if !ok {
		return
	}
	field := store.CustomField{ProjectID: values["project_id"].(string), Name: values["name"].(string), FieldKey: values["field_key"].(string), FieldType: values["field_type"].(string), Required: values["required"].(bool), SortOrder: values["sort_order"].(int)}
	if text, ok := values["options"].(string); ok {
		field.Options = &text
	}
	if text, ok := values["default_value"].(string); ok {
		field.DefaultValue = &text
	}
	if text, ok := values["description"].(string); ok {
		field.Description = &text
	}
	field, err := s.store.CreateCustomField(r.Context(), principal(user), field)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	response, err := customFieldJSON(field)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 201, response)
}
func (s *Server) updateCustomField(w http.ResponseWriter, r *http.Request) {
	s.mutateCustomField(w, r, false)
}
func (s *Server) deleteCustomField(w http.ResponseWriter, r *http.Request) {
	s.mutateCustomField(w, r, true)
}
func (s *Server) mutateCustomField(w http.ResponseWriter, r *http.Request, remove bool) {
	user, ok := s.customFieldUser(w, r)
	if !ok {
		return
	}
	id, ok := customFieldPathID(w, r, "field_id")
	if !ok {
		return
	}
	var changes map[string]any
	if !remove {
		changes, ok = decodeCustomFieldDefinition(w, r, false)
		if !ok {
			return
		}
	}
	field, err := s.store.MutateCustomField(r.Context(), principal(user), id, changes, remove)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	if remove {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(204)
		return
	}
	response, err := customFieldJSON(field)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	writeJSON(w, 200, response)
}
func (s *Server) getCustomFieldValues(w http.ResponseWriter, r *http.Request) {
	user, ok := s.customFieldUser(w, r)
	if !ok {
		return
	}
	id, ok := customFieldPathID(w, r, "work_item_id")
	if !ok {
		return
	}
	values, err := s.store.GetCustomFieldValues(r.Context(), principal(user), id)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeCustomFieldValues(w, 200, values)
}
func (s *Server) setCustomFieldValues(w http.ResponseWriter, r *http.Request) {
	user, ok := s.customFieldUser(w, r)
	if !ok {
		return
	}
	id, ok := customFieldPathID(w, r, "work_item_id")
	if !ok {
		return
	}
	input, ok := decodeCustomFieldValues(w, r)
	if !ok {
		return
	}
	values, err := s.store.SetCustomFieldValues(r.Context(), principal(user), id, input)
	if err != nil {
		s.writeWorkItemError(w, err)
		return
	}
	s.writeCustomFieldValues(w, 201, values)
}
func (s *Server) writeCustomFieldValues(w http.ResponseWriter, status int, values []store.CustomFieldValue) {
	result := make([]customFieldValueResponse, 0, len(values))
	for _, v := range values {
		entry, err := customFieldValueJSON(v)
		if err != nil {
			s.writeWorkItemError(w, err)
			return
		}
		result = append(result, entry)
	}
	writeJSON(w, status, result)
}
