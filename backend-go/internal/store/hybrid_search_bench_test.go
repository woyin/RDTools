package store

import (
	"context"
	"os"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

func perfPool(b testing.TB) *pgxpool.Pool {
	b.Helper()
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		b.Skip("requires PostgreSQL")
	}
	ctx := context.Background()
	cfg, err := pgxpool.ParseConfig(url)
	if err != nil {
		b.Fatal(err)
	}
	cfg.MaxConns = 1
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		b.Fatal(err)
	}
	b.Cleanup(pool.Close)
	return pool
}

func TestKeywordFallbackPG(t *testing.T) {
	pool := perfPool(t)
	ctx := context.Background()
	const id = "00000000-0000-0000-0000-000000000001"
	_, err := pool.Exec(ctx, `CREATE TEMP TABLE entity_embeddings AS SELECT $1::uuid project_id, 'work_item'::text entity_type, k entity_id, title, 'ticket'::text content_snippet,'[1,0]'::jsonb vector_json FROM (VALUES ('a','A_B%\D'),('b','Kite'),('c','delay'),('d','航班')) AS data(k,title)`, id)
	if err != nil {
		t.Fatal(err)
	}
	s := &Store{pool: pool}
	for q, want := range map[string]map[string]float64{`a_b%\d`: {"a": 1}, "kite": {"b": 1}, "航班 DELAY": {"c": 0.5, "d": 0.5}, "%": {"a": 1}, "_": {"a": 1}, "": {"a": 0, "b": 0, "c": 0, "d": 0}} {
		hits, err := s.HybridSearchEmbeddings(ctx, id, q, nil, 10)
		if err != nil || len(hits) != len(want) {
			t.Fatalf("%q: %+v %v", q, hits, err)
		}
		for _, hit := range hits {
			if score, ok := want[hit.EntityID]; !ok || score != hit.CombinedScore {
				t.Fatalf("%q: %+v", q, hit)
			}
		}
	}
}

func TestWIPSingleConnectionPG(t *testing.T) {
	pool := perfPool(t)
	const id = "00000000-0000-0000-0000-000000000001"
	project := id
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	_, err := pool.Exec(ctx, `CREATE TEMP TABLE kanban_columns AS SELECT gen_random_uuid() id, '00000000-0000-0000-0000-000000000001'::uuid board_id, k AS name,k AS status_key,NULL::json statuses,1 wip_limit,true enforce_wip_hard,n sort_order FROM (VALUES ('review',1),('test',2)) AS cols(k,n);
 CREATE TEMP TABLE work_items AS SELECT '00000000-0000-0000-0000-000000000001'::uuid project_id,'review'::text status FROM generate_series(1,2);
 INSERT INTO work_items VALUES(gen_random_uuid(),'test')`)
	if err != nil {
		t.Fatal(err)
	}
	s := &Store{pool: pool}
	var out KanbanSLEMetrics
	if err := s.fillKanbanWIPColumns(ctx, id, &project, &out); err != nil {
		t.Fatal(err)
	}
	if len(out.Columns) != 2 || out.Columns[0].ActiveCount != 2 || !out.Columns[0].OverLimit || out.Columns[1].ActiveCount != 0 {
		t.Fatalf("columns: %+v", out.Columns)
	}
}

// BenchmarkKeywordFallback exercises real database transfer and ranking with 1536-dimensional embeddings.
func BenchmarkKeywordFallback(b *testing.B) {
	ctx := context.Background()
	pool := perfPool(b)
	const project = "00000000-0000-0000-0000-000000000001"
	_, err := pool.Exec(ctx, `CREATE TEMP TABLE entity_embeddings AS
 SELECT '00000000-0000-0000-0000-000000000001'::uuid project_id, 'work_item'::text entity_type, i::text entity_id,
 'Issue ' || i title, CASE WHEN i=501 THEN '航班 DELAY' ELSE 'ordinary ticket' END content_snippet,
 (SELECT jsonb_agg(round(random()::numeric,8)) FROM generate_series(1,1536)) vector_json
 FROM generate_series(1,1000) i`)
	if err != nil {
		b.Fatal(err)
	}
	s := &Store{pool: pool}
	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		hits, err := s.HybridSearchEmbeddings(ctx, project, "航班 delay", nil, 10)
		if err != nil || len(hits) != 1 || hits[0].EntityID != "501" || hits[0].CombinedScore != 1 || hits[0].VectorScore != 0 {
			b.Fatalf("hits=%v err=%v", hits, err)
		}
	}
}
