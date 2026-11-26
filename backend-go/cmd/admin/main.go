// Package main bootstraps the RDTools administrator account.
package main

import (
	"bufio"
	"context"
	"flag"
	"fmt"
	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"golang.org/x/term"
	"io"
	"os"
	"os/signal"
	"strings"
	"syscall"
)

func main() {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	reader := bufio.NewReader(os.Stdin)
	readPassword := func(prompt string) (string, error) {
		fmt.Fprint(os.Stderr, prompt)
		if term.IsTerminal(int(os.Stdin.Fd())) {
			value, err := term.ReadPassword(int(os.Stdin.Fd()))
			fmt.Fprintln(os.Stderr)
			return string(value), err
		}
		value, err := reader.ReadString('\n')
		if err == io.EOF && len(value) > 0 {
			err = nil
		}
		return strings.TrimSuffix(strings.TrimSuffix(value, "\n"), "\r"), err
	}
	os.Exit(run(ctx, os.Args[1:], readPassword, os.Stdout, os.Stderr))
}

// run parses create-admin arguments, reads the password interactively, and reports the CLI exit status.
func run(ctx context.Context, args []string, readPassword func(string) (string, error), out, errOut io.Writer) int {
	if len(args) == 0 || args[0] != "create-admin" {
		fmt.Fprintln(errOut, "usage: admin create-admin --username NAME --email ADDRESS")
		return 2
	}
	flags := flag.NewFlagSet("create-admin", flag.ContinueOnError)
	flags.SetOutput(errOut)
	username := flags.String("username", "", "administrator username")
	email := flags.String("email", "", "administrator email")
	if err := flags.Parse(args[1:]); err != nil {
		return 2
	}
	if *username == "" || *email == "" || flags.NArg() != 0 {
		fmt.Fprintln(errOut, "--username and --email are required")
		return 2
	}
	password, err := readPassword("Admin password: ")
	if err != nil {
		fmt.Fprintln(errOut, "Cannot read password")
		return 2
	}
	confirmation, err := readPassword("Confirm password: ")
	if err != nil {
		fmt.Fprintln(errOut, "Cannot read password confirmation")
		return 2
	}
	if password != confirmation {
		fmt.Fprintln(errOut, "Passwords do not match")
		return 2
	}
	if problems := security.ValidatePassword(password); len(problems) > 0 {
		fmt.Fprintln(errOut, strings.Join(problems, "; "))
		return 2
	}
	url := os.Getenv("RDTOOLS_DATABASE__URL")
	if url == "" {
		fmt.Fprintln(errOut, "RDTOOLS_DATABASE__URL is required")
		return 1
	}
	url = strings.Replace(url, "postgresql+asyncpg://", "postgres://", 1)
	connection, err := pgx.Connect(ctx, url)
	if err != nil {
		fmt.Fprintln(errOut, "Database connection failed:", err)
		return 1
	}
	defer connection.Close(context.Background())
	tx, err := connection.Begin(ctx)
	if err != nil {
		fmt.Fprintln(errOut, "Cannot start transaction:", err)
		return 1
	}
	defer tx.Rollback(context.Background())
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM users WHERE username=$1 OR email=$2)`, *username, *email).Scan(&exists); err != nil {
		fmt.Fprintln(errOut, "Cannot check administrator:", err)
		return 1
	}
	if exists {
		fmt.Fprintln(errOut, "Username or email already exists")
		return 1
	}
	hash, err := security.HashPassword(password)
	if err != nil {
		fmt.Fprintln(errOut, "Password hashing failed")
		return 1
	}
	if _, err := tx.Exec(ctx, `INSERT INTO users(id,username,email,full_name,hashed_password,role,must_change_password,is_active,user_kind,mfa_enabled,auth_epoch) VALUES(gen_random_uuid(),$1,$2,$1,$3,'admin',false,true,'human',false,0)`, *username, *email, hash); err != nil {
		fmt.Fprintln(errOut, "Cannot create administrator:", err)
		return 1
	}
	if err := tx.Commit(ctx); err != nil {
		fmt.Fprintln(errOut, "Cannot commit administrator:", err)
		return 1
	}
	fmt.Fprintf(out, "Created administrator: %s\n", *username)
	return 0
}
