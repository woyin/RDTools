package store

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// ManagedAgent represents a managed agent identity and its configuration.
type ManagedAgent struct {
	ID       string   `json:"id"`
	Username string   `json:"username"`
	Name     string   `json:"agent_name"`
	Projects []string `json:"project_ids"`
	Scopes   []string `json:"tool_scopes"`
	Active   bool     `json:"is_active"`
	APIKey   string   `json:"api_key,omitempty"`
}

// CreateManagedAgent provisions a managed agent identity and its associated records.
func (s *Store) CreateManagedAgent(ctx context.Context, actor, username, name string, fullName *string, projects, scopes []string) (ManagedAgent, error) {
	result := ManagedAgent{Username: username, Name: name, Projects: projects, Scopes: scopes, Active: true}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return result, err
	}
	defer tx.Rollback(ctx)
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE username=$1 OR agent_name=$2)`, username, name).Scan(&exists); err != nil {
		return result, err
	}
	if exists {
		return result, RuleError{Status: 409, Detail: "agent_name 或用户名已存在"}
	}
	for _, project := range projects {
		if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM projects WHERE id=$1::uuid)`, project).Scan(&exists); err != nil {
			return result, err
		}
		if !exists {
			return result, RuleError{Status: 422, Detail: "项目 " + project + " 不存在"}
		}
	}
	if fullName == nil || *fullName == "" {
		fullName = &name
	}
	err = tx.QueryRow(ctx, `INSERT INTO users(id,username,email,full_name,hashed_password,user_kind,agent_name,role,is_active,must_change_password,auth_epoch) VALUES(gen_random_uuid(),$1::text,$1::text||'@agents.internal',$2,NULL,'agent',$3,'developer',true,false,0) RETURNING id::text`, username, fullName, name).Scan(&result.ID)
	if err != nil {
		var pg *pgconn.PgError
		if errors.As(err, &pg) && pg.Code == "23505" {
			return result, RuleError{Status: 409, Detail: "agent_name 或用户名已存在"}
		}
		return result, err
	}
	for _, project := range projects {
		if _, err := tx.Exec(ctx, `INSERT INTO project_members(id,project_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,'member')`, project, result.ID); err != nil {
			return result, err
		}
	}
	entropy := make([]byte, 32)
	if _, err := rand.Read(entropy); err != nil {
		return result, err
	}
	raw := "rdtools_sk_" + base64.RawURLEncoding.EncodeToString(entropy)
	digest := sha256.Sum256([]byte(raw))
	prefix := raw[:18]
	projectJSON, err := json.Marshal(projects)
	if err != nil {
		return result, err
	}
	scopeJSON, err := json.Marshal(scopes)
	if err != nil {
		return result, err
	}
	if _, err := tx.Exec(ctx, `INSERT INTO api_keys(id,name,key_hash,key_prefix,user_id,scope_projects,scope_entities,is_active) VALUES(gen_random_uuid(),$1,$2,$3,$4::uuid,$5,$6,true)`, "agent:"+name, hex.EncodeToString(digest[:]), prefix, result.ID, string(projectJSON), string(scopeJSON)); err != nil {
		return result, err
	}
	if err := managedAgentAudit(ctx, tx, actor, result.ID, "admin.agent.create", map[string]any{"agent_name": name, "project_ids": projects, "tool_scopes": scopes, "key_prefix": prefix}); err != nil {
		return result, err
	}
	if err := tx.Commit(ctx); err != nil {
		return result, err
	}
	result.APIKey = raw
	return result, nil
}
func managedAgentAudit(ctx context.Context, tx pgx.Tx, actor, id, action string, changes any) error {
	raw, err := json.Marshal(changes)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,actor_type) VALUES(gen_random_uuid(),$1::uuid,$2,'user',$3,$4,'human')`, actor, action, id, string(raw))
	return err
}

// DeactivateManagedAgent disables a managed agent identity.
func (s *Store) DeactivateManagedAgent(ctx context.Context, actor, id string) (ManagedAgent, error) {
	result := ManagedAgent{Projects: []string{}, Scopes: []string{}}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return result, err
	}
	defer tx.Rollback(ctx)
	err = tx.QueryRow(ctx, `SELECT id::text,username,coalesce(agent_name,''),is_active FROM users WHERE id=$1::uuid AND user_kind='agent' FOR UPDATE`, id).Scan(&result.ID, &result.Username, &result.Name, &result.Active)
	if errors.Is(err, pgx.ErrNoRows) {
		return result, RuleError{Status: 404, Detail: "Agent 身份不存在"}
	}
	if err != nil {
		return result, err
	}
	rows, err := tx.Query(ctx, `SELECT project_id::text FROM project_members WHERE user_id=$1::uuid`, id)
	if err != nil {
		return result, err
	}
	for rows.Next() {
		var project string
		if err := rows.Scan(&project); err != nil {
			rows.Close()
			return result, err
		}
		result.Projects = append(result.Projects, project)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return result, err
	}
	rows, err = tx.Query(ctx, `SELECT scope_entities FROM api_keys WHERE user_id=$1::uuid`, id)
	if err != nil {
		return result, err
	}
	count := 0
	for rows.Next() {
		var raw string
		if err := rows.Scan(&raw); err != nil {
			rows.Close()
			return result, err
		}
		var scopes []string
		if json.Unmarshal([]byte(raw), &scopes) == nil {
			result.Scopes = append(result.Scopes, scopes...)
		}
		count++
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return result, err
	}
	if _, err := tx.Exec(ctx, `UPDATE users SET is_active=false,updated_at=now() WHERE id=$1::uuid`, id); err != nil {
		return result, err
	}
	if _, err := tx.Exec(ctx, `UPDATE api_keys SET is_active=false,updated_at=now() WHERE user_id=$1::uuid`, id); err != nil {
		return result, err
	}
	if err := managedAgentAudit(ctx, tx, actor, id, "admin.agent.deactivate", map[string]any{"agent_name": result.Name, "revoked_keys": count}); err != nil {
		return result, err
	}
	if err := tx.Commit(ctx); err != nil {
		return result, err
	}
	result.Active = false
	return result, nil
}
