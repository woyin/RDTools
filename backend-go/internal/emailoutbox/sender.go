package emailoutbox

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/base64"
	"errors"
	"fmt"
	"mime"
	"mime/multipart"
	"mime/quotedprintable"
	"net"
	"net/mail"
	"net/smtp"
	"net/textproto"
	"strconv"
	"strings"
	"time"
)

func buildMessage(cfg Config, m Message) ([]byte, string, string, error) {
	for _, value := range []string{cfg.SMTPFrom, m.Recipient, m.Subject} {
		if strings.ContainsAny(value, "\r\n") {
			return nil, "", "", errors.New("email header contains a newline")
		}
	}
	from, err := mail.ParseAddress(cfg.SMTPFrom)
	if err != nil {
		return nil, "", "", fmt.Errorf("sender address: %w", err)
	}
	to, err := mail.ParseAddress(m.Recipient)
	if err != nil {
		return nil, "", "", fmt.Errorf("recipient address: %w", err)
	}
	var body bytes.Buffer
	writer := multipart.NewWriter(&body)
	for _, part := range []struct{ kind, text string }{{"text/plain", m.BodyText}, {"text/html", m.BodyHTML}} {
		text := part.text
		if text == "" {
			if part.kind == "text/plain" {
				text = " "
			} else {
				text = "<p></p>"
			}
		}
		if !strings.HasSuffix(text, "\n") {
			text += "\n"
		}
		headers := textproto.MIMEHeader{"Content-Type": {part.kind + `; charset="utf-8"`}, "Content-Transfer-Encoding": {"quoted-printable"}}
		target, err := writer.CreatePart(headers)
		if err != nil {
			return nil, "", "", err
		}
		qp := quotedprintable.NewWriter(target)
		if _, err = qp.Write([]byte(text)); err != nil {
			return nil, "", "", err
		}
		if err = qp.Close(); err != nil {
			return nil, "", "", err
		}
	}
	if err = writer.Close(); err != nil {
		return nil, "", "", err
	}
	var result bytes.Buffer
	fmt.Fprintf(&result, "From: %s\r\nTo: %s\r\nSubject: %s\r\nMIME-Version: 1.0\r\nContent-Type: multipart/alternative; boundary=%q\r\n\r\n", (&mail.Address{Name: "RDTools", Address: from.Address}).String(), to.String(), mime.QEncoding.Encode("utf-8", m.Subject), writer.Boundary())
	result.Write(body.Bytes())
	return result.Bytes(), from.Address, to.Address, nil
}

// Send performs one SMTP attempt. SMTPTLS requires STARTTLS (no downgrade),
// SMTPImplicitTLS encrypts from connect, and both false uses ordinary SMTP.
// A zero Timeout uses Python's ten-second default; the timeout bounds the
// entire attempt, including greeting, authentication, DATA and QUIT.
func Send(ctx context.Context, cfg Config, m Message) error {
	if !cfg.Configured() {
		return errors.New("SMTP is not configured")
	}
	if err := cfg.validate(); err != nil {
		return err
	}
	data, from, to, err := buildMessage(cfg, m)
	if err != nil {
		return err
	}
	timeout := cfg.Timeout
	if timeout == 0 {
		timeout = 10 * time.Second
	}
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	host := strings.TrimSpace(cfg.SMTPHost)
	conn, err := (&net.Dialer{}).DialContext(ctx, "tcp", net.JoinHostPort(host, strconv.Itoa(cfg.SMTPPort)))
	if err != nil {
		return err
	}
	defer conn.Close()
	stop := context.AfterFunc(ctx, func() { _ = conn.Close() })
	defer stop()
	deadline, _ := ctx.Deadline()
	if err = conn.SetDeadline(deadline); err != nil {
		return err
	}
	tlsCfg := smtpTLSConfig(cfg, host)
	var smtpConn net.Conn = conn
	if cfg.SMTPImplicitTLS {
		secure := tls.Client(conn, tlsCfg)
		if err = secure.HandshakeContext(ctx); err != nil {
			return err
		}
		smtpConn = secure
	}
	client, err := smtp.NewClient(smtpConn, host)
	if err != nil {
		return err
	}
	defer client.Close()
	if cfg.SMTPTLS {
		if err = client.StartTLS(tlsCfg); err != nil {
			return err
		}
	}
	if cfg.SMTPUsername != "" || cfg.SMTPPassword != "" {
		ok, mechanisms := client.Extension("AUTH")
		if !ok {
			return errors.New("SMTP server does not advertise AUTH")
		}
		if err = login(client, cfg, mechanisms); err != nil {
			return err
		}
	}
	for _, r := range from + to {
		if r > 127 {
			if ok, _ := client.Extension("SMTPUTF8"); !ok {
				return errors.New("international envelope address requires SMTPUTF8")
			}
			break
		}
	}
	if err = client.Mail(from); err != nil {
		return err
	}
	if err = client.Rcpt(to); err != nil {
		return err
	}
	stream, err := client.Data()
	if err != nil {
		return err
	}
	if _, err = stream.Write(data); err != nil {
		return err
	}
	if err = stream.Close(); err != nil {
		return err
	}
	return client.Quit()
}

type passwordAuth struct {
	mechanism, username, password string
	step                          int
}

// Start begins the selected SMTP authentication exchange and resets the challenge state.
func (a *passwordAuth) Start(_ *smtp.ServerInfo) (string, []byte, error) {
	a.step = 0
	if a.mechanism == "PLAIN" {
		return "PLAIN", []byte("\x00" + a.username + "\x00" + a.password), nil
	}
	return "LOGIN", []byte(a.username), nil
}

// Next answers an SMTP authentication challenge when the server requests another step.
func (a *passwordAuth) Next(challenge []byte, more bool) ([]byte, error) {
	if !more {
		return nil, nil
	}
	a.step++
	if a.mechanism == "PLAIN" {
		if a.step == 1 {
			return []byte("\x00" + a.username + "\x00" + a.password), nil
		}
		return nil, errors.New("unexpected PLAIN authentication challenge")
	}
	if a.step == 1 && strings.Contains(strings.ToLower(string(challenge)), "username") {
		return []byte(a.username), nil
	}
	if a.step <= 2 {
		return []byte(a.password), nil
	}
	return nil, errors.New("unexpected LOGIN authentication challenge")
}

// login preserves smtplib's CRAM-MD5, PLAIN, LOGIN preference and tries the
// next advertised mechanism after an authentication rejection. Client.Auth
// closes on the first rejection, so AUTH alone uses its exported Text stream.
func login(client *smtp.Client, cfg Config, mechanisms string) error {
	offered := " " + strings.Join(strings.Fields(strings.ToUpper(mechanisms)), " ") + " "
	var last error = errors.New("SMTP server has no supported authentication mechanism")
	for _, mechanism := range []string{"CRAM-MD5", "PLAIN", "LOGIN"} {
		if !strings.Contains(offered, " "+mechanism+" ") {
			continue
		}
		var auth smtp.Auth = &passwordAuth{mechanism: mechanism, username: cfg.SMTPUsername, password: cfg.SMTPPassword}
		if mechanism == "CRAM-MD5" {
			auth = smtp.CRAMMD5Auth(cfg.SMTPUsername, cfg.SMTPPassword)
		}
		err := authenticate(client, auth)
		if err == nil {
			return nil
		}
		var rejected *textproto.Error
		if !errors.As(err, &rejected) {
			return err
		}
		last = err
	}
	return last
}
func authenticate(client *smtp.Client, auth smtp.Auth) error {
	mechanism, response, err := auth.Start(nil)
	if err != nil {
		return err
	}
	command := strings.TrimSpace("AUTH " + mechanism + " " + base64.StdEncoding.EncodeToString(response))
	for {
		id, err := client.Text.Cmd("%s", command)
		if err != nil {
			return err
		}
		client.Text.StartResponse(id)
		code, message, err := client.Text.ReadResponse(0)
		client.Text.EndResponse(id)
		if err != nil {
			return err
		}
		if code == 235 || code == 503 {
			return nil
		}
		if code != 334 {
			return &textproto.Error{Code: code, Msg: message}
		}
		challenge, err := base64.StdEncoding.DecodeString(message)
		if err != nil {
			return err
		}
		response, err = auth.Next(challenge, true)
		if err != nil {
			return err
		}
		command = base64.StdEncoding.EncodeToString(response)
	}
}

func smtpTLSConfig(cfg Config, host string) *tls.Config {
	tlsCfg := &tls.Config{ServerName: host, MinVersion: tls.VersionTLS12}
	if cfg.TLSConfig != nil {
		tlsCfg = cfg.TLSConfig.Clone()
		if tlsCfg.ServerName == "" {
			tlsCfg.ServerName = host
		}
		if tlsCfg.MinVersion == 0 {
			tlsCfg.MinVersion = tls.VersionTLS12
		}
	}
	return tlsCfg
}
