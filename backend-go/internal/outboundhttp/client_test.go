package outboundhttp

import (
	"context"
	"net/netip"
	"testing"
)

func TestOutboundBoundary(t *testing.T) {
	for _, target := range []string{"file:///etc/passwd", "https://user:password@example.com", "http://localhost:1234", "http://127.0.0.1", "http://169.254.169.254", "http://[::1]"} {
		if _, err := Client(context.Background(), target); err == nil {
			t.Fatalf("unsafe target accepted: %s", target)
		}
	}
	for _, raw := range []string{"10.0.0.1", "100.64.0.1", "192.0.2.1", "198.18.0.1", "2001:db8::1", "::ffff:127.0.0.1"} {
		if PublicAddress(netip.MustParseAddr(raw)) {
			t.Fatalf("nonpublic accepted: %s", raw)
		}
	}
	for _, raw := range []string{"8.8.8.8", "2606:4700:4700::1111"} {
		if !PublicAddress(netip.MustParseAddr(raw)) {
			t.Fatalf("public rejected: %s", raw)
		}
	}
}
