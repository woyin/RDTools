package store

import (
	"crypto/sha256"
	"encoding/hex"
	"sort"
	"strconv"
	"strings"
)

// TestCaseDecisionHash returns the SHA-256 hash of the canonical decision
// payload used to make a draft decision idempotent.
func TestCaseDecisionHash(id, decision string, feedback *string, revision *int, itemIDs []string) string {
	note := ""
	if feedback != nil {
		note = *feedback
	}
	rev := "null"
	if revision != nil {
		rev = strconv.Itoa(*revision)
	}
	selection := "null"
	if len(itemIDs) > 0 {
		ids := append([]string(nil), itemIDs...)
		sort.Strings(ids)
		quoted := []string{}
		for _, item := range ids {
			quoted = append(quoted, pythonJSONString(item))
		}
		selection = "[" + strings.Join(quoted, ", ") + "]"
	}
	canonical := `{"decision": ` + pythonJSONString(decision) + `, "draft_id": ` + pythonJSONString(id) + `, "expected_revision": ` + rev + `, "feedback": ` + pythonJSONString(note) + `, "item_ids": ` + selection + `}`
	sum := sha256.Sum256([]byte(canonical))
	return hex.EncodeToString(sum[:])
}
