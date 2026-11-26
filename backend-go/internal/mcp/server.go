// Package mcp serves RDTools tools over the Model Context Protocol and enforces tool authorization.
package mcp

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"sort"

	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

const protocolVersion = "2025-11-25"

// Options configures MCP authentication and runtime behavior.
type Options struct {
	JWTSecret    string
	RequireAuth  bool
	AllowAPIKey  bool
	AllowJWT     bool
	Email        store.CommentEmailConfig
	AI           config.AISettings
	ArtifactRoot string
}

// Arguments holds decoded tool inputs by schema property name.
type Arguments map[string]any

// Identity carries the authenticated principal and its credential scopes.
type Identity struct {
	Principal     authz.Principal
	Projects      []string
	Entities      []string
	APIKeyID      string
	CorrelationID *string
}

// Tool describes an MCP tool and its implementation callback.
type Tool struct {
	Name        string                                                     `json:"name"`
	Description string                                                     `json:"description"`
	InputSchema Schema                                                     `json:"inputSchema"`
	Run         func(context.Context, Identity, Arguments) (string, error) `json:"-"`
}

// Schema describes the input shape published for a tool.
type Schema struct {
	Type       string              `json:"type"`
	Properties map[string]Property `json:"properties"`
	Required   []string            `json:"required,omitempty"`
}

// Property describes a schema property and any array item constraints.
type Property struct {
	Type    string    `json:"type"`
	Default any       `json:"default,omitempty"`
	Items   *Property `json:"items,omitempty"`
}

// Server holds the shared MCP tool, policy, and session registries.
type Server struct {
	db       *store.Store
	options  Options
	tools    map[string]Tool
	policies map[string]ToolPolicy
	sessions sessionRegistry
}

// New constructs a server with the built-in tools and policies.
func New(db *store.Store, options Options) *Server {
	s := &Server{db: db, options: options, tools: make(map[string]Tool), policies: make(map[string]ToolPolicy)}
	s.registerFoundationTools()
	s.registerExtendedTools()
	return s
}

// RegisterTool and RegisterPolicy are configuration-time operations.
func (s *Server) RegisterTool(t Tool) { s.tools[t.Name] = t }

// RegisterPolicy assigns the authorization policy for the named tool.
func (s *Server) RegisterPolicy(name string, p ToolPolicy) { s.policies[name] = p }

// call requires a registered policy and validates arguments and access before invoking a tool.
func (s *Server) call(ctx context.Context, identity Identity, name string, args Arguments) (string, error) {
	policy, ok := s.policies[name]
	if !ok {
		return "", fmt.Errorf("工具 %s 未登记授权策略，拒绝执行", name)
	}
	tool, ok := s.tools[name]
	if !ok {
		return "", fmt.Errorf("未知的工具 %s", name)
	}
	if identity.Principal.UserID == "" {
		return "", errors.New("未认证：缺少调用身份")
	}
	inputs := make(Arguments, len(tool.InputSchema.Properties)+1)
	for key := range tool.InputSchema.Properties {
		if value, ok := args[key]; ok {
			inputs[key] = value
		}
	}
	if (policy.ProjectSource == "object" || policy.ProjectSource == "parent") && args["project_id"] != nil {
		inputs["project_id"] = args["project_id"]
	}
	args = inputs
	if len(identity.Entities) > 0 {
		scope := "tools:write"
		if policy.Action == "view" || policy.Action == "" {
			scope = "tools:read"
		}
		if !slices.Contains(identity.Entities, name) && !slices.Contains(identity.Entities, scope) {
			return "", errors.New("凭据 scope 不包含该工具")
		}
	}
	for _, key := range tool.InputSchema.Required {
		if args[key] == nil {
			return "", fmt.Errorf("缺少参数 %s", key)
		}
	}
	for key, property := range tool.InputSchema.Properties {
		if args[key] == nil && property.Default != nil {
			args[key] = property.Default
		}
		if args[key] != nil && !property.valid(args[key]) {
			return "", fmt.Errorf("无效的参数 %s", key)
		}
	}
	if identity.Principal.UserID != "" && identity.CorrelationID == nil {
		correlation := randomID()
		identity.CorrelationID = &correlation
	}
	if err := s.authorize(ctx, identity, policy, args); err != nil {
		return "", err
	}
	return tool.Run(ctx, identity, args)
}

func (p Property) valid(value any) bool {
	switch p.Type {
	case "string":
		_, ok := value.(string)
		return ok
	case "integer":
		n, ok := value.(float64)
		return ok && n == float64(int(n))
	case "number":
		_, ok := value.(float64)
		return ok
	case "boolean":
		_, ok := value.(bool)
		return ok
	case "object":
		_, ok := value.(map[string]any)
		return ok
	case "array":
		values, ok := value.([]any)
		if !ok {
			return false
		}
		for _, v := range values {
			if p.Items != nil && !p.Items.valid(v) {
				return false
			}
		}
		return true
	}
	return false
}

func supportedVersion(version string) bool {
	switch version {
	case "2024-11-05", "2025-03-26", "2025-06-18", protocolVersion:
		return true
	default:
		return false
	}
}

type request struct {
	Version string          `json:"jsonrpc"`
	ID      json.RawMessage `json:"id"`
	Method  string          `json:"method"`
	Params  json.RawMessage `json:"params"`
}

type response struct {
	Version string          `json:"jsonrpc"`
	ID      json.RawMessage `json:"id"`
	Result  any             `json:"result,omitempty"`
	Error   *rpcError       `json:"error,omitempty"`
}

type rpcError struct {
	Code    int    `json:"code"`
	Message string `json:"message"`
}

// dispatch handles one JSON-RPC message and returns nil when no reply is due.
func (s *Server) dispatch(ctx context.Context, identity Identity, data []byte) *response {
	result := &response{Version: "2.0", ID: json.RawMessage("null")}
	fail := func(code int, message string) *response { result.Error = &rpcError{code, message}; return result }
	if !json.Valid(data) {
		return fail(-32700, "Parse error")
	}
	var req request
	if json.Unmarshal(data, &req) != nil || req.Version != "2.0" || req.Method == "" {
		return fail(-32600, "Invalid Request")
	}
	if req.ID == nil {
		return nil
	}
	switch req.ID[0] {
	case '"', 'n', '-', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9':
	default:
		return fail(-32600, "Invalid Request")
	}
	result.ID = req.ID
	switch req.Method {
	case "initialize":
		version := protocolVersion
		var params struct {
			ProtocolVersion string `json:"protocolVersion"`
		}
		if len(req.Params) > 0 && json.Unmarshal(req.Params, &params) != nil {
			return fail(-32602, "Invalid params")
		}
		if supportedVersion(params.ProtocolVersion) {
			version = params.ProtocolVersion
		}
		result.Result = map[string]any{"protocolVersion": version, "capabilities": map[string]any{"tools": struct{}{}}, "serverInfo": map[string]string{"name": "RDTools", "version": "1.0.0"}}
	case "ping":
		result.Result = struct{}{}
	case "tools/list":
		names := make([]string, 0, len(s.tools))
		for name := range s.tools {
			names = append(names, name)
		}
		sort.Strings(names)
		list := make([]Tool, 0, len(names))
		for _, name := range names {
			list = append(list, s.tools[name])
		}
		result.Result = map[string]any{"tools": list}
	case "tools/call":
		var params struct {
			Name      string    `json:"name"`
			Arguments Arguments `json:"arguments"`
		}
		if json.Unmarshal(req.Params, &params) != nil || params.Name == "" {
			return fail(-32602, "Invalid params")
		}
		text, err := s.call(ctx, identity, params.Name, params.Arguments)
		if err != nil {
			text = "错误：" + err.Error()
		}
		result.Result = map[string]any{"content": []map[string]string{{"type": "text", "text": text}}, "isError": err != nil}
	default:
		return fail(-32601, "Method not found")
	}
	return result
}
