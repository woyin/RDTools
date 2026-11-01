// Package security mirrors app/core/security.py: password hashing and JWTs.
package security

import (
	"crypto/sha256"
	"strings"

	"golang.org/x/crypto/bcrypt"
)

const hashPrefix = "$rdtools$"

// HashPassword prehashes with SHA-256 so passwords longer than bcrypt's
// 72-byte limit behave the same as the Python implementation.
func HashPassword(password string) (string, error) {
	digest := sha256.Sum256([]byte(password))
	hashed, err := bcrypt.GenerateFromPassword(digest[:], bcrypt.DefaultCost)
	if err != nil {
		return "", err
	}
	return hashPrefix + string(hashed), nil
}

// VerifyPassword accepts both the current prefixed format and legacy raw
// bcrypt hashes, exactly like the Python verifier.
func VerifyPassword(password, hashed string) bool {
	if strings.HasPrefix(hashed, hashPrefix) {
		digest := sha256.Sum256([]byte(password))
		return bcrypt.CompareHashAndPassword([]byte(hashed[len(hashPrefix):]), digest[:]) == nil
	}
	return bcrypt.CompareHashAndPassword([]byte(hashed), []byte(password)) == nil
}
