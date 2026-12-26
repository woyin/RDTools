package main

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"math/big"
	"net"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"
)

// Local identity-provider fixture constants for the browser OIDC E2E test.
const (
	e2eOIDCClientID     = "e2e-oidc-client"
	e2eOIDCClientSecret = "e2e-oidc-client-secret"
	e2eOIDCEmail        = "oidc-e2e@example.test"
	e2eOIDCName         = "OIDC E2E 用户"
)

// e2eOIDCCode is one pending authorization code with the nonce and PKCE
// challenge the authorize request carried.
type e2eOIDCCode struct {
	nonce, challenge, redirectURI string
}

// e2eOIDCIdP is a minimal loopback OpenID Connect provider: it auto-approves
// authorization requests, publishes a JWKS document and returns a signed
// id_token from the token endpoint. It exists only for the E2E browser test.
type e2eOIDCIdP struct {
	server                 *http.Server
	issuer                 string
	clientID, clientSecret string
	redirectURI            string
	key                    *rsa.PrivateKey
	kid                    string
	mu                     sync.Mutex
	codes                  map[string]e2eOIDCCode
}

// e2eOIDCEnabled reports whether the local IdP fixture was requested.
func e2eOIDCEnabled() bool {
	switch strings.ToLower(strings.TrimSpace(os.Getenv("E2E_OIDC_IDP"))) {
	case "1", "true", "yes", "on":
		return true
	}
	return false
}

// startE2EOIDCIdP starts the fixture on a random loopback port.
func startE2EOIDCIdP(redirectURI string) (*e2eOIDCIdP, error) {
	key, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		return nil, err
	}
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, err
	}
	idp := &e2eOIDCIdP{
		issuer: "http://" + listener.Addr().String(), clientID: e2eOIDCClientID,
		clientSecret: e2eOIDCClientSecret, redirectURI: redirectURI, key: key,
		kid: "e2e-oidc-key", codes: map[string]e2eOIDCCode{},
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /jwks", idp.jwks)
	mux.HandleFunc("GET /authorize", idp.authorize)
	mux.HandleFunc("POST /token", idp.token)
	idp.server = &http.Server{Handler: mux, ReadHeaderTimeout: 5 * time.Second}
	go func() { _ = idp.server.Serve(listener) }()
	return idp, nil
}

// close stops the fixture server.
func (idp *e2eOIDCIdP) close() {
	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
	defer cancel()
	_ = idp.server.Shutdown(ctx)
}

// jwks publishes the signing key in JWK form.
func (idp *e2eOIDCIdP) jwks(w http.ResponseWriter, r *http.Request) {
	_ = json.NewEncoder(w).Encode(map[string]any{"keys": []map[string]any{{
		"kty": "RSA", "kid": idp.kid, "alg": "RS256", "use": "sig",
		"n": base64.RawURLEncoding.EncodeToString(idp.key.N.Bytes()),
		"e": base64.RawURLEncoding.EncodeToString(big.NewInt(int64(idp.key.E)).Bytes()),
	}}})
}

// authorize validates the authorization request and redirects straight back to
// the callback with a fresh one-time code and the original state.
func (idp *e2eOIDCIdP) authorize(w http.ResponseWriter, r *http.Request) {
	query := r.URL.Query()
	if query.Get("response_type") != "code" || query.Get("client_id") != idp.clientID ||
		query.Get("redirect_uri") != idp.redirectURI || query.Get("state") == "" ||
		query.Get("nonce") == "" || query.Get("code_challenge") == "" || query.Get("code_challenge_method") != "S256" {
		http.Error(w, "invalid authorize request", http.StatusBadRequest)
		return
	}
	code, err := randomCode()
	if err != nil {
		http.Error(w, "code generation failed", http.StatusInternalServerError)
		return
	}
	idp.mu.Lock()
	idp.codes[code] = e2eOIDCCode{nonce: query.Get("nonce"), challenge: query.Get("code_challenge"), redirectURI: query.Get("redirect_uri")}
	idp.mu.Unlock()
	target, err := url.Parse(idp.redirectURI)
	if err != nil {
		http.Error(w, "redirect misconfigured", http.StatusInternalServerError)
		return
	}
	values := target.Query()
	values.Set("code", code)
	values.Set("state", query.Get("state"))
	target.RawQuery = values.Encode()
	http.Redirect(w, r, target.String(), http.StatusFound)
}

// token validates the code and PKCE verifier and returns a signed id_token.
func (idp *e2eOIDCIdP) token(w http.ResponseWriter, r *http.Request) {
	if err := r.ParseForm(); err != nil {
		http.Error(w, "bad form", http.StatusBadRequest)
		return
	}
	code := r.PostForm.Get("code")
	if r.PostForm.Get("grant_type") != "authorization_code" || r.PostForm.Get("client_id") != idp.clientID ||
		r.PostForm.Get("client_secret") != idp.clientSecret || r.PostForm.Get("redirect_uri") != idp.redirectURI {
		http.Error(w, "invalid token request", http.StatusBadRequest)
		return
	}
	idp.mu.Lock()
	pending, ok := idp.codes[code]
	delete(idp.codes, code)
	idp.mu.Unlock()
	if !ok {
		http.Error(w, "unknown code", http.StatusBadRequest)
		return
	}
	sum := sha256.Sum256([]byte(r.PostForm.Get("code_verifier")))
	if base64.RawURLEncoding.EncodeToString(sum[:]) != pending.challenge {
		http.Error(w, "pkce mismatch", http.StatusBadRequest)
		return
	}
	now := time.Now()
	claims := map[string]any{
		"iss": idp.issuer, "aud": idp.clientID, "sub": "e2e-oidc-subject",
		"email": e2eOIDCEmail, "email_verified": true, "name": e2eOIDCName,
		"preferred_username": "oidc-e2e", "nonce": pending.nonce,
		"iat": now.Unix(), "exp": now.Add(5 * time.Minute).Unix(),
	}
	idToken, err := idp.sign(claims)
	if err != nil {
		http.Error(w, "sign failed", http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{
		"access_token": "e2e-idp-access-token", "token_type": "Bearer", "id_token": idToken,
	})
}

// sign builds a compact RS256 JWS for the given claims.
func (idp *e2eOIDCIdP) sign(claims map[string]any) (string, error) {
	headerJSON, err := json.Marshal(map[string]any{"alg": "RS256", "typ": "JWT", "kid": idp.kid})
	if err != nil {
		return "", err
	}
	payloadJSON, err := json.Marshal(claims)
	if err != nil {
		return "", err
	}
	signingInput := base64.RawURLEncoding.EncodeToString(headerJSON) + "." + base64.RawURLEncoding.EncodeToString(payloadJSON)
	digest := sha256.Sum256([]byte(signingInput))
	signature, err := rsa.SignPKCS1v15(rand.Reader, idp.key, crypto.SHA256, digest[:])
	if err != nil {
		return "", err
	}
	return signingInput + "." + base64.RawURLEncoding.EncodeToString(signature), nil
}

// randomCode returns an unpredictable authorization code.
func randomCode() (string, error) {
	buffer := make([]byte, 24)
	if _, err := rand.Read(buffer); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(buffer), nil
}
