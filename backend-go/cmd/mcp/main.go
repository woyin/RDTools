// Package main runs the RDTools MCP server.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/mcp"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func main() {
	if err := run(); err != nil {
		log.Print(err)
		os.Exit(1)
	}
}

// run opens the configured store and serves MCP over the selected transport.
func run() error {
	transport := flag.String("transport", "http", "http, sse or stdio")
	configPath := flag.String("config", "", "RDTools config.yaml path")
	flag.Parse()
	if flag.NArg() != 0 {
		return errors.New("unexpected arguments")
	}
	yamlConfig, err := loadYAMLSettings(*configPath)
	if err != nil {
		return err
	}
	mcpConfig := yamlConfig.MCP
	enabled, err := booleanSetting("ENABLED", defaultValue(mcpConfig.Enabled, true))
	if err != nil {
		return err
	}
	if !enabled {
		return errors.New("MCP server is disabled")
	}
	if *transport != "http" && *transport != "sse" && *transport != "stdio" {
		return fmt.Errorf("unknown transport %q", *transport)
	}
	requireAuth, err := booleanSetting("AUTH__REQUIRE_AUTH", defaultValue(mcpConfig.Auth.RequireAuth, true))
	if err != nil {
		return err
	}
	allowAPIKey, err := booleanSetting("AUTH__ALLOW_API_KEY", defaultValue(mcpConfig.Auth.AllowAPIKey, true))
	if err != nil {
		return err
	}
	allowJWT, err := booleanSetting("AUTH__ALLOW_JWT", defaultValue(mcpConfig.Auth.AllowJWT, true))
	if err != nil {
		return err
	}
	settings, err := config.Load()
	if err != nil {
		return err
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	db, err := store.Open(ctx, settings.DatabaseURL)
	if err != nil {
		return err
	}
	defer db.Close()
	server := mcp.New(db, mcp.Options{JWTSecret: settings.JWTSecret, RequireAuth: requireAuth, AllowAPIKey: allowAPIKey, AllowJWT: allowJWT, AI: settings.AI, ArtifactRoot: os.Getenv("RDTOOLS_DELIVERY__ARTIFACT_STORAGE_ROOT"), Email: store.CommentEmailConfig{Enabled: settings.Email.SMTPHost != "", AppBaseURL: settings.Email.AppBaseURL}})
	if *transport == "stdio" {
		var identity mcp.Identity
		if token := os.Getenv("RDTOOLS_MCP_TOKEN"); requireAuth || token != "" {
			identity, err = server.Authenticate(ctx, token)
			if err != nil {
				return err
			}
		}
		stopReading := context.AfterFunc(ctx, func() { _ = os.Stdin.Close() })
		defer stopReading()
		err := server.ServeStdio(ctx, os.Stdin, os.Stdout, identity)
		if ctx.Err() != nil {
			return nil
		}
		return err
	}
	host := setting("HOST", defaultValue(mcpConfig.Host, "0.0.0.0"))
	port := setting("PORT", strconv.Itoa(defaultValue(mcpConfig.Port, 8081)))
	if n, err := strconv.Atoi(port); err != nil || n < 1 || n > 65535 {
		return errors.New("invalid MCP PORT")
	}
	mux := http.NewServeMux()
	server.RegisterMCPRoutes(mux)
	httpServer := &http.Server{Addr: net.JoinHostPort(host, port), Handler: mux, ReadHeaderTimeout: 10 * time.Second, BaseContext: func(net.Listener) context.Context { return ctx }}
	done := make(chan struct{})
	go func() {
		defer close(done)
		<-ctx.Done()
		shutdown, stop := context.WithTimeout(context.Background(), 5*time.Second)
		defer stop()
		_ = httpServer.Shutdown(shutdown)
	}()
	err = httpServer.ListenAndServe()
	cancel()
	<-done
	if errors.Is(err, http.ErrServerClosed) {
		return nil
	}
	return err
}

func setting(key, fallback string) string {
	for _, prefix := range []string{"RDTOOLS_MCP__MCP__", "RDTOOLS_MCP__"} {
		if value, ok := os.LookupEnv(prefix + key); ok {
			return value
		}
	}
	return fallback
}

func booleanSetting(key string, fallback bool) (bool, error) {
	value, err := strconv.ParseBool(setting(key, strconv.FormatBool(fallback)))
	if err != nil {
		return false, fmt.Errorf("invalid MCP setting %s: %w", key, err)
	}
	return value, nil
}
