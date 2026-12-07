package store

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
)

// VersionDocument is the wire representation shared by version queries.
type VersionDocument map[string]any

const versionJSON = `SELECT jsonb_build_object('id',v.id,'project_id',v.project_id,'name',v.name,'description',v.description,'release_date',v.release_date,'status',v.status,'released_by',v.released_by,'released_by_name',COALESCE(NULLIF(u.full_name,''),u.username),'affects_count',(SELECT count(*) FROM work_item_versions l WHERE l.version_id=v.id AND l.version_type='affects'),'fix_count',(SELECT count(*) FROM work_item_versions l WHERE l.version_id=v.id AND l.version_type='fix'),'created_at',v.created_at,'updated_at',v.updated_at) FROM project_versions v LEFT JOIN users u ON u.id=v.released_by`

func versionScan(row pgx.Row) (VersionDocument, error) {
	var raw []byte
	if err := row.Scan(&raw); err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ruleError(404, "版本不存在")
		}
		return nil, err
	}
	var v VersionDocument
	err := json.Unmarshal(raw, &v)
	return v, err
}

// VersionByID returns one project version with its link counters.
func (s *Store) VersionByID(ctx context.Context, id string) (VersionDocument, error) {
	return versionScan(s.pool.QueryRow(ctx, versionJSON+` WHERE v.id=$1::uuid`, id))
}

// ListVersions returns the versions of one project, newest release date first.
// An empty status returns all versions.
func (s *Store) ListVersions(ctx context.Context, project, status string) ([]VersionDocument, error) {
	rows, err := s.pool.Query(ctx, versionJSON+` WHERE v.project_id=$1::uuid AND ($2='' OR v.status=$2) ORDER BY v.release_date DESC NULLS LAST,v.name`, project, status)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []VersionDocument{}
	for rows.Next() {
		v, e := versionScan(rows)
		if e != nil {
			return nil, e
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// CreateVersion inserts an unreleased version and returns the stored document.
func (s *Store) CreateVersion(ctx context.Context, project string, data map[string]any) (VersionDocument, error) {
	var id string
	err := s.pool.QueryRow(ctx, `INSERT INTO project_versions(id,project_id,name,description,release_date,status,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::date,'unreleased',now(),now()) RETURNING id::text`, project, data["name"], data["description"], data["release_date"]).Scan(&id)
	if err != nil {
		return nil, err
	}
	return s.VersionByID(ctx, id)
}

// UpdateVersion keeps the stored value of every field that is absent from
// data and returns the updated document.
func (s *Store) UpdateVersion(ctx context.Context, id string, data map[string]any) (VersionDocument, error) {
	_, err := s.pool.Exec(ctx, `UPDATE project_versions SET name=COALESCE($2,name),description=COALESCE($3,description),release_date=COALESCE($4::date,release_date),status=COALESCE($5,status),updated_at=now() WHERE id=$1::uuid`, id, data["name"], data["description"], data["release_date"], data["status"])
	if err != nil {
		return nil, err
	}
	return s.VersionByID(ctx, id)
}

// ReleaseVersion marks a version released in one transaction. When closeItems
// is true, the done and needs_validation fix items are closed in the same
// transaction.
func (s *Store) ReleaseVersion(ctx context.Context, id, user string, closeItems bool) (VersionDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	_, err = tx.Exec(ctx, `UPDATE project_versions SET status='released',release_date=(now() AT TIME ZONE 'UTC')::date,released_by=$2::uuid,updated_at=now() WHERE id=$1::uuid`, id, user)
	if err != nil {
		return nil, err
	}
	if closeItems {
		_, err = tx.Exec(ctx, `UPDATE work_items SET status='closed',updated_at=now() WHERE status IN ('done','needs_validation') AND id IN (SELECT work_item_id FROM work_item_versions WHERE version_id=$1::uuid AND version_type='fix')`, id)
		if err != nil {
			return nil, err
		}
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	return s.VersionByID(ctx, id)
}

// DeleteVersion deletes one version and its work item links in one
// transaction.
func (s *Store) DeleteVersion(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, `DELETE FROM work_item_versions WHERE version_id=$1::uuid`, id); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM project_versions WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// WorkItemVersions returns the version links of one work item.
func (s *Store) WorkItemVersions(ctx context.Context, id string) ([]VersionDocument, error) {
	rows, err := s.pool.Query(ctx, `SELECT jsonb_build_object('id',l.id,'work_item_id',l.work_item_id,'version_id',l.version_id,'version_type',l.version_type,'version_name',v.name,'created_at',l.created_at) FROM work_item_versions l JOIN project_versions v ON v.id=l.version_id WHERE l.work_item_id=$1::uuid`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []VersionDocument{}
	for rows.Next() {
		v, e := versionScan(rows)
		if e != nil {
			return nil, e
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// LinkVersion links a work item to a version of the same project. A version
// of another project returns a 422 rule error and an existing link returns a
// 409 rule error.
func (s *Store) LinkVersion(ctx context.Context, itemID, versionID, kind string) (VersionDocument, error) {
	v, err := s.VersionByID(ctx, versionID)
	if err != nil {
		return nil, err
	}
	item, err := s.WorkItemByID(ctx, itemID)
	if err != nil {
		return nil, err
	}
	project := v["project_id"].(string)
	if !sameOptionalUUID(item.ProjectID, &project) {
		return nil, ruleError(422, "版本必须属于事项所在项目")
	}
	var exists bool
	if err = s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM work_item_versions WHERE work_item_id=$1::uuid AND version_id=$2::uuid AND version_type=$3)`, itemID, versionID, kind).Scan(&exists); err != nil {
		return nil, err
	}
	if exists {
		return nil, ruleError(409, "工作项已关联此版本")
	}
	return versionScan(s.pool.QueryRow(ctx, `INSERT INTO work_item_versions(id,work_item_id,version_id,version_type,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,now(),now()) RETURNING jsonb_build_object('id',id,'work_item_id',work_item_id,'version_id',version_id,'version_type',version_type,'version_name',$4::text,'created_at',created_at)`, itemID, versionID, kind, v["name"]))
}

// UnlinkVersion deletes one work item version link. A missing link returns a
// 404 rule error.
func (s *Store) UnlinkVersion(ctx context.Context, item, id string) error {
	tag, err := s.pool.Exec(ctx, `DELETE FROM work_item_versions WHERE id=$1::uuid AND work_item_id=$2::uuid`, id, item)
	if err == nil && tag.RowsAffected() == 0 {
		return ruleError(404, "工作项未关联此版本")
	}
	return err
}

// VersionReport returns the fix item progress of each project version: total,
// completed and completion percentage by status.
func (s *Store) VersionReport(ctx context.Context, project string) ([]VersionDocument, error) {
	versions, err := s.ListVersions(ctx, project, "")
	if err != nil {
		return nil, err
	}
	ids := []string{}
	for _, v := range versions {
		if id, ok := v["id"].(string); ok {
			ids = append(ids, id)
		}
	}
	// One grouped query replaces a status count query per version.
	counts := map[string]map[string]int{}
	if len(ids) > 0 {
		rows, err := s.pool.Query(ctx, `SELECT l.version_id::text, w.status, count(*) FROM work_item_versions l JOIN work_items w ON w.id=l.work_item_id WHERE l.version_id = ANY($1::uuid[]) AND l.version_type='fix' GROUP BY l.version_id, w.status`, ids)
		if err != nil {
			return nil, err
		}
		defer rows.Close()
		for rows.Next() {
			var versionID, status string
			var n int
			if err := rows.Scan(&versionID, &status, &n); err != nil {
				return nil, err
			}
			if counts[versionID] == nil {
				counts[versionID] = map[string]int{}
			}
			counts[versionID][status] = n
		}
		if err := rows.Err(); err != nil {
			return nil, err
		}
	}
	out := []VersionDocument{}
	for _, v := range versions {
		id, _ := v["id"].(string)
		breakdown := counts[id]
		if breakdown == nil {
			breakdown = map[string]int{}
		}
		done := breakdown["done"] + breakdown["closed"]
		pct := 0.0
		total := 0
		for _, n := range breakdown {
			total += n
		}
		if total > 0 {
			pct = float64(int(float64(done)/float64(total)*1000+0.5)) / 10
		}
		out = append(out, VersionDocument{"version_id": v["id"], "version_name": v["name"], "status": v["status"], "release_date": v["release_date"], "total_fix_items": total, "completed_fix_items": done, "completion_pct": pct, "status_breakdown": breakdown})
	}
	return out, nil
}
