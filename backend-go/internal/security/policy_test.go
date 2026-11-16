package security

import (
	"strings"
	"testing"
)

func TestValidatePasswordAcceptsStrongPassword(t *testing.T) {
	if problems := ValidatePassword("Parity-S8-Passw0rd!"); len(problems) != 0 {
		t.Fatalf("expected no problems, got %v", problems)
	}
}

// The reference policy uses the ASCII classes [A-Z]/[a-z], so a password whose
// only capital letter is non-ASCII must still be rejected.
func TestValidatePasswordRejectsNonASCIIUppercase(t *testing.T) {
	problems := ValidatePassword("Äbcdefg1!")
	if len(problems) != 1 || problems[0] != "密码必须包含至少一个大写字母" {
		t.Fatalf("expected only the uppercase rule, got %v", problems)
	}
}

func TestValidatePasswordRejectsNonASCIILowercase(t *testing.T) {
	problems := ValidatePassword("ÄBCDEFG1!")
	if len(problems) != 1 || problems[0] != "密码必须包含至少一个小写字母" {
		t.Fatalf("expected only the lowercase rule, got %v", problems)
	}
}

func TestValidatePasswordReportsEveryViolationInOrder(t *testing.T) {
	problems := ValidatePassword("abc")
	want := []string{
		"密码长度不能少于 8 个字符",
		"密码必须包含至少一个大写字母",
		"密码必须包含至少一个数字",
		"密码必须包含至少一个特殊字符",
	}
	if strings.Join(problems, "|") != strings.Join(want, "|") {
		t.Fatalf("got %v, want %v", problems, want)
	}
}
