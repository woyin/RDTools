package main

import (
	"bytes"
	"context"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"net/url"
	"os"
	"strings"
	"testing"
	"time"
)

func TestCreateAdminValidation(t *testing.T) {
	for _, tc := range []struct {
		name      string
		passwords []string
		want      string
	}{{"mismatch", []string{"FirstPass1!", "OtherPass2!"}, "Passwords do not match"}, {"policy", []string{"weak", "weak"}, "密码长度不能少于"}} {
		t.Run(tc.name, func(t *testing.T) {
			i := 0
			read := func(string) (string, error) { p := tc.passwords[i]; i++; return p, nil }
			var out, errOut bytes.Buffer
			code := run(context.Background(), []string{"create-admin", "--username", "admin", "--email", "a@example.test"}, read, &out, &errOut)
			if code != 2 || !strings.Contains(errOut.String(), tc.want) {
				t.Fatalf("code=%d stderr=%s", code, errOut.String())
			}
		})
	}
}
func TestCreateAdminPG(t *testing.T) {
	databaseURL := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if databaseURL == "" {
		t.Skip("set RDTOOLS_TEST_DATABASE_URL for isolated administrator bootstrap")
	}
	ctx := context.Background()
	conn, err := pgx.Connect(ctx, databaseURL)
	if err != nil {
		t.Fatal(err)
	}
	schema := fmt.Sprintf("admin_bootstrap_test_%d", time.Now().UnixNano())
	quoted := pgx.Identifier{schema}.Sanitize()
	if _, err := conn.Exec(ctx, "CREATE SCHEMA "+quoted); err != nil {
		conn.Close(ctx)
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if _, err := conn.Exec(context.Background(), "DROP SCHEMA "+quoted+" CASCADE"); err != nil {
			t.Error(err)
		}
		conn.Close(context.Background())
	})
	if _, err := migrate.Run(ctx, conn, schema, "up", "head"); err != nil {
		t.Fatal(err)
	}
	parsed, err := url.Parse(databaseURL)
	if err != nil {
		t.Fatal(err)
	}
	query := parsed.Query()
	query.Set("search_path", schema)
	parsed.RawQuery = query.Encode()
	t.Setenv("RDTOOLS_DATABASE__URL", parsed.String())
	password := "BootstrapPass1!"
	read := func(string) (string, error) { return password, nil }
	var out, errOut bytes.Buffer
	args := []string{"create-admin", "--username", "bootstrap-admin", "--email", "bootstrap@example.test"}
	if code := run(ctx, args, read, &out, &errOut); code != 0 {
		t.Fatalf("bootstrap code=%d: %s", code, errOut.String())
	}
	var hash, role, kind string
	var mustChange bool
	if err := conn.QueryRow(ctx, "SELECT hashed_password,role,user_kind,must_change_password FROM "+quoted+`.users WHERE username='bootstrap-admin'`).Scan(&hash, &role, &kind, &mustChange); err != nil {
		t.Fatal(err)
	}
	if !security.VerifyPassword(password, hash) || role != "admin" || kind != "human" || mustChange {
		t.Fatalf("incorrect bootstrap identity role=%s kind=%s mustChange=%v", role, kind, mustChange)
	}
	for _, duplicate := range [][]string{args, {"create-admin", "--username", "second", "--email", "bootstrap@example.test"}} {
		out.Reset()
		errOut.Reset()
		if code := run(ctx, duplicate, read, &out, &errOut); code != 1 || !strings.Contains(errOut.String(), "Username or email already exists") {
			t.Fatalf("duplicate code=%d stderr=%s", code, errOut.String())
		}
	}
}
