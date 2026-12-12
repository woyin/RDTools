package main

import (
	"bytes"
	"context"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/testdb"
	"os"
	"strings"
	"testing"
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
	dsn, cleanup, err := testdb.Fresh(ctx, databaseURL)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() {
		if e := cleanup(context.Background()); e != nil {
			t.Error(e)
		}
	})
	t.Setenv("RDTOOLS_DATABASE__URL", dsn)
	conn, err := pgx.Connect(ctx, dsn)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close(ctx) })
	password := "BootstrapPass1!"
	read := func(string) (string, error) { return password, nil }
	var out, errOut bytes.Buffer
	args := []string{"create-admin", "--username", "bootstrap-admin", "--email", "bootstrap@example.test"}
	if code := run(ctx, args, read, &out, &errOut); code != 0 {
		t.Fatalf("bootstrap code=%d: %s", code, errOut.String())
	}
	var hash, role, kind string
	var mustChange bool
	if err := conn.QueryRow(ctx, "SELECT hashed_password,role,user_kind,must_change_password FROM users WHERE username='bootstrap-admin'").Scan(&hash, &role, &kind, &mustChange); err != nil {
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
