package mcp

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"strings"

	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

const APIKeyPrefix = "rdtools_sk_"

var errUnauthorized = errors.New("Unauthorized")

// HashAPIKey returns the hexadecimal SHA-256 digest of an API key.
func HashAPIKey(token string) string {
	hash := sha256.Sum256([]byte(token))
	return hex.EncodeToString(hash[:])
}

// GenerateAPIKey returns the raw key, its stored hash and its display prefix.
func GenerateAPIKey() (raw, hash, prefix string) {
	var secret [32]byte
	_, _ = rand.Read(secret[:])
	raw = APIKeyPrefix + base64.RawURLEncoding.EncodeToString(secret[:])
	return raw, HashAPIKey(raw), raw[:len(APIKeyPrefix)+8]
}

func parseScope(raw string) ([]string, error) {
	if raw == "" {
		return nil, nil
	}
	var entries []any
	if json.Unmarshal([]byte(raw), &entries) != nil || entries == nil {
		return nil, errUnauthorized
	}
	scope := make([]string, 0, len(entries))
	for _, entry := range entries {
		value, ok := entry.(string)
		if !ok {
			return nil, errUnauthorized
		}
		scope = append(scope, value)
	}
	return scope, nil
}

// Authenticate resolves an enabled credential to its principal and scopes.
func (s *Server) Authenticate(ctx context.Context, token string) (Identity, error) {
	var identity Identity
	if strings.HasPrefix(token, APIKeyPrefix) {
		if !s.options.AllowAPIKey {
			return identity, errUnauthorized
		}
		var projects, entities, user, role string
		hash := HashAPIKey(token)
		tx, err := s.db.Begin(ctx)
		if err != nil {
			return identity, errUnauthorized
		}
		defer tx.Rollback(ctx)
		err = tx.QueryRow(ctx, `SELECT k.id::text,u.id::text,u.role,k.scope_projects,k.scope_entities
   FROM api_keys k JOIN users u ON u.id=k.user_id WHERE k.key_hash=$1 AND k.is_active AND u.is_active
   AND (k.expires_at IS NULL OR k.expires_at >= now() AT TIME ZONE 'UTC') FOR UPDATE OF k`, hash).Scan(&identity.APIKeyID, &user, &role, &projects, &entities)
		if err != nil {
			return Identity{}, errUnauthorized
		}
		if identity.Projects, err = parseScope(projects); err != nil {
			return Identity{}, err
		}
		if identity.Entities, err = parseScope(entities); err != nil {
			return Identity{}, err
		}
		if _, err = tx.Exec(ctx, `UPDATE api_keys SET last_used_at=now() AT TIME ZONE 'UTC' WHERE id=$1`, identity.APIKeyID); err != nil {
			return Identity{}, errUnauthorized
		}
		if err := tx.Commit(ctx); err != nil {
			return Identity{}, errUnauthorized
		}
		identity.Principal = store.Principal(user, role == "admin")
		return identity, nil
	}
	if !s.options.AllowJWT || s.options.JWTSecret == "" {
		return identity, errUnauthorized
	}
	claims, err := security.ParseToken(s.options.JWTSecret, token)
	if err != nil {
		return identity, errUnauthorized
	}
	user, err := s.db.UserByID(ctx, claims.Sub)
	if err != nil || !user.IsActive || claims.Ver != user.AuthEpoch {
		return identity, errUnauthorized
	}
	identity.Principal = store.Principal(user.ID, user.Role == "admin")
	return identity, nil
}
