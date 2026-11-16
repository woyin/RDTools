package api

import "testing"

func TestNormalizeEmail(t *testing.T) {
	cases := []struct {
		raw    string
		want   string
		accept bool
	}{
		{"user@example.com", "user@example.com", true},
		{"  User.Name+tag@Sub.Example.COM  ", "User.Name+tag@sub.example.com", true},
		{"USER@EXAMPLE.COM", "USER@example.com", true},
		{"a@b.c", "a@b.c", true},
		{"uüser@example.com", "uüser@example.com", true},
		{"user@例子.测试", "user@例子.测试", true},
		{"dot..dot@example.com", "", false},
		{".user@example.com", "", false},
		{"user.@example.com", "", false},
		{"user name@example.com", "", false},
		{"user@localhost", "", false},
		{"user@example", "", false},
		{"user@example.com.", "", false},
		{"user@-example.com", "", false},
		{"user@exa_mple.com", "", false},
		{"user@example.test", "", false},
		{"user@example.invalid", "", false},
		{"user@example.co1", "", false},
		{"user@1.2.3.4", "", false},
		{"user@[127.0.0.1]", "", false},
		{"user@", "", false},
		{"@example.com", "", false},
		{"no-at-sign", "", false},
	}
	for _, test := range cases {
		got, ok := normalizeEmail(test.raw)
		if ok != test.accept {
			t.Fatalf("%q: accept = %v, want %v", test.raw, ok, test.accept)
		}
		if ok && got != test.want {
			t.Fatalf("%q: normalized = %q, want %q", test.raw, got, test.want)
		}
	}
}
