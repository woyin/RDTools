// Command pilot-local-smoke-db creates and drops the disposable PostgreSQL
// database used by scripts/pilot-local-smoke.sh.
//
// It only ever connects to a loopback PostgreSQL server and only drops a
// database whose name carries the rdp_smoke_ prefix, so shared databases such
// as rdtools_test or the drill databases are never modified.
//
// Usage (from backend-go so the module resolves pgx):
//
//	go run ../scripts/pilot-local-smoke-db.go create
//	go run ../scripts/pilot-local-smoke-db.go drop --name rdp_smoke_xxxxxxxx
//
// The base connection string comes from --base or RDTOOLS_TEST_DATABASE_URL.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"net/url"
	"os"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
)

const smokeDatabasePrefix = "rdp_smoke_"

// loopbackHost reports whether host is one of the loopback names.
func loopbackHost(host string) bool {
	switch strings.ToLower(strings.Trim(host, "[]")) {
	case "127.0.0.1", "localhost", "::1":
		return true
	}
	return false
}

// baseDSN resolves the base connection string and refuses non-loopback hosts.
func baseDSN(flagValue string) (string, error) {
	raw := strings.TrimSpace(flagValue)
	if raw == "" {
		raw = strings.TrimSpace(os.Getenv("RDTOOLS_TEST_DATABASE_URL"))
	}
	if raw == "" {
		return "", fmt.Errorf("--base or RDTOOLS_TEST_DATABASE_URL is required")
	}
	parsed, err := url.Parse(raw)
	if err != nil {
		return "", fmt.Errorf("parse base DSN: %w", err)
	}
	if parsed.Hostname() == "" || !loopbackHost(parsed.Hostname()) {
		return "", fmt.Errorf("refusing non-loopback database host %q", parsed.Hostname())
	}
	if parsed.Scheme != "postgres" && parsed.Scheme != "postgresql" {
		return "", fmt.Errorf("base DSN must use postgres:// or postgresql://")
	}
	return raw, nil
}

// randomSuffix returns 8 hex characters for a unique database name.
func randomSuffix() (string, error) {
	var buf [4]byte
	if _, err := rand.Read(buf[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(buf[:]), nil
}

// create makes a fresh empty database and prints {name, dsn} as JSON.
func create(base string) error {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	conn, err := pgx.Connect(ctx, base)
	if err != nil {
		return fmt.Errorf("connect base database: %w", err)
	}
	defer conn.Close(context.Background())
	suffix, err := randomSuffix()
	if err != nil {
		return err
	}
	name := smokeDatabasePrefix + suffix
	if _, err := conn.Exec(ctx, "CREATE DATABASE "+pgx.Identifier{name}.Sanitize()); err != nil {
		return fmt.Errorf("create database %s: %w", name, err)
	}
	parsed, err := url.Parse(base)
	if err != nil {
		return err
	}
	parsed.Path = "/" + name
	parsed.RawQuery = ""
	out, err := json.Marshal(map[string]string{"name": name, "dsn": parsed.String()})
	if err != nil {
		return err
	}
	fmt.Println(string(out))
	return nil
}

// drop removes exactly one smoke database, refusing any other name.
func drop(base, name string) error {
	if !strings.HasPrefix(name, smokeDatabasePrefix) || strings.ContainsAny(name, "\"'; ") {
		return fmt.Errorf("refusing to drop %q: only %s* databases created by this script may be dropped", name, smokeDatabasePrefix)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	conn, err := pgx.Connect(ctx, base)
	if err != nil {
		return fmt.Errorf("connect base database: %w", err)
	}
	defer conn.Close(context.Background())
	if _, err := conn.Exec(ctx, "DROP DATABASE "+pgx.Identifier{name}.Sanitize()+" WITH (FORCE)"); err != nil {
		return fmt.Errorf("drop database %s: %w", name, err)
	}
	out, err := json.Marshal(map[string]any{"dropped": true, "name": name})
	if err != nil {
		return err
	}
	fmt.Println(string(out))
	return nil
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: pilot-local-smoke-db create|drop [--base DSN] [--name NAME]")
		os.Exit(2)
	}
	action := os.Args[1]
	flags := flag.NewFlagSet(action, flag.ContinueOnError)
	base := flags.String("base", "", "loopback PostgreSQL base DSN")
	name := flags.String("name", "", "smoke database name (drop only)")
	if err := flags.Parse(os.Args[2:]); err != nil {
		os.Exit(2)
	}
	dsn, err := baseDSN(*base)
	if err != nil {
		fmt.Fprintln(os.Stderr, "pilot-local-smoke-db:", err)
		os.Exit(2)
	}
	switch action {
	case "create":
		err = create(dsn)
	case "drop":
		if strings.TrimSpace(*name) == "" {
			fmt.Fprintln(os.Stderr, "pilot-local-smoke-db: --name is required for drop")
			os.Exit(2)
		}
		err = drop(dsn, *name)
	default:
		fmt.Fprintf(os.Stderr, "pilot-local-smoke-db: unknown action %q\n", action)
		os.Exit(2)
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, "pilot-local-smoke-db:", err)
		os.Exit(1)
	}
}
