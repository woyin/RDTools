package store

import (
	"context"
	"encoding/json"
	"errors"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// GitRepositoryPermission checks the permission required for a repository operation.
func (s *Store) GitRepositoryPermission(ctx context.Context, p authz.Principal, project, action string) error {
	return authz.EnsureProjectPermission(ctx, s.pool, p, &project, authz.ResourceRepositories, action)
}

// ListGitRepositories lists repository records for the requested scope.
func (s *Store) ListGitRepositories(ctx context.Context, project string) ([]json.RawMessage, error) {
	rows, err := s.pool.Query(ctx, `SELECT to_jsonb(r) FROM repositories r WHERE project_id=$1`, project)
	if err != nil {
		return nil, err
	}
	return pgx.CollectRows(rows, pgx.RowTo[json.RawMessage])
}

// GitRepository retrieves the stored repository representation for an ID.
type GitRepository struct {
	Project, URL, Branch string
	Body                 json.RawMessage
}

// GetGitRepository retrieves a repository after checking the requested access.
func (s *Store) GetGitRepository(ctx context.Context, id string) (GitRepository, error) {
	var result GitRepository
	err := s.pool.QueryRow(ctx, `SELECT project_id,url,default_branch,to_jsonb(r) FROM repositories r WHERE id=$1`, id).Scan(&result.Project, &result.URL, &result.Branch, &result.Body)
	if errors.Is(err, pgx.ErrNoRows) {
		return result, ErrNotFound
	}
	return result, err
}

// SaveGitRepository persists a repository configuration after checking its scope and permissions.
func (s *Store) SaveGitRepository(ctx context.Context, id, project string, data map[string]any) (json.RawMessage, error) {
	raw, err := json.Marshal(data)
	if err != nil {
		return nil, err
	}
	var result json.RawMessage
	if id == "" {
		err = s.pool.QueryRow(ctx, `WITH input AS (SELECT $2::jsonb AS j) INSERT INTO repositories AS r (id,project_id,name,url,description,default_branch)
  SELECT gen_random_uuid(),$1,j->>'name',j->>'url',j->>'description',COALESCE(j->>'default_branch','main') FROM input RETURNING to_jsonb(r)`, project, raw).Scan(&result)
	} else {
		err = s.pool.QueryRow(ctx, `WITH input AS (SELECT $2::jsonb AS j) UPDATE repositories AS r SET
  name=CASE WHEN j?'name' THEN j->>'name' ELSE name END,
  url=CASE WHEN j?'url' THEN j->>'url' ELSE url END,
  description=CASE WHEN j?'description' THEN j->>'description' ELSE description END,
  default_branch=CASE WHEN j?'default_branch' THEN j->>'default_branch' ELSE default_branch END,
  updated_at=CASE WHEN j <> '{}'::jsonb THEN now() ELSE updated_at END FROM input WHERE id=$1 RETURNING to_jsonb(r)`, id, raw).Scan(&result)
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return result, err
}

// DeleteGitRepository removes a repository configuration after checking its scope and permissions.
func (s *Store) DeleteGitRepository(ctx context.Context, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM repositories WHERE id=$1`, id)
	if err == nil && tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return err
}
