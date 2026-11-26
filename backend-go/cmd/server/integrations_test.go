package main

import (
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/store"
	"net/url"
	"os"
	"testing"
	"time"
)

func TestIntegrationDeliveryLoopPG(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL required")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 90*time.Second)
	defer cancel()
	conn, err := pgx.Connect(ctx, databaseURL)
	if err != nil {
		t.Fatal(err)
	}
	defer conn.Close(context.Background())
	schema := fmt.Sprintf("integration_loop_%d", time.Now().UnixNano())
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := conn.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		t.Fatal(err)
	}
	defer conn.Exec(context.Background(), "DROP SCHEMA "+quoted+" CASCADE")
	if _, err := migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Exec(ctx, "SET search_path TO "+quoted); err != nil {
		t.Fatal(err)
	}
	parsed, err := url.Parse(databaseURL)
	if err != nil {
		t.Fatal(err)
	}
	query := parsed.Query()
	query.Set("search_path", schema)
	parsed.RawQuery = query.Encode()
	db, err := store.Open(ctx, parsed.String())
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var owner, project, integration string
	if err := conn.QueryRow(ctx, `INSERT INTO users(id,username,email,is_active,role) VALUES(gen_random_uuid(),'integration-loop','loop@example.test',true,'admin') RETURNING id::text`).Scan(&owner); err != nil {
		t.Fatal(err)
	}
	if err := conn.QueryRow(ctx, `INSERT INTO projects(id,name,key,status,owner_id) VALUES(gen_random_uuid(),'Loop','LOOP','active',$1::uuid) RETURNING id::text`, owner).Scan(&project); err != nil {
		t.Fatal(err)
	}
	if err := conn.QueryRow(ctx, `INSERT INTO integrations(id,project_id,integration_type,name,enabled,webhook_token) VALUES(gen_random_uuid(),$1::uuid,'github','Loop',true,'test-only') RETURNING id::text`, project).Scan(&integration); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Exec(ctx, `INSERT INTO repositories(id,project_id,name,url,default_branch) VALUES(gen_random_uuid(),$1::uuid,'repo','https://github.com/demo/check.git','main')`, project); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Exec(ctx, `INSERT INTO delivery_webhook_events(id,integration_id,provider,delivery_id,event_type,payload_hash,payload,status) VALUES(gen_random_uuid(),$1::uuid,'github','loop-check','check_run','test-hash',$2,'received')`, integration, `{"repository":{"full_name":"demo/check"},"check_run":{"id":13,"status":"completed","conclusion":"success","head_sha":"abcdef","name":"build","pull_requests":[{"number":4}],"updated_at":"2026-06-01T12:00:00Z"}}`); err != nil {
		t.Fatal(err)
	}
	if _, err := conn.Exec(ctx, `INSERT INTO delivery_webhook_events(id,integration_id,provider,delivery_id,event_type,payload_hash,payload,status,payload_expires_at) VALUES(gen_random_uuid(),$1::uuid,'github','expired','push','old-hash','{}','processed',now()-interval '1 second')`, integration); err != nil {
		t.Fatal(err)
	}
	loopCtx, stop := context.WithCancel(ctx)
	done := make(chan struct{})
	go func() { defer close(done); runIntegrationDeliveries(loopCtx, db, "test-loop") }()
	defer func() { stop(); <-done }()
	ticker := time.NewTicker(10 * time.Millisecond)
	defer ticker.Stop()
	for {
		var processed, purged, checks int
		if err := conn.QueryRow(ctx, `SELECT (SELECT count(*) FROM delivery_webhook_events WHERE delivery_id='loop-check' AND status='processed'),(SELECT count(*) FROM delivery_webhook_events WHERE delivery_id='expired' AND payload IS NULL),(SELECT count(*) FROM delivery_check_attempts WHERE head_sha='abcdef' AND conclusion='success')`).Scan(&processed, &purged, &checks); err != nil {
			t.Fatal(err)
		}
		if processed == 1 && purged == 1 && checks == 1 {
			break
		}
		select {
		case <-ctx.Done():
			t.Fatalf("integration loop did not drain and purge: processed=%d purged=%d checks=%d", processed, purged, checks)
		case <-ticker.C:
		}
	}
}
