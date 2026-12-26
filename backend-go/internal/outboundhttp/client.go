// Package outboundhttp enforces the configured outbound HTTP network boundary.
package outboundhttp

import (
	"context"
	"crypto/tls"
	"fmt"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"strings"
	"time"
)

// Client validates every resolved address and dials only those approved
// addresses. It never follows redirects or uses environment HTTP proxies.
func Client(ctx context.Context, target string) (*http.Client, error) {
	parsed, err := url.Parse(target)
	if err != nil || parsed.Hostname() == "" || (parsed.Scheme != "http" && parsed.Scheme != "https") {
		return nil, fmt.Errorf("出站 URL 必须使用 http 或 https")
	}
	if parsed.User != nil {
		return nil, fmt.Errorf("出站 URL 不允许包含用户凭据")
	}
	host := strings.TrimRight(strings.ToLower(parsed.Hostname()), ".")
	if host == "localhost" || strings.HasSuffix(host, ".localhost") {
		return nil, fmt.Errorf("出站 URL 不允许指向本地或私有网络")
	}
	addresses, err := net.DefaultResolver.LookupNetIP(ctx, "ip", host)
	if err != nil || len(addresses) == 0 {
		return nil, fmt.Errorf("出站 URL 域名无法解析")
	}
	for _, address := range addresses {
		if !PublicAddress(address) {
			return nil, fmt.Errorf("出站 URL 不允许指向本地或私有网络")
		}
	}
	port := parsed.Port()
	if port == "" {
		port = "80"
		if parsed.Scheme == "https" {
			port = "443"
		}
	}
	transport := &http.Transport{TLSClientConfig: &tls.Config{ServerName: host, MinVersion: tls.VersionTLS12}}
	transport.DialContext = func(dialCtx context.Context, network, requested string) (net.Conn, error) {
		requestedHost, requestedPort, err := net.SplitHostPort(requested)
		if err != nil || strings.TrimRight(strings.ToLower(requestedHost), ".") != host || requestedPort != port {
			return nil, fmt.Errorf("出站目标与已校验 URL 不一致")
		}
		var last error
		for _, address := range addresses {
			conn, err := (&net.Dialer{Timeout: 10 * time.Second}).DialContext(dialCtx, network, net.JoinHostPort(address.String(), port))
			if err == nil {
				return conn, nil
			}
			last = err
		}
		return nil, last
	}
	return &http.Client{Timeout: 10 * time.Second, Transport: transport, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}, nil
}

// LoopbackClient returns a no-redirect HTTP client that may dial loopback
// hosts. It exists only for local test identity providers behind an explicit
// test switch; production code must keep using Client and its public-address
// boundary.
func LoopbackClient(timeout time.Duration) *http.Client {
	return &http.Client{
		Timeout: timeout,
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
}

// PublicAddress excludes local/private/shared/documentation/metadata ranges.
func PublicAddress(address netip.Addr) bool {
	a := address.Unmap()
	if !a.IsGlobalUnicast() || a.IsPrivate() || a.IsLoopback() || a.IsLinkLocalUnicast() || a.IsUnspecified() {
		return false
	}
	for _, prefix := range nonPublic {
		if prefix.Contains(a) {
			return false
		}
	}
	return true
}

var nonPublic = []netip.Prefix{netip.MustParsePrefix("0.0.0.0/8"), netip.MustParsePrefix("100.64.0.0/10"), netip.MustParsePrefix("192.0.0.0/24"), netip.MustParsePrefix("192.0.2.0/24"), netip.MustParsePrefix("198.18.0.0/15"), netip.MustParsePrefix("198.51.100.0/24"), netip.MustParsePrefix("203.0.113.0/24"), netip.MustParsePrefix("240.0.0.0/4"), netip.MustParsePrefix("2001:db8::/32"), netip.MustParsePrefix("2001::/23"), netip.MustParsePrefix("64:ff9b:1::/48"), netip.MustParsePrefix("100::/64"), netip.MustParsePrefix("2002::/16")}
