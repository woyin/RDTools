package api

import (
	"encoding/json"
	"net/http"
)

// errorBody matches FastAPI's HTTPException envelope.
type errorBody struct {
	Detail any `json:"detail"`
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeDetail(w http.ResponseWriter, status int, detail string, headers map[string]string) {
	for name, value := range headers {
		w.Header().Set(name, value)
	}
	writeJSON(w, status, errorBody{Detail: detail})
}

func writeUnauthorized(w http.ResponseWriter, detail string) {
	writeDetail(w, http.StatusUnauthorized, detail, map[string]string{"WWW-Authenticate": "Bearer"})
}
