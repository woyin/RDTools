package emailoutbox

import (
	"bufio"
	"context"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/hmac"
	"crypto/md5"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"io"
	"math/big"
	"mime"
	"mime/multipart"
	"mime/quotedprintable"
	"net"
	"net/mail"
	"net/textproto"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

type smtpOptions struct {
	mode            string
	auth            string
	rejectRecipient string
	rejectAuth      string
	rejectResponse  string
	noUTF8          bool
	stallGreeting   bool
	onData          func(string)
}
type smtpFixture struct {
	cfg      Config
	messages chan string
	count    atomic.Int32
}

func localSMTP(t *testing.T, opts smtpOptions) *smtpFixture {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "localhost"}, DNSNames: []string{"localhost"}, IPAddresses: []net.IP{net.ParseIP("127.0.0.1")}, NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(time.Hour), KeyUsage: x509.KeyUsageDigitalSignature | x509.KeyUsageCertSign, ExtKeyUsage: []x509.ExtKeyUsage{x509.ExtKeyUsageServerAuth}, IsCA: true, BasicConstraintsValid: true}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	keyDER, err := x509.MarshalPKCS8PrivateKey(key)
	if err != nil {
		t.Fatal(err)
	}
	cert, err := tls.X509KeyPair(pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: der}), pem.EncodeToMemory(&pem.Block{Type: "PRIVATE KEY", Bytes: keyDER}))
	if err != nil {
		t.Fatal(err)
	}
	roots := x509.NewCertPool()
	parsed, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	roots.AddCert(parsed)
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	host, portText, _ := net.SplitHostPort(listener.Addr().String())
	port, _ := strconv.Atoi(portText)
	fixture := &smtpFixture{cfg: Config{SMTPHost: host, SMTPPort: port, SMTPFrom: "sender@example.test", SMTPTLS: opts.mode == "starttls", SMTPImplicitTLS: opts.mode == "implicit", Timeout: 2 * time.Second, TLSConfig: &tls.Config{RootCAs: roots}}, messages: make(chan string, 100)}
	if opts.auth != "" {
		fixture.cfg.SMTPUsername = "worker"
		fixture.cfg.SMTPPassword = "test-password"
	}
	done := make(chan struct{})
	var wg sync.WaitGroup
	var mu sync.Mutex
	connections := map[net.Conn]bool{}
	wg.Add(1)
	go func() {
		defer wg.Done()
		for {
			conn, err := listener.Accept()
			if err != nil {
				return
			}
			mu.Lock()
			connections[conn] = true
			mu.Unlock()
			wg.Add(1)
			go func() {
				defer wg.Done()
				defer func() { conn.Close(); mu.Lock(); delete(connections, conn); mu.Unlock() }()
				serveSMTP(conn, fixture, opts, cert, done)
			}()
		}
	}()
	t.Cleanup(func() {
		close(done)
		listener.Close()
		mu.Lock()
		for conn := range connections {
			conn.Close()
		}
		mu.Unlock()
		wg.Wait()
	})
	return fixture
}
func serveSMTP(raw net.Conn, f *smtpFixture, opts smtpOptions, cert tls.Certificate, done <-chan struct{}) {
	if opts.stallGreeting {
		<-done
		return
	}
	var conn net.Conn = raw
	secured := opts.mode == "implicit"
	serverTLS := &tls.Config{Certificates: []tls.Certificate{cert}, MinVersion: tls.VersionTLS12}
	if secured {
		c := tls.Server(raw, serverTLS)
		if c.Handshake() != nil {
			return
		}
		conn = c
	}
	reader := textproto.NewReader(bufio.NewReader(conn))
	writer := bufio.NewWriter(conn)
	reply := func(text string) bool {
		_, err := writer.WriteString(text + "\r\n")
		if err == nil {
			err = writer.Flush()
		}
		return err == nil
	}
	if !reply("220 local test SMTP") {
		return
	}
	authenticated := opts.auth == ""
	for {
		line, err := reader.ReadLine()
		if err != nil {
			return
		}
		command, argument, _ := strings.Cut(line, " ")
		switch strings.ToUpper(command) {
		case "EHLO":
			capabilities := []string{"250-localhost", "250-8BITMIME"}
			if !opts.noUTF8 {
				capabilities = append(capabilities, "250-SMTPUTF8")
			}
			if opts.mode == "starttls" && !secured {
				capabilities = append(capabilities, "250-STARTTLS")
			}
			if opts.auth != "" {
				capabilities = append(capabilities, "250-AUTH "+opts.auth)
			}
			capabilities = append(capabilities, "250 OK")
			if !reply(strings.Join(capabilities, "\r\n")) {
				return
			}
		case "HELO":
			if !reply("250 localhost") {
				return
			}
		case "STARTTLS":
			if opts.mode != "starttls" || secured {
				if !reply("502 unavailable") {
					return
				}
				continue
			}
			if !reply("220 begin TLS") {
				return
			}
			c := tls.Server(raw, serverTLS)
			if c.Handshake() != nil {
				return
			}
			conn = c
			secured = true
			reader = textproto.NewReader(bufio.NewReader(conn))
			writer = bufio.NewWriter(conn)
		case "AUTH":
			parts := strings.Fields(argument)
			if len(parts) == 0 {
				return
			}
			mechanism := parts[0]
			initial := ""
			if len(parts) > 1 {
				initial = parts[1]
			}
			decode := func(s string) string { value, _ := base64.StdEncoding.DecodeString(s); return string(value) }
			switch mechanism {
			case "PLAIN":
				if initial == "" {
					if !reply("334 ") {
						return
					}
					initial, err = reader.ReadLine()
					if err != nil {
						return
					}
				}
				authenticated = decode(initial) == "\x00worker\x00test-password"
			case "LOGIN":
				if initial == "" {
					if !reply("334 " + base64.StdEncoding.EncodeToString([]byte("Username:"))) {
						return
					}
					initial, err = reader.ReadLine()
					if err != nil {
						return
					}
				}
				username := decode(initial)
				if !reply("334 " + base64.StdEncoding.EncodeToString([]byte("Password:"))) {
					return
				}
				password, err := reader.ReadLine()
				if err != nil {
					return
				}
				authenticated = username == "worker" && decode(password) == "test-password"
			case "CRAM-MD5":
				challenge := "<test@localhost>"
				if !reply("334 " + base64.StdEncoding.EncodeToString([]byte(challenge))) {
					return
				}
				response, err := reader.ReadLine()
				if err != nil {
					return
				}
				mac := hmac.New(md5.New, []byte("test-password"))
				mac.Write([]byte(challenge))
				authenticated = decode(response) == "worker "+hex.EncodeToString(mac.Sum(nil))
			}
			if opts.rejectAuth == mechanism {
				authenticated = false
			}
			if authenticated {
				if !reply("235 authenticated") {
					return
				}
			} else {
				if !reply("535 invalid credentials") {
					return
				}
			}
		case "MAIL":
			if !authenticated {
				if !reply("530 authenticate first") {
					return
				}
			} else if !reply("250 sender accepted") {
				return
			}
		case "RCPT":
			if opts.rejectRecipient != "" && strings.Contains(argument, opts.rejectRecipient) {
				response := opts.rejectResponse
				if response == "" {
					response = "recipient rejected"
				}
				if !reply("550 " + response) {
					return
				}
			} else if !reply("250 recipient accepted") {
				return
			}
		case "DATA":
			if !reply("354 send content") {
				return
			}
			body, err := reader.ReadDotBytes()
			if err != nil {
				return
			}
			if opts.onData != nil {
				opts.onData(string(body))
			}
			f.count.Add(1)
			select {
			case f.messages <- string(body):
			case <-done:
				return
			}
			if !reply("250 queued") {
				return
			}
		case "QUIT":
			reply("221 bye")
			return
		case "RSET":
			if !reply("250 reset") {
				return
			}
		case "*":
			if !reply("501 canceled") {
				return
			}
		default:
			if !reply("502 unsupported") {
				return
			}
		}
	}
}
func TestSendSMTPModes(t *testing.T) {
	for _, tc := range []struct{ mode, auth string }{{"plain", ""}, {"starttls", "PLAIN"}, {"implicit", "LOGIN"}, {"plain", "CRAM-MD5"}, {"plain", "LOGIN"}, {"plain", "PLAIN"}} {
		t.Run(tc.mode+"/"+tc.auth, func(t *testing.T) {
			f := localSMTP(t, smtpOptions{mode: tc.mode, auth: tc.auth})
			m := Message{Recipient: "recipient@example.test", Subject: "中文主题", BodyText: "第一行\n.dot\n最后一行", BodyHTML: "<p>中文</p>"}
			if err := Send(context.Background(), f.cfg, m); err != nil {
				t.Fatal(err)
			}
			raw := <-f.messages
			message, err := mail.ReadMessage(strings.NewReader(raw))
			if err != nil {
				t.Fatal(err)
			}
			subject, err := new(mime.WordDecoder).DecodeHeader(message.Header.Get("Subject"))
			if err != nil || subject != m.Subject {
				t.Fatalf("subject=%q error=%v", subject, err)
			}
			kind, params, err := mime.ParseMediaType(message.Header.Get("Content-Type"))
			if err != nil || kind != "multipart/alternative" {
				t.Fatalf("multipart=%s %v", kind, err)
			}
			parts := multipart.NewReader(message.Body, params["boundary"])
			for i, want := range []string{m.BodyText, m.BodyHTML} {
				part, err := parts.NextRawPart()
				if err != nil {
					t.Fatal(err)
				}
				if part.Header.Get("Content-Transfer-Encoding") != "quoted-printable" {
					t.Fatal(part.Header)
				}
				data, err := io.ReadAll(quotedprintable.NewReader(part))
				if err != nil {
					t.Fatal(err)
				}
				got := strings.ReplaceAll(string(data), "\r\n", "\n")
				if got != want+"\n" {
					t.Fatalf("part %d=%q", i, got)
				}
			}
			if _, err := parts.NextPart(); err != io.EOF {
				t.Fatalf("extra MIME part: %v", err)
			}
		})
	}
}
func TestSendFailures(t *testing.T) {
	m := Message{Recipient: "recipient@example.test", Subject: "test"}
	t.Run("no STARTTLS downgrade", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{})
		cfg := f.cfg
		cfg.SMTPTLS = true
		if err := Send(context.Background(), cfg, m); err == nil {
			t.Fatal("missing STARTTLS accepted")
		}
		if f.count.Load() != 0 {
			t.Fatal("sent without TLS")
		}
	})
	t.Run("verify TLS certificate", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{mode: "implicit"})
		cfg := f.cfg
		cfg.TLSConfig = nil
		if err := Send(context.Background(), cfg, m); err == nil {
			t.Fatal("untrusted certificate accepted")
		}
	})
	t.Run("login rejection", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{auth: "LOGIN"})
		cfg := f.cfg
		cfg.SMTPPassword = "wrong"
		if err := Send(context.Background(), cfg, m); err == nil {
			t.Fatal("bad credentials accepted")
		}
	})
	t.Run("recipient rejection", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{rejectRecipient: "recipient"})
		if err := Send(context.Background(), f.cfg, m); err == nil {
			t.Fatal("rejected recipient accepted")
		}
	})
	t.Run("timeout", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{stallGreeting: true})
		cfg := f.cfg
		cfg.Timeout = 50 * time.Millisecond
		start := time.Now()
		if err := Send(context.Background(), cfg, m); err == nil {
			t.Fatal("no timeout")
		}
		if time.Since(start) > time.Second {
			t.Fatal("timeout not enforced")
		}
	})
	t.Run("context cancellation", func(t *testing.T) {
		f := localSMTP(t, smtpOptions{stallGreeting: true})
		ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
		defer cancel()
		start := time.Now()
		if err := Send(ctx, f.cfg, m); err == nil {
			t.Fatal("no cancellation")
		}
		if time.Since(start) > time.Second {
			t.Fatal("cancellation not enforced")
		}
	})
}
func TestMessageValidationAndDefaults(t *testing.T) {
	cfg := DefaultConfig()
	if cfg.SMTPPort != 587 || !cfg.SMTPTLS || cfg.Timeout != 10*time.Second || cfg.Configured() {
		t.Fatalf("defaults=%+v", cfg)
	}
	cfg.SMTPFrom = "sender@example.test"
	cfg.SMTPHost = "smtp.test"
	for _, m := range []Message{{Recipient: "bad"}, {Recipient: "to@example.test", Subject: "test\r\nBcc:bad@example.test"}} {
		if _, _, _, err := buildMessage(cfg, m); err == nil {
			t.Fatal("invalid message accepted")
		}
	}
	data, _, _, err := buildMessage(cfg, Message{Recipient: "to@example.test"})
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(data), "<p></p>") {
		t.Fatal("missing HTML fallback")
	}
	cfg.SMTPImplicitTLS = true
	if err := cfg.validate(); err == nil {
		t.Fatal("conflicting TLS modes accepted")
	}
	cfg = DefaultConfig()
	cfg.SMTPPort = 0
	if err := cfg.validate(); err == nil {
		t.Fatal("invalid port accepted")
	}
}

func TestSMTPAuthenticationNegotiation(t *testing.T) {
	f := localSMTP(t, smtpOptions{auth: "CRAM-MD5 PLAIN LOGIN", rejectAuth: "CRAM-MD5"})
	if err := Send(context.Background(), f.cfg, Message{Recipient: "to@example.test", Subject: "auth fallback"}); err != nil {
		t.Fatal(err)
	}
	if f.count.Load() != 1 {
		t.Fatal("fallback did not send exactly one message")
	}
}
func TestSMTPUTF8(t *testing.T) {
	for _, unsupported := range []bool{false, true} {
		t.Run(strconv.FormatBool(unsupported), func(t *testing.T) {
			f := localSMTP(t, smtpOptions{noUTF8: unsupported})
			err := Send(context.Background(), f.cfg, Message{Recipient: "用户@example.test", Subject: "国际地址"})
			if unsupported {
				if err == nil || f.count.Load() != 0 {
					t.Fatalf("sent without SMTPUTF8: %v", err)
				}
			} else if err != nil || f.count.Load() != 1 {
				t.Fatalf("SMTPUTF8 send: %v", err)
			}
		})
	}
}
