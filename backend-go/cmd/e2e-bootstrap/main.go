// Package main starts the RDTools API with disposable E2E data.
package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/api"
	"github.com/woyin/RDTools/backend-go/internal/authz"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/migrate"
	"github.com/woyin/RDTools/backend-go/internal/security"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

const (
	adminUsername = "e2e-admin"
	adminPassword = "e2e-password"
	sprintName    = "E2E Sprint"
)

type state struct {
	Schema  string      `json:"schema"`
	Port    int         `json:"port"`
	BaseURL string      `json:"base_url"`
	PID     int         `json:"pid"`
	Admin   credentials `json:"admin"`
}

type credentials struct {
	Username string `json:"username"`
	Password string `json:"password"`
}

func main() {
	dir := flag.String("state-dir", "", "directory for E2E state and artifacts (required)")
	port := flag.Int("port", 8901, "loopback HTTP port (0 selects a free port)")
	flag.Parse()
	if *dir == "" || *port < 0 || *port > 65535 || flag.NArg() != 0 {
		flag.Usage()
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, *dir, *port); err != nil {
		log.Fatal(err)
	}
}

func e2eConfig(dir string) (config.Config, error) {
	if strings.EqualFold(strings.TrimSpace(os.Getenv("RDTOOLS_APP__ENVIRONMENT")), "production") {
		return config.Config{}, errors.New("E2E bootstrap requires a non-production environment")
	}
	if databaseURL := os.Getenv("E2E_DATABASE_URL"); databaseURL != "" {
		if err := os.Setenv("RDTOOLS_DATABASE__URL", databaseURL); err != nil {
			return config.Config{}, err
		}
	}
	for key, value := range map[string]string{
		"RDTOOLS_APP__ENVIRONMENT":  "test",
		"RDTOOLS_AI_STUB_RESPONSES": "1",
		"RDTOOLS_AUTH__JWT_SECRET":  randomID() + randomID(),
	} {
		if err := os.Setenv(key, value); err != nil {
			return config.Config{}, err
		}
	}
	cfg, err := config.Load()
	cfg.DeliveryArtifactRoot = filepath.Join(dir, "delivery-artifacts")
	cfg.WorkspaceRoot = filepath.Join(dir, "workspaces")
	return cfg, err
}

func randomID() string {
	var id [16]byte
	rand.Read(id[:])
	return hex.EncodeToString(id[:])
}

// run prepares disposable test data and manages API startup and cleanup for the E2E launcher.
func run(ctx context.Context, dir string, port int) (runErr error) {
	cfg, err := e2eConfig(dir)
	if err != nil {
		return err
	}
	databaseURL, err := url.Parse(cfg.DatabaseURL)
	if err != nil || databaseURL.Host == "" || (databaseURL.Scheme != "postgres" && databaseURL.Scheme != "postgresql") {
		return errors.New("E2E requires an explicit PostgreSQL connection URL")
	}
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	listener, err := net.Listen("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)))
	if err != nil {
		return err
	}
	defer listener.Close()
	port = listener.Addr().(*net.TCPAddr).Port

	schema := "e2e_" + randomID()
	identifier := pgx.Identifier{schema}.Sanitize()
	// Replace caller-supplied search settings before opening any connection.
	query := databaseURL.Query()
	query.Del("options")
	query.Set("search_path", identifier+", pg_catalog")
	databaseURL.RawQuery = query.Encode()
	cfg.DatabaseURL = databaseURL.String()
	conn, err := pgx.Connect(ctx, cfg.DatabaseURL)
	if err != nil {
		return fmt.Errorf("connect to E2E PostgreSQL: %w", err)
	}
	defer conn.Close(context.Background())
	if _, err := conn.Exec(ctx, "CREATE SCHEMA "+identifier); err != nil {
		return fmt.Errorf("create E2E schema: %w", err)
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cancel()
		// A canceled migration can close its connection. Use a fresh one to clean up.
		cleanupConn, err := pgx.Connect(cleanup, cfg.DatabaseURL)
		if err == nil {
			defer cleanupConn.Close(context.Background())
			_, err = cleanupConn.Exec(cleanup, "DROP SCHEMA "+identifier+" CASCADE")
		}
		if err != nil {
			runErr = errors.Join(runErr, fmt.Errorf("drop E2E schema %s: %w", schema, err))
		}
	}()
	heads, err := migrate.Run(ctx, conn, schema, "up", "head")
	if err != nil {
		return fmt.Errorf("migrate E2E schema: %w", err)
	}
	db, err := store.Open(ctx, cfg.DatabaseURL)
	if err != nil {
		return err
	}
	defer db.Close()
	if err := seed(ctx, conn, db); err != nil {
		return err
	}

	cfg.ListenAddr = listener.Addr().String()
	if e2eOIDCEnabled() {
		frontendBase := strings.TrimRight(strings.TrimSpace(os.Getenv("E2E_FRONTEND_URL")), "/")
		if frontendBase == "" {
			frontendBase = "http://127.0.0.1:3100"
		}
		redirectURI := frontendBase + "/api/v1/auth/oauth/oidc/callback"
		idp, err := startE2EOIDCIdP(redirectURI)
		if err != nil {
			return fmt.Errorf("start E2E OIDC IdP: %w", err)
		}
		defer idp.close()
		cfg.OAuth.OIDCClientID = e2eOIDCClientID
		cfg.OAuth.OIDCClientSecret = e2eOIDCClientSecret
		cfg.OAuth.OIDCIssuer = idp.issuer
		cfg.OAuth.OIDCAuthorizeURL = idp.issuer + "/authorize"
		cfg.OAuth.OIDCTokenURL = idp.issuer + "/token"
		cfg.OAuth.OIDCJWKSURL = idp.issuer + "/jwks"
		cfg.OAuth.OIDCRedirectURI = redirectURI
		cfg.OAuth.OIDCAllowLocalIDP = true
		log.Printf("E2E OIDC IdP at %s", idp.issuer)
	}
	facts := state{Schema: schema, Port: port, BaseURL: "http://" + cfg.ListenAddr, PID: os.Getpid(), Admin: credentials{adminUsername, adminPassword}}
	data, err := json.MarshalIndent(facts, "", "  ")
	if err != nil {
		return err
	}
	statePath := filepath.Join(dir, "e2e-state.json")
	if err := os.WriteFile(statePath, data, 0600); err != nil {
		return err
	}
	log.Printf("E2E API at %s, schema %s, migration heads %v, state %s", facts.BaseURL, schema, heads, statePath)
	server := &http.Server{Handler: api.New(cfg, db).Handler(), ReadHeaderTimeout: 10 * time.Second}
	done := make(chan error, 1)
	go func() { done <- server.Serve(listener) }()
	select {
	case err := <-done:
		return err
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := server.Shutdown(shutdown); err != nil {
			return errors.Join(err, server.Close())
		}
		if err := <-done; !errors.Is(err, http.ErrServerClosed) {
			return err
		}
		return nil
	}
}

func seed(ctx context.Context, conn *pgx.Conn, db *store.Store) error {
	hash, err := security.HashPassword(adminPassword)
	if err != nil {
		return err
	}
	// The initial account has no existing actor to record in the user audit log.
	var adminID string
	err = conn.QueryRow(ctx, `INSERT INTO users
  (id, username, email, hashed_password, role, must_change_password, is_active, user_kind, mfa_enabled, auth_epoch)
  VALUES (gen_random_uuid(), $1, $2, $3, 'admin', false, true, 'human', false, 0)
  RETURNING id::text`, adminUsername, "e2e-admin@example.test", hash).Scan(&adminID)
	if err != nil {
		return fmt.Errorf("seed admin: %w", err)
	}
	principal := authz.Principal{UserID: adminID, IsAdmin: true}
	project, err := db.ProjectCRUDCreate(ctx, principal, map[string]any{
		"name": "E2E Project", "key": "E2E", "status": "planning",
	})
	if err != nil {
		return fmt.Errorf("seed project and default board: %w", err)
	}
	projectID := project["id"].(string)
	for _, item := range []struct{ title, status string }{
		{"E2E 主链事项", "needs_triage"},
		{"E2E 次要事项", "in_progress"},
	} {
		if _, err := db.CreateWorkItem(ctx, adminID, true, store.WorkItemCreate{
			Title: item.title, Status: item.status, ProjectID: &projectID, Type: "requirement", Priority: "medium",
		}); err != nil {
			return fmt.Errorf("seed work item %q: %w", item.title, err)
		}
	}
	if _, err := db.CreateSprint(ctx, principal, store.SprintCreate{ProjectID: projectID, Name: sprintName}); err != nil {
		return fmt.Errorf("seed sprint: %w", err)
	}
	return nil
}
