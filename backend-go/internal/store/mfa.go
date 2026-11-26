package store

import "context"

// SetMFA updates a user's stored multi-factor authentication settings.
func (s *Store) SetMFA(ctx context.Context, id string, enabled bool, secret *string) (User, error) {
	return scanUser(s.pool.QueryRow(ctx, `UPDATE users SET mfa_enabled=$2,mfa_secret=$3,updated_at=now() WHERE id=$1::uuid RETURNING `+userColumns, id, enabled, secret))
}
