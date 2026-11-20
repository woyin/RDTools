package config

import "testing"

func TestEmailSettings(t *testing.T) {
	t.Setenv("RDTOOLS_EMAIL__SMTP_HOST", "localhost")
	t.Setenv("RDTOOLS_EMAIL__SMTP_PORT", "2525")
	t.Setenv("RDTOOLS_EMAIL__SMTP_TLS", "off")
	t.Setenv("RDTOOLS_EMAIL__APP_BASE_URL", "")
	cfg, err := loadEmail()
	if err != nil {
		t.Fatal(err)
	}
	if cfg.SMTPHost != "localhost" || cfg.SMTPPort != 2525 || cfg.SMTPTLS || cfg.AppBaseURL != "" {
		t.Fatalf("settings: host=%q port=%d tls=%v url=%q", cfg.SMTPHost, cfg.SMTPPort, cfg.SMTPTLS, cfg.AppBaseURL)
	}
	t.Setenv("RDTOOLS_EMAIL__SMTP_PORT", "invalid")
	if _, err := loadEmail(); err == nil {
		t.Fatal("invalid port must fail configuration")
	}
	t.Setenv("RDTOOLS_EMAIL__SMTP_PORT", "587")
	t.Setenv("RDTOOLS_EMAIL__SMTP_TLS", "invalid")
	if _, err := loadEmail(); err == nil {
		t.Fatal("invalid TLS boolean must fail configuration")
	}
}
