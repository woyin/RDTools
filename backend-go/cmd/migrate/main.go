// Package main applies and inspects RDTools PostgreSQL schema migrations.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"os"
	"os/signal"
	"strings"
	"syscall"
)

func main() {
	if e := run(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}

// run selects the migration action and target for the requested PostgreSQL schema.
func run() error {
	if len(os.Args) < 2 {
		return fmt.Errorf("usage: migrate up|down|status --schema NAME [--target REVISION|head|base]; DATABASE_URL required")
	}
	action := os.Args[1]
	if action != "up" && action != "down" && action != "status" {
		return fmt.Errorf("unknown command %q", action)
	}
	fs := flag.NewFlagSet(action, flag.ContinueOnError)
	schema := fs.String("schema", "", "existing PostgreSQL schema (required)")
	target := fs.String("target", "", "target revision; up defaults to head; down requires an explicit target")
	if e := fs.Parse(os.Args[2:]); e != nil {
		return e
	}
	if fs.NArg() != 0 {
		return fmt.Errorf("unexpected positional arguments")
	}
	if *schema == "" {
		return fmt.Errorf("--schema is required")
	}
	if action == "up" && *target == "" {
		*target = "head"
	}
	if action == "down" && *target == "" {
		return fmt.Errorf("down requires --target")
	}
	url := os.Getenv("RDTOOLS_DATABASE__URL")
	if url == "" {
		url = os.Getenv("DATABASE_URL")
	}
	if url == "" {
		return fmt.Errorf("RDTOOLS_DATABASE__URL or DATABASE_URL is required")
	}
	url = strings.Replace(url, "postgresql+asyncpg://", "postgres://", 1)
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	conn, e := pgx.Connect(ctx, url)
	if e != nil {
		return e
	}
	defer conn.Close(context.Background())
	heads, e := migrate.Run(ctx, conn, *schema, action, *target)
	if e != nil {
		return e
	}
	if heads == nil {
		heads = []string{}
	}
	return json.NewEncoder(os.Stdout).Encode(struct {
		Heads     []string `json:"heads"`
		Supported []string `json:"supported"`
	}{heads, migrate.Supported()})
}
