package main

import (
	"context"
	"encoding/json"
	"fmt"
	"github.com/jackc/pgx/v5"
	"io"
	"os"
	"testing"
	"time"
)

func TestPostgresCLI(t *testing.T) {
	url := os.Getenv("RDTOOLS_TEST_DATABASE_URL")
	if url == "" {
		t.Skip("RDTOOLS_TEST_DATABASE_URL not set; isolated PostgreSQL CLI test skipped")
	}
	ctx := context.Background()
	conn, e := pgx.Connect(ctx, url)
	if e != nil {
		t.Fatal(e)
	}
	schema := fmt.Sprintf("rdtools_migrate_cli_test_%d", time.Now().UnixNano())
	q := pgx.Identifier{schema}.Sanitize()
	if _, e = conn.Exec(ctx, "CREATE SCHEMA "+q); e != nil {
		conn.Close(ctx)
		t.Fatal(e)
	}
	t.Cleanup(func() {
		if _, e := conn.Exec(ctx, "DROP SCHEMA "+q+" CASCADE"); e != nil {
			t.Error(e)
		}
		conn.Close(ctx)
	})
	t.Setenv("DATABASE_URL", url)
	oldArgs := os.Args
	oldStdout := os.Stdout
	defer func() { os.Args = oldArgs; os.Stdout = oldStdout }()
	for _, tc := range []struct {
		args []string
		head string
	}{{[]string{"status", "--schema", schema}, ""}, {[]string{"up", "--schema", schema}, "20261226_0051"}, {[]string{"status", "--schema", schema}, "20261226_0051"}, {[]string{"down", "--schema", schema, "--target", "base"}, ""}} {
		reader, writer, e := os.Pipe()
		if e != nil {
			t.Fatal(e)
		}
		// Drain the pipe while run() writes. Without a reader a pipe holds only 512 bytes on
		// macOS 27, and the status JSON lists 88 supported revisions, so run() would block forever.
		type pipeOutput struct {
			raw []byte
			err error
		}
		drained := make(chan pipeOutput, 1)
		go func() {
			raw, err := io.ReadAll(reader)
			drained <- pipeOutput{raw, err}
		}()
		os.Stdout = writer
		os.Args = append([]string{"migrate"}, tc.args...)
		err := run()
		writer.Close()
		os.Stdout = oldStdout
		got := <-drained
		reader.Close()
		if err != nil || got.err != nil {
			t.Fatal(tc.args, err, got.err)
		}
		raw := got.raw
		var output struct{ Heads, Supported []string }
		if e = json.Unmarshal(raw, &output); e != nil {
			t.Fatal(e)
		}
		if len(output.Supported) != 98 {
			t.Fatal(len(output.Supported))
		}
		if tc.head == "" {
			if len(output.Heads) != 0 {
				t.Fatal(output.Heads)
			}
		} else if len(output.Heads) != 1 || output.Heads[0] != tc.head {
			t.Fatal(output.Heads)
		}
	}
}
