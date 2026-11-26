package mcp

import (
	"bufio"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"mime"
	"net/http"
	"strings"
	"sync"
	"time"
)

const maxMessageSize = 16 << 20

type session struct {
	userID   string
	apiKeyID string
	legacy   bool
	events   chan []byte
	done     chan struct{}
}

type sessionRegistry struct {
	sync.Mutex
	sessions map[string]*session
}

func (r *sessionRegistry) create(identity Identity, legacy bool) (string, *session) {
	id := randomID()
	entry := &session{userID: identity.Principal.UserID, apiKeyID: identity.APIKeyID, legacy: legacy, events: make(chan []byte, 16), done: make(chan struct{})}
	r.Lock()
	defer r.Unlock()
	if r.sessions == nil {
		r.sessions = make(map[string]*session)
	}
	r.sessions[id] = entry
	return id, entry
}

func (r *sessionRegistry) get(id string, identity Identity, legacy bool) *session {
	r.Lock()
	defer r.Unlock()
	entry := r.sessions[id]
	if entry == nil || entry.legacy != legacy || entry.userID != identity.Principal.UserID || entry.apiKeyID != identity.APIKeyID {
		return nil
	}
	return entry
}

func (r *sessionRegistry) remove(id string) {
	r.Lock()
	defer r.Unlock()
	if entry := r.sessions[id]; entry != nil {
		close(entry.done)
		delete(r.sessions, id)
	}
}

func randomID() string {
	var id [16]byte
	_, _ = rand.Read(id[:])
	return hex.EncodeToString(id[:])
}

// ServeStdio reads newline-delimited MCP requests and writes replies using the supplied identity.
func (s *Server) ServeStdio(ctx context.Context, in io.Reader, out io.Writer, identity Identity) error {
	scanner := bufio.NewScanner(in)
	scanner.Buffer(make([]byte, 64<<10), maxMessageSize)
	encoder := json.NewEncoder(out)
	for scanner.Scan() {
		if err := ctx.Err(); err != nil {
			return err
		}
		if reply := s.dispatch(ctx, identity, scanner.Bytes()); reply != nil {
			if err := encoder.Encode(reply); err != nil {
				return err
			}
		}
	}
	return scanner.Err()
}

// RegisterMCPRoutes mounts the authenticated MCP HTTP and SSE endpoints.
func (s *Server) RegisterMCPRoutes(mux *http.ServeMux) {
	for _, path := range []string{"/mcp", "/mcp/{$}", "/mcp/mcp"} {
		mux.HandleFunc(path, s.authHTTP(s.streamable))
	}
	for _, path := range []string{"/sse", "/sse/{$}", "/sse/sse"} {
		mux.HandleFunc(path, s.authHTTP(s.openSSE))
	}
	for _, path := range []string{"/sse/messages", "/sse/messages/{$}"} {
		mux.HandleFunc(path, s.authHTTP(s.postSSE))
	}
}

func (s *Server) authHTTP(next func(http.ResponseWriter, *http.Request, Identity)) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var identity Identity
		if header := r.Header.Get("Authorization"); s.options.RequireAuth || header != "" {
			scheme, token, ok := strings.Cut(header, " ")
			var err error
			if ok && strings.EqualFold(scheme, "Bearer") {
				identity, err = s.Authenticate(r.Context(), token)
			}
			if err != nil || identity.Principal.UserID == "" {
				w.Header().Set("Content-Type", "application/json")
				w.WriteHeader(http.StatusUnauthorized)
				_, _ = io.WriteString(w, `{"error":"Unauthorized"}`)
				return
			}
		}
		next(w, r, identity)
	}
}

func (s *Server) streamable(w http.ResponseWriter, r *http.Request, identity Identity) {
	id := r.Header.Get("Mcp-Session-Id")
	var entry *session
	if id != "" {
		entry = s.sessions.get(id, identity, false)
		if entry == nil {
			http.Error(w, "Session not found", http.StatusNotFound)
			return
		}
	}
	if version := r.Header.Get("Mcp-Protocol-Version"); version != "" && !supportedVersion(version) {
		http.Error(w, "Unsupported MCP protocol version", http.StatusBadRequest)
		return
	}
	switch r.Method {
	case http.MethodPost:
		s.streamablePost(w, r, identity, entry)
	case http.MethodGet:
		if entry == nil {
			http.Error(w, "Missing session ID", http.StatusBadRequest)
			return
		}
		if accept := r.Header.Get("Accept"); accept != "" && !acceptsMedia(accept, "text/event-stream") {
			http.Error(w, "Accept must include text/event-stream", http.StatusNotAcceptable)
			return
		}
		serveEvents(w, r, entry, "")
	case http.MethodDelete:
		if entry == nil {
			http.Error(w, "Missing session ID", http.StatusBadRequest)
			return
		}
		s.sessions.remove(id)
		w.WriteHeader(http.StatusOK)
	default:
		w.Header().Set("Allow", "GET, POST, DELETE")
		w.WriteHeader(http.StatusMethodNotAllowed)
	}
}

func acceptsMedia(header, expected string) bool {
	for _, value := range strings.Split(header, ",") {
		media, params, err := mime.ParseMediaType(strings.TrimSpace(value))
		if err == nil && media == expected && params["q"] != "0" {
			return true
		}
	}
	return false
}

func (s *Server) openSSE(w http.ResponseWriter, r *http.Request, identity Identity) {
	if r.Method != http.MethodGet {
		w.Header().Set("Allow", "GET")
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	id, entry := s.sessions.create(identity, true)
	defer s.sessions.remove(id)
	serveEvents(w, r, entry, "/sse/messages/?session_id="+id)
}

func serveEvents(w http.ResponseWriter, r *http.Request, entry *session, endpoint string) {
	flusher, ok := w.(http.Flusher)
	if !ok {
		http.Error(w, "Streaming unavailable", http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache, no-transform")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	if endpoint != "" {
		_, _ = fmt.Fprintf(w, "event: endpoint\ndata: %s\n\n", endpoint)
	}
	flusher.Flush()
	heartbeat := time.NewTicker(15 * time.Second)
	defer heartbeat.Stop()
	for {
		select {
		case <-r.Context().Done():
			return
		case <-entry.done:
			return
		case data := <-entry.events:
			if _, err := fmt.Fprintf(w, "event: message\ndata: %s\n\n", data); err != nil {
				return
			}
		case <-heartbeat.C:
			if _, err := io.WriteString(w, ": ping\n\n"); err != nil {
				return
			}
		}
		flusher.Flush()
	}
}

func (s *Server) postSSE(w http.ResponseWriter, r *http.Request, identity Identity) {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", "POST")
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	id := r.URL.Query().Get("session_id")
	if id == "" {
		http.Error(w, "Missing session ID", http.StatusBadRequest)
		return
	}
	entry := s.sessions.get(id, identity, true)
	if entry == nil {
		http.Error(w, "Session not found", http.StatusNotFound)
		return
	}
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxMessageSize))
	if err != nil {
		http.Error(w, "Invalid request body", http.StatusBadRequest)
		return
	}
	if reply := s.dispatch(r.Context(), identity, data); reply != nil {
		encoded, err := json.Marshal(reply)
		if err != nil {
			http.Error(w, "Invalid response", http.StatusInternalServerError)
			return
		}
		select {
		case entry.events <- encoded:
		case <-entry.done:
			http.Error(w, "Session not found", http.StatusNotFound)
			return
		case <-r.Context().Done():
			return
		}
	}
	w.WriteHeader(http.StatusAccepted)
}

// streamablePost validates the transport headers and opens a session only after successful initialization.
func (s *Server) streamablePost(w http.ResponseWriter, r *http.Request, identity Identity, entry *session) {
	if accept := r.Header.Get("Accept"); accept != "" && (!acceptsMedia(accept, "application/json") || !acceptsMedia(accept, "text/event-stream")) {
		http.Error(w, "Accept must include application/json and text/event-stream", http.StatusNotAcceptable)
		return
	}
	if contentType := r.Header.Get("Content-Type"); contentType != "" {
		mediaType, _, err := mime.ParseMediaType(contentType)
		if err != nil || mediaType != "application/json" {
			http.Error(w, "Content-Type must be application/json", http.StatusUnsupportedMediaType)
			return
		}
	}
	data, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxMessageSize))
	if err != nil {
		http.Error(w, "Invalid request body", http.StatusBadRequest)
		return
	}
	var req request
	valid := json.Unmarshal(data, &req) == nil && req.Method == "initialize" && req.Version == "2.0" && req.ID != nil
	if entry == nil && !valid && req.Version == "2.0" {
		http.Error(w, "Missing session ID", http.StatusBadRequest)
		return
	}
	reply := s.dispatch(r.Context(), identity, data)
	if reply == nil {
		w.WriteHeader(http.StatusAccepted)
		return
	}
	if valid && reply.Error == nil && entry == nil {
		id, _ := s.sessions.create(identity, false)
		w.Header().Set("Mcp-Session-Id", id)
	}
	w.Header().Set("Content-Type", "application/json")
	if reply.Error != nil && (reply.Error.Code == -32700 || reply.Error.Code == -32600) {
		w.WriteHeader(http.StatusBadRequest)
	}
	_ = json.NewEncoder(w).Encode(reply)
}
