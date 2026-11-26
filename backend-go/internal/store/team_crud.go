package store

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"time"
)

// Team is one team row with its portfolio assignment and timestamps.
type Team struct {
	ID, Name, Key, Status    string
	Description, PortfolioID *string
	CreatedAt, UpdatedAt     time.Time
}

const teamColumns = `id::text,name,key,status,description,portfolio_id::text,created_at,updated_at`

func scanTeam(row pgx.Row) (Team, error) {
	var t Team
	err := row.Scan(&t.ID, &t.Name, &t.Key, &t.Status, &t.Description, &t.PortfolioID, &t.CreatedAt, &t.UpdatedAt)
	return t, err
}

// Teams lists teams newest first, optionally limited to one portfolio.
func (s *Store) Teams(ctx context.Context, portfolio *string) ([]Team, error) {
	sql := `SELECT ` + teamColumns + ` FROM teams`
	args := []any{}
	if portfolio != nil {
		sql += ` WHERE portfolio_id=$1::uuid`
		args = append(args, *portfolio)
	}
	sql += ` ORDER BY created_at DESC`
	rows, err := s.pool.Query(ctx, sql, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Team{}
	for rows.Next() {
		team, err := scanTeam(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, team)
	}
	return out, rows.Err()
}

// Team returns one team by ID.
func (s *Store) Team(ctx context.Context, id string) (Team, error) {
	return scanTeam(s.pool.QueryRow(ctx, `SELECT `+teamColumns+` FROM teams WHERE id=$1::uuid`, id))
}

// CreateTeam inserts a team and returns the stored row. An existing key
// returns a 409 rule error.
func (s *Store) CreateTeam(ctx context.Context, t Team) (Team, error) {
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM teams WHERE key=$1)`, t.Key).Scan(&exists); err != nil {
		return t, err
	}
	if exists {
		return t, RuleError{Status: 409, Detail: "团队标识已存在"}
	}
	return scanTeam(s.pool.QueryRow(ctx, `INSERT INTO teams(id,name,key,status,description,portfolio_id) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5::uuid) RETURNING `+teamColumns, t.Name, t.Key, t.Status, t.Description, t.PortfolioID))
}

// UpdateTeam writes only the values that differ from the stored row and
// returns the updated team. An empty change set returns the row unchanged.
func (s *Store) UpdateTeam(ctx context.Context, id string, values map[string]any) (Team, error) {
	t, err := s.Team(ctx, id)
	if err != nil {
		return t, err
	}
	changes := map[string]any{}
	for name, value := range values {
		var same bool
		switch name {
		case "name":
			same = value == t.Name
		case "key":
			same = value == t.Key
		case "status":
			same = value == t.Status
		case "description", "portfolio_id":
			current := t.Description
			if name == "portfolio_id" {
				current = t.PortfolioID
			}
			same = current == nil && value == nil
			if text, ok := value.(string); ok && current != nil {
				same = text == *current
			}
		}
		if !same {
			changes[name] = value
		}
	}
	if len(changes) == 0 {
		return t, nil
	}
	sql := `UPDATE teams SET updated_at=now()`
	args := []any{id}
	for _, name := range []string{"name", "key", "status", "description", "portfolio_id"} {
		if value, ok := changes[name]; ok {
			args = append(args, value)
			sql += fmt.Sprintf(",%s=$%d", name, len(args))
			if name == "portfolio_id" {
				sql += "::uuid"
			}
		}
	}
	return scanTeam(s.pool.QueryRow(ctx, sql+` WHERE id=$1::uuid RETURNING `+teamColumns, args...))
}

// TeamMember is one membership row joined with the user name fields.
type TeamMember struct {
	ID, TeamID, UserID, Role string
	CreatedAt                time.Time
	Username, FullName       *string
}

const teamMemberColumns = `m.id::text,m.team_id::text,m.user_id::text,m.role,m.created_at,u.username,u.full_name`

func scanTeamMember(row pgx.Row) (TeamMember, error) {
	var m TeamMember
	err := row.Scan(&m.ID, &m.TeamID, &m.UserID, &m.Role, &m.CreatedAt, &m.Username, &m.FullName)
	return m, err
}

// TeamMembers lists the memberships of one team.
func (s *Store) TeamMembers(ctx context.Context, team string) ([]TeamMember, error) {
	rows, err := s.pool.Query(ctx, `SELECT `+teamMemberColumns+` FROM team_members m LEFT JOIN users u ON u.id=m.user_id WHERE m.team_id=$1::uuid`, team)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TeamMember{}
	for rows.Next() {
		m, err := scanTeamMember(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// TeamMember returns one membership by team and user.
func (s *Store) TeamMember(ctx context.Context, team, user string) (TeamMember, error) {
	return scanTeamMember(s.pool.QueryRow(ctx, `SELECT `+teamMemberColumns+` FROM team_members m LEFT JOIN users u ON u.id=m.user_id WHERE m.team_id=$1::uuid AND m.user_id=$2::uuid`, team, user))
}

// CreateTeamMember adds a user to a team. An existing membership returns a
// 409 rule error.
func (s *Store) CreateTeamMember(ctx context.Context, team, user, role string) (TeamMember, error) {
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM team_members WHERE team_id=$1::uuid AND user_id=$2::uuid)`, team, user).Scan(&exists); err != nil {
		return TeamMember{}, err
	}
	if exists {
		return TeamMember{}, RuleError{Status: 409, Detail: "该用户已是团队成员"}
	}
	return scanTeamMember(s.pool.QueryRow(ctx, `INSERT INTO team_members(id,team_id,user_id,role) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3) RETURNING id::text,team_id::text,user_id::text,role,created_at,(SELECT username FROM users WHERE id=$2::uuid),(SELECT full_name FROM users WHERE id=$2::uuid)`, team, user, role))
}

// UpdateTeamMember changes the member role when it differs and returns the
// membership.
func (s *Store) UpdateTeamMember(ctx context.Context, team, user, role string) (TeamMember, error) {
	m, err := s.TeamMember(ctx, team, user)
	if err != nil {
		return m, err
	}
	if m.Role != role {
		if _, err := s.pool.Exec(ctx, `UPDATE team_members SET role=$3,updated_at=now() WHERE team_id=$1::uuid AND user_id=$2::uuid`, team, user, role); err != nil {
			return m, err
		}
		m.Role = role
	}
	return m, nil
}

// DeleteTeamMember removes one membership after the membership is found.
func (s *Store) DeleteTeamMember(ctx context.Context, team, user string) error {
	if _, err := s.TeamMember(ctx, team, user); err != nil {
		return err
	}
	_, err := s.pool.Exec(ctx, `DELETE FROM team_members WHERE team_id=$1::uuid AND user_id=$2::uuid`, team, user)
	return err
}
