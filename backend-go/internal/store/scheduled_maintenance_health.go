package store

import (
	"context"
	"github.com/jackc/pgx/v5"
	"strings"
)

func highRisk(s string) bool { s = strings.ToLower(s); return s == "high" || s == "critical" }

// Read fresh context in the job transaction. No cross-transaction TTL cache.
func scheduledHealthContext(ctx context.Context, tx pgx.Tx, project string) ([]byte, error) {
	var raw []byte
	e := tx.QueryRow(ctx, `WITH wi AS(SELECT * FROM work_items WHERE project_id=$1::uuid), sp AS(SELECT * FROM sprints WHERE project_id=$1::uuid)
 SELECT json_build_object('project_id',$1::text,
 'work_items',coalesce((SELECT json_agg(json_build_object('id',id::text,'title',title,'type',type,'status',status,'priority',priority,'acceptance_criteria',acceptance_criteria,'due_date',due_date::text,'completion_percentage',completion_percentage)) FROM wi WHERE requirement_kind IS NULL),'[]'::json),
 'requirements',coalesce((SELECT json_agg(json_build_object('id',id::text,'title',title,'type',requirement_kind,'status',status,'priority',priority,'acceptance_criteria',acceptance_criteria)) FROM wi WHERE requirement_kind IS NOT NULL),'[]'::json),
 'sprints',coalesce((SELECT json_agg(json_build_object('id',id::text,'name',name,'status',status,'start_date',start_date::text,'end_date',end_date::text)) FROM sp),'[]'::json),
 'statistics',json_build_object('work_item_count',(SELECT count(*) FROM wi WHERE requirement_kind IS NULL),'requirement_count',(SELECT count(*) FROM wi WHERE requirement_kind IS NOT NULL),'sprint_count',(SELECT count(*) FROM sp),
 'work_item_status_counts',coalesce((SELECT json_object_agg(status,n) FROM(SELECT status,count(*) n FROM wi WHERE requirement_kind IS NULL GROUP BY status) c),'{}'::json),
 'requirement_status_counts',coalesce((SELECT json_object_agg(status,n) FROM(SELECT status,count(*) n FROM wi WHERE requirement_kind IS NOT NULL GROUP BY status) c),'{}'::json)),
 'learned_constraints',coalesce((SELECT json_agg(rule ORDER BY created_at) FROM(SELECT created_at,'['||category||'] '||constraint_text||CASE WHEN coalesce(anti_pattern_example,'')<>'' THEN '（反面示例：'||anti_pattern_example||'）' ELSE '' END rule FROM project_learned_constraints WHERE project_id=$1::uuid AND status='active') c),'[]'::json))`, project).Scan(&raw)
	if e != nil {
		return nil, e
	}
	return raw, nil
}
