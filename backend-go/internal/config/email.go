package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
)

// EmailSettings keeps Python EmailConfig's names and defaults.
type EmailSettings struct {
	SMTPHost     string
	SMTPPort     int
	SMTPTLS      bool
	SMTPUsername string
	SMTPPassword string
	SMTPFrom     string
	AppBaseURL   string
}

func loadEmail() (EmailSettings, error) {
	cfg := EmailSettings{SMTPHost: os.Getenv("RDTOOLS_EMAIL__SMTP_HOST"), SMTPPort: 587, SMTPTLS: true, SMTPUsername: os.Getenv("RDTOOLS_EMAIL__SMTP_USERNAME"), SMTPPassword: os.Getenv("RDTOOLS_EMAIL__SMTP_PASSWORD"), SMTPFrom: os.Getenv("RDTOOLS_EMAIL__SMTP_FROM"), AppBaseURL: "http://localhost:5173"}
	if raw, present := os.LookupEnv("RDTOOLS_EMAIL__APP_BASE_URL"); present {
		cfg.AppBaseURL = raw
	}
	if raw, present := os.LookupEnv("RDTOOLS_EMAIL__SMTP_PORT"); present {
		value, err := strconv.Atoi(raw)
		if err != nil {
			return cfg, fmt.Errorf("RDTOOLS_EMAIL__SMTP_PORT must be an integer")
		}
		cfg.SMTPPort = value
	}
	if raw, present := os.LookupEnv("RDTOOLS_EMAIL__SMTP_TLS"); present {
		switch strings.ToLower(raw) {
		case "1", "true", "t", "yes", "y", "on":
			cfg.SMTPTLS = true
		case "0", "false", "f", "no", "n", "off":
			cfg.SMTPTLS = false
		default:
			return cfg, fmt.Errorf("RDTOOLS_EMAIL__SMTP_TLS must be a boolean")
		}
	}
	return cfg, nil
}
