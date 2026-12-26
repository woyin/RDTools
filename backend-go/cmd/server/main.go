// Package main runs the RDTools API, worker, and scheduler process roles.
package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/woyin/RDTools/backend-go/internal/ai"
	"github.com/woyin/RDTools/backend-go/internal/api"
	"github.com/woyin/RDTools/backend-go/internal/config"
	"github.com/woyin/RDTools/backend-go/internal/emailoutbox"
	"github.com/woyin/RDTools/backend-go/internal/eventhints"
	"github.com/woyin/RDTools/backend-go/internal/execution"
	"github.com/woyin/RDTools/backend-go/internal/scheduler"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

// main selects the process role and manages its resources until shutdown.
func main() {
	if len(os.Args) == 2 && os.Args[1] == "readiness" {
		listen := os.Getenv("RDTOOLS_LISTEN_ADDR")
		if listen == "" {
			listen = ":8082"
		}
		if err := checkReadiness(listen); err != nil {
			log.Print(err)
			os.Exit(1)
		}
		return
	}
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("config: %v", err)
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	db, err := store.Open(ctx, cfg.DatabaseURL)
	if err != nil {
		log.Fatalf("database: %v", err)
	}
	defer db.Close()
	if err := db.ConfigureEventHints(cfg.EventsRedisURL); err != nil {
		log.Print("events Redis unavailable; using database polling")
	}

	role := "api"
	if len(os.Args) > 1 {
		role = os.Args[1]
	}
	if role == "worker" || role == "scheduler" {
		runBackgroundRole(ctx, cfg, db, role)
		return
	}
	if role != "api" || len(os.Args) > 2 {
		log.Fatal("usage: server [api|worker|scheduler]")
	}

	// Project event streams wake on the notifications PostgreSQL delivers at
	// commit; without the listener they poll the database every second. The
	// listener starts first so the HTTP port opens right after the email worker.
	bus, err := eventhints.ListenPostgres(ctx, cfg.DatabaseURL)
	if err != nil {
		log.Printf("project event notifications unavailable; using database polling: %v", err)
	} else {
		defer bus.Close()
		db.ConfigureEventBus(bus)
	}
	// SMTP holds a database row lock until its result commits. Keep its one
	// connection separate so a slow SMTP server cannot exhaust the API pool.
	email := emailoutbox.DefaultConfig()
	email.SMTPHost, email.SMTPFrom = cfg.Email.SMTPHost, cfg.Email.SMTPFrom
	email.SMTPPort, email.SMTPTLS = cfg.Email.SMTPPort, cfg.Email.SMTPTLS
	email.SMTPUsername, email.SMTPPassword = cfg.Email.SMTPUsername, cfg.Email.SMTPPassword
	var emailDone chan struct{}
	if email.Configured() {
		poolConfig, err := pgxpool.ParseConfig(cfg.DatabaseURL)
		if err != nil {
			log.Fatalf("email database: %v", err)
		}
		poolConfig.MaxConns = 1
		emailPool, err := pgxpool.NewWithConfig(ctx, poolConfig)
		if err != nil {
			log.Fatalf("email database: %v", err)
		}
		defer emailPool.Close()
		emailDone = make(chan struct{})
		go func() {
			defer close(emailDone)
			if err := emailoutbox.Run(ctx, emailPool, email, 5*time.Second); err != nil {
				log.Printf("email outbox stopped: %v", err)
			}
		}()
	}

	server := &http.Server{
		Addr:              cfg.ListenAddr,
		Handler:           api.FrontendHandler(api.New(cfg, db).Handler(), "./static"),
		ReadHeaderTimeout: 10 * time.Second,
		// IdleTimeout closes keep-alive connections between requests; an active
		// stream is a request in progress and is not affected.
		IdleTimeout: 60 * time.Second,
	}
	go func() {
		log.Printf("listening on %s", cfg.ListenAddr)
		if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatalf("listen: %v", err)
		}
	}()

	<-ctx.Done()
	shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if emailDone != nil {
		select {
		case <-emailDone:
		case <-shutdown.Done():
			log.Printf("email outbox shutdown: %v", shutdown.Err())
		}
	}
	if err := server.Shutdown(shutdown); err != nil {
		log.Printf("shutdown: %v", err)
		os.Exit(1)
	}
}

// runBackgroundRole runs the selected background service with its own connection pool.
func runBackgroundRole(ctx context.Context, cfg config.Config, db *store.Store, role string) {
	rolePool, err := pgxpool.New(ctx, cfg.DatabaseURL)
	if err != nil {
		log.Fatalf("%s database: %v", role, err)
	}
	defer rolePool.Close()
	flags := flag.NewFlagSet(role, flag.ExitOnError)
	if role == "scheduler" {
		integrationCtx, stopIntegrations := context.WithCancel(ctx)
		integrationsDone := make(chan struct{})
		go func() {
			defer close(integrationsDone)
			runIntegrationDeliveries(integrationCtx, db, "scheduler-integrations")
		}()
		interventionsDone := make(chan struct{})
		go func() {
			defer close(interventionsDone)
			runInterventionScheduler(integrationCtx, db, time.Minute)
		}()
		defer func() { stopIntegrations(); <-integrationsDone; <-interventionsDone }()
		poll := flags.Float64("poll-seconds", 60, "scheduler polling seconds")
		catchUp := flags.Int("catch-up-days", 3, "daily intent catch-up window")
		if err := flags.Parse(os.Args[2:]); err != nil {
			log.Fatal(err)
		}
		if err := scheduler.Loop(ctx, rolePool, time.Duration(*poll*float64(time.Second)), *catchUp, func(err error) { log.Printf("scheduler tick: %v", err) }); err != nil && !errors.Is(err, context.Canceled) {
			log.Fatal(err)
		}
		return
	}
	drain := flags.Float64("drain-timeout", 30, "seconds to finish an in-flight job after shutdown")
	if err := flags.Parse(os.Args[2:]); err != nil {
		log.Fatal(err)
	}
	hostname, err := os.Hostname()
	if err != nil {
		log.Fatal(err)
	}
	options := execution.DefaultOptions(fmt.Sprintf("%s:%d", hostname, os.Getpid()))
	options.Handlers = map[execution.HandlerKey]execution.JobHandler{}
	execution.RegisterProjectReportDraftHandler(options.Handlers, db, cfg.AI)
	execution.RegisterAgentJobHandlers(options.Handlers, db, execution.AgentJobOptions{Config: cfg})
	options.DrainTimeout = time.Duration(*drain * float64(time.Second))
	options.AIProvider = cfg.AI.DefaultProvider
	options.AIModel = cfg.AI.Providers[cfg.AI.DefaultProvider].Model
	options.Maintenance = store.MaintenanceOptions{WorkspaceRoot: cfg.WorkspaceRoot, ApprovalWindow: time.Duration(cfg.ApprovalWindowHours) * time.Hour, TerminalWindow: time.Duration(cfg.TerminalObservationWindowHours) * time.Hour, Generate: func(callCtx context.Context, messages []ai.Message, maxTokens int) (ai.Completion, error) {
		client, err := ai.NewClient(cfg.AI)
		if err != nil {
			return ai.Completion{}, err
		}
		return client.ChatCompletion(callCtx, messages, maxTokens)
	}}
	options.OnError = func(err error) { log.Printf("worker tick: %v", err) }
	log.Printf("worker supports scheduled kinds: %v; other execution actions remain unclaimed", execution.SupportedKinds())
	worker := execution.Worker{Pool: rolePool, Store: db, Options: options}
	if err := worker.Run(ctx); err != nil && !errors.Is(err, context.Canceled) {
		log.Fatal(err)
	}
}
