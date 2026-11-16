package security

import (
	"fmt"
	"strings"
	"unicode"
	"unicode/utf8"
)

// commonPasswords is the reference policy's blacklist.
var commonPasswords = map[string]struct{}{
	"password": {}, "123456": {}, "12345678": {}, "qwerty": {}, "abc123": {},
	"monkey": {}, "master": {}, "dragon": {}, "111111": {}, "baseball": {},
	"iloveyou": {}, "trustno1": {}, "sunshine": {}, "princess": {}, "football": {},
	"shadow": {}, "superman": {}, "michael": {}, "password1": {}, "letmein": {},
}

// ValidatePassword ports app/core/password_policy.py: the same limits, classes
// and message order. An empty result means the password is acceptable.
func ValidatePassword(password string) []string {
	const (
		minLength = 8
		maxLength = 128
		specials  = "!@#$%^&*()_+-=[]{}|;':\",./<>?"
	)
	errors := []string{}
	length := utf8.RuneCountInString(password)
	if length < minLength {
		errors = append(errors, fmt.Sprintf("密码长度不能少于 %d 个字符", minLength))
	}
	if length > maxLength {
		errors = append(errors, fmt.Sprintf("密码长度不能超过 %d 个字符", maxLength))
	}
	var hasUpper, hasLower, hasDigit, hasSpecial bool
	for _, char := range password {
		// Python's policy uses [A-Z] and [a-z] (ASCII only) but \d, which
		// matches every decimal digit whatever the script.
		switch {
		case char >= 'A' && char <= 'Z':
			hasUpper = true
		case char >= 'a' && char <= 'z':
			hasLower = true
		case unicode.IsDigit(char):
			hasDigit = true
		}
		if !hasSpecial && strings.ContainsRune(specials, char) {
			hasSpecial = true
		}
	}
	if !hasUpper {
		errors = append(errors, "密码必须包含至少一个大写字母")
	}
	if !hasLower {
		errors = append(errors, "密码必须包含至少一个小写字母")
	}
	if !hasDigit {
		errors = append(errors, "密码必须包含至少一个数字")
	}
	if !hasSpecial {
		errors = append(errors, "密码必须包含至少一个特殊字符")
	}
	if _, ok := commonPasswords[strings.ToLower(password)]; ok {
		errors = append(errors, "密码过于常见，请选择更复杂的密码")
	}
	return errors
}
