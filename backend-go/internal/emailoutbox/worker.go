// Package emailoutbox consumes the durable email_outbox queue. Producers and
// application lifecycle/configuration wiring live outside this package.
package emailoutbox

import (
	"context"
	"crypto/tls"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const MaxAttempts = 5

// Config mirrors Python EmailConfig's SMTP fields. SMTPTLS means STARTTLS,
// not implicit TLS. SMTPImplicitTLS adds an explicit TLS connection mode;
// it cannot be combined with SMTPTLS. TLSConfig optionally supplies trust
// roots/server identity; it is cloned before use. No settings are read globally.
type Config struct {
	SMTPHost        string
	SMTPPort        int
	SMTPTLS         bool
	SMTPImplicitTLS bool
	SMTPUsername    string
	SMTPPassword    string
	SMTPFrom        string
	Timeout         time.Duration
	TLSConfig       *tls.Config
}

// DefaultConfig preserves Python's port, STARTTLS and timeout defaults.
// Set SMTPHost and SMTPFrom before running a configured worker.
func DefaultConfig() Config { return Config{SMTPPort: 587, SMTPTLS: true, Timeout: 10 * time.Second} }

// Configured reports whether both the SMTP host and sender are set.
func (c Config) Configured() bool {
	return strings.TrimSpace(c.SMTPHost) != "" && strings.TrimSpace(c.SMTPFrom) != ""
}
func (c Config) validate() error {
	if c.SMTPPort < 1 || c.SMTPPort > 65535 {
		return fmt.Errorf("SMTPPort must be between 1 and 65535")
	}
	if c.SMTPTLS && c.SMTPImplicitTLS {
		return errors.New("SMTPTLS (STARTTLS) and SMTPImplicitTLS are mutually exclusive")
	}
	if c.Timeout < 0 {
		return errors.New("Timeout must not be negative")
	}
	return nil
}

// Message contains the fields consumed by the sender; bodies are already
// rendered by the producer. ID identifies the persisted row for logging.
type Message struct{ ID, Recipient, Subject, BodyText, BodyHTML string }

// Stats counts messages sent, queued for retry, and marked failed.
type Stats struct{ Sent, Retried, Failed int }

func backoff(attempts int) time.Duration {
	seconds := [...]int{30, 120, 600, 1800, 3600}
	if attempts < 1 {
		attempts = 1
	}
	if attempts > len(seconds) {
		attempts = len(seconds)
	}
	return time.Duration(seconds[attempts-1]) * time.Second
}

// Process drains at most limit due rows, ordered by due time then ID. A zero
// now uses UTC wall time. Every row holds its lock through SMTP and commits
// independently; competing workers skip locked rows. A send accepted by SMTP
// followed by a process/commit failure can still be delivered again.
// Missing SMTP configuration returns zero stats without touching the database.
func Process(ctx context.Context, pool *pgxpool.Pool, cfg Config, now time.Time, limit int) (Stats, error) {
	stats := Stats{}
	if !cfg.Configured() {
		return stats, nil
	}
	if err := cfg.validate(); err != nil {
		return stats, err
	}
	if limit < 0 {
		return stats, errors.New("limit must not be negative")
	}
	if now.IsZero() {
		now = time.Now().UTC()
	}
	for i := 0; i < limit; i++ {
		outcome, found, err := processOne(ctx, pool, cfg, now)
		if err != nil {
			return stats, err
		}
		if !found {
			break
		}
		switch outcome {
		case "sent":
			stats.Sent++
		case "retried":
			stats.Retried++
		case "failed":
			stats.Failed++
		}
	}
	return stats, nil
}
func processOne(ctx context.Context, pool *pgxpool.Pool, cfg Config, now time.Time) (string, bool, error) {
	tx, err := pool.Begin(ctx)
	if err != nil {
		return "", false, err
	}
	// Rollback must release a lock even if the request context was canceled.
	defer func() {
		cleanup, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()
	var m Message
	var attempts int
	err = tx.QueryRow(ctx, `SELECT id::text,recipient,subject,body_text,body_html,attempts FROM email_outbox
 WHERE status='pending' AND next_attempt_at IS NOT NULL AND next_attempt_at<=$1
 ORDER BY next_attempt_at,id LIMIT 1 FOR UPDATE SKIP LOCKED`, now).Scan(&m.ID, &m.Recipient, &m.Subject, &m.BodyText, &m.BodyHTML, &attempts)
	if errors.Is(err, pgx.ErrNoRows) {
		return "", false, nil
	}
	if err != nil {
		return "", false, err
	}
	sendErr := Send(ctx, cfg, m)
	if err := ctx.Err(); err != nil {
		return "", true, err
	}
	attempts++
	outcome := "sent"
	status := "sent"
	var lastError *string
	var next, sent *time.Time
	if sendErr != nil {
		text := []rune(fmt.Sprintf("%T: %v", sendErr, sendErr))
		if len(text) > 2000 {
			text = text[:2000]
		}
		value := string(text)
		lastError = &value
		if attempts >= MaxAttempts {
			outcome = "failed"
			status = "failed"
		} else {
			outcome = "retried"
			status = "pending"
			due := now.Add(backoff(attempts))
			next = &due
		}
	} else {
		sent = &now
	}
	_, err = tx.Exec(ctx, `UPDATE email_outbox SET attempts=$2,status=$3::text,last_error=$4,next_attempt_at=$5,sent_at=CASE WHEN $3::text='sent' THEN $6 ELSE sent_at END,updated_at=now() WHERE id=$1::uuid`, m.ID, attempts, status, lastError, next, sent)
	if err != nil {
		return "", true, err
	}
	if err = tx.Commit(ctx); err != nil {
		return "", true, err
	}
	if sendErr != nil {
		slog.WarnContext(ctx, "email outbox delivery failed", "id", m.ID, "attempts", attempts, "outcome", outcome, "error", *lastError)
	}
	return outcome, true, nil
}

// Run polls batches of 50 until ctx is canceled. An unconfigured worker idles
// without opening a database connection. Cancellation stops both idle waits
// and active SMTP I/O. Tick errors are logged and retried within five seconds.
func Run(ctx context.Context, pool *pgxpool.Pool, cfg Config, poll time.Duration) error {
	if poll <= 0 {
		return errors.New("poll interval must be positive")
	}
	if cfg.Configured() {
		if err := cfg.validate(); err != nil {
			return err
		}
	}
	for {
		if ctx.Err() != nil {
			return nil
		}
		_, err := Process(ctx, pool, cfg, time.Time{}, 50)
		if ctx.Err() != nil {
			return nil
		}
		delay := poll
		if err != nil {
			slog.ErrorContext(ctx, "email outbox tick failed", "error", err)
			if delay > 5*time.Second {
				delay = 5 * time.Second
			}
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return nil
		case <-timer.C:
		}
	}
}
