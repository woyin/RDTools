package security

import (
	"testing"
	"time"
)

func TestTOTPVector(t *testing.T) {
	code, err := TOTPCode("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", time.Unix(59, 0))
	if err != nil || code != "287082" {
		t.Fatalf("RFC6238 vector: %s %v", code, err)
	}
	if !VerifyTOTP("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", code, time.Unix(89, 0)) {
		t.Fatal("clock drift window rejected")
	}
	if VerifyTOTP("invalid!", code, time.Now()) {
		t.Fatal("invalid secret accepted")
	}
}
