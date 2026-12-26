package store

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strings"

	"github.com/jackc/pgx/v5"
)

// P06 organization ownership backfill.
//
// The backfill only writes what the operator states explicitly: record kind,
// record id, target organization and the organization the record is expected
// to carry today. Ownership is never derived from email domain, team,
// portfolio or any other implicit signal, and a missing organization is never
// defaulted. Every request is a dry-run preview unless the caller sets
// apply=true together with the digest of the preview it confirms, and the
// apply itself runs in one transaction that locks each row, re-checks the
// original value and writes the audit rows alongside the updates.

const (
	// OrgBackfillKindUser addresses one row in users.
	OrgBackfillKindUser = "user"
	// OrgBackfillKindProject addresses one row in projects.
	OrgBackfillKindProject = "project"
	// OrgBackfillMaxItems bounds a single preview or apply request.
	OrgBackfillMaxItems = 500
)

// OrgBackfill actions reported per item.
const (
	OrgBackfillActionAssign    = "assign"
	OrgBackfillActionReassign  = "reassign"
	OrgBackfillActionUnchanged = "unchanged"
	OrgBackfillActionConflict  = "conflict"
)

// OrgBackfill conflict codes reported per item.
const (
	OrgBackfillConflictOriginalValue = "original_value_mismatch"
	OrgBackfillConflictNotFound      = "record_not_found"
	OrgBackfillConflictOrgNotFound   = "organization_not_found"
)

// orgBackfillJSON renders an audit changes payload.
func orgBackfillJSON(value map[string]any) (string, error) {
	raw, err := json.Marshal(value)
	if err != nil {
		return "", err
	}
	return string(raw), nil
}

// orgBackfillText turns an empty audit detail into NULL.
func orgBackfillText(value string) any {
	if strings.TrimSpace(value) == "" {
		return nil
	}
	return value
}

var orgBackfillUUID = regexp.MustCompile("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

// OrgBackfillItem is one explicit record-to-organization mapping. A nil
// ExpectedOrganizationID states the record is currently unassigned; a non-nil
// value states the exact organization it must still carry. Any difference is
// reported as a conflict instead of being overwritten.
type OrgBackfillItem struct {
	Kind                   string  `json:"kind"`
	ID                     string  `json:"id"`
	OrganizationID         string  `json:"organization_id"`
	ExpectedOrganizationID *string `json:"expected_organization_id"`
}

// OrgBackfillRequest is either a preview (Apply=false, the default) or an
// apply that echoes the digest of the preview the operator confirmed.
type OrgBackfillRequest struct {
	Apply             bool              `json:"apply"`
	Confirm           string            `json:"confirm"`
	AcknowledgeStrict bool              `json:"acknowledge_strict"`
	Items             []OrgBackfillItem `json:"items"`
}

// OrgBackfillActor identifies the platform administrator whose audit rows the
// apply writes.
type OrgBackfillActor struct {
	UserID    string
	IPAddress string
	UserAgent string
}

// OrgBackfillOutcome is the verdict for one requested mapping.
type OrgBackfillOutcome struct {
	Kind                  string  `json:"kind"`
	ID                    string  `json:"id"`
	OrganizationID        string  `json:"organization_id"`
	CurrentOrganizationID *string `json:"current_organization_id"`
	Action                string  `json:"action"`
	Conflict              string  `json:"conflict,omitempty"`
}

// OrgBackfillResult is the preview or apply report. DryRun is true for every
// preview, Digest identifies the mapping set the preview described, and
// StrictOrganizations lists target organizations in strict isolation mode that
// an apply must acknowledge explicitly.
type OrgBackfillResult struct {
	DryRun              bool                 `json:"dry_run"`
	Digest              string               `json:"digest"`
	Counts              map[string]int       `json:"counts"`
	StrictOrganizations []string             `json:"strict_organizations"`
	Items               []OrgBackfillOutcome `json:"items"`
	Applied             int                  `json:"applied"`
}

// OrgBackfillConflictError carries the full per-item report of a refused apply.
// The transaction was rolled back, so nothing was written.
type OrgBackfillConflictError struct {
	Result OrgBackfillResult
}

// Error implements the error interface with the conflict count.
func (e OrgBackfillConflictError) Error() string {
	return fmt.Sprintf("组织归属回填存在 %d 项冲突，未写入任何记录", e.Result.Counts[OrgBackfillActionConflict])
}

// normalizeOrgBackfillItems trims and lowercases every mapping and rejects
// anything the store could otherwise have to guess: an unknown kind, a
// malformed id, a missing organization, or two targets for the same record.
func normalizeOrgBackfillItems(items []OrgBackfillItem) ([]OrgBackfillItem, error) {
	if len(items) == 0 {
		return nil, RuleError{Status: 422, Detail: "items 不能为空：必须显式给出 kind、id、organization_id 映射"}
	}
	if len(items) > OrgBackfillMaxItems {
		return nil, RuleError{Status: 422, Detail: fmt.Sprintf("单次最多 %d 条映射", OrgBackfillMaxItems)}
	}
	seen := map[string]string{}
	out := make([]OrgBackfillItem, 0, len(items))
	for index, raw := range items {
		item := OrgBackfillItem{
			Kind:           strings.ToLower(strings.TrimSpace(raw.Kind)),
			ID:             strings.ToLower(strings.TrimSpace(raw.ID)),
			OrganizationID: strings.ToLower(strings.TrimSpace(raw.OrganizationID)),
		}
		if item.Kind != OrgBackfillKindUser && item.Kind != OrgBackfillKindProject {
			return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d].kind 必须为 user 或 project", index)}
		}
		if !orgBackfillUUID.MatchString(item.ID) {
			return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d].id 必须为有效 UUID", index)}
		}
		if item.OrganizationID == "" {
			return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d].organization_id 必填：不允许隐式推断归属", index)}
		}
		if !orgBackfillUUID.MatchString(item.OrganizationID) {
			return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d].organization_id 必须为有效 UUID", index)}
		}
		if raw.ExpectedOrganizationID != nil {
			expected := strings.ToLower(strings.TrimSpace(*raw.ExpectedOrganizationID))
			if expected == "" {
				// An explicit empty original value means "currently unassigned".
				item.ExpectedOrganizationID = nil
			} else if !orgBackfillUUID.MatchString(expected) {
				return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d].expected_organization_id 必须为有效 UUID 或留空", index)}
			} else {
				item.ExpectedOrganizationID = &expected
			}
		}
		key := item.Kind + ":" + item.ID
		if previous, duplicate := seen[key]; duplicate && previous != item.OrganizationID {
			return nil, RuleError{Status: 422, Detail: fmt.Sprintf("items[%d] 与前面条目指向同一记录但目标组织不同", index)}
		}
		seen[key] = item.OrganizationID
		out = append(out, item)
	}
	return out, nil
}

// orgBackfillDigest fingerprints the mapping set an operator previewed. It
// covers every field the operator controls, so any edit invalidates a digest
// issued by an earlier preview.
func orgBackfillDigest(items []OrgBackfillItem, acknowledgeStrict bool) string {
	lines := make([]string, 0, len(items))
	for _, item := range items {
		expected := "-"
		if item.ExpectedOrganizationID != nil {
			expected = *item.ExpectedOrganizationID
		}
		lines = append(lines, strings.Join([]string{item.Kind, item.ID, item.OrganizationID, expected}, "|"))
	}
	sort.Strings(lines)
	acknowledge := "strict=0"
	if acknowledgeStrict {
		acknowledge = "strict=1"
	}
	sum := sha256.Sum256([]byte(acknowledge + "\n" + strings.Join(lines, "\n")))
	return hex.EncodeToString(sum[:])
}

// orgBackfillRow reads the current organization of one record, optionally
// locking the row for the surrounding transaction.
func orgBackfillCurrentOrg(ctx context.Context, q Querier, kind, id string, lock bool) (*string, error) {
	table := "users"
	if kind == OrgBackfillKindProject {
		table = "projects"
	}
	query := "SELECT organization_id::text FROM " + table + " WHERE id=$1::uuid"
	if lock {
		query += " FOR UPDATE"
	}
	var current *string
	err := q.QueryRow(ctx, query, id).Scan(&current)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	return current, err
}

// planOrgBackfill evaluates every mapping without writing anything: it loads
// the isolation mode of each target organization and compares the record's
// current organization against the expected original value.
func planOrgBackfill(ctx context.Context, q Querier, items []OrgBackfillItem, lock bool) ([]OrgBackfillOutcome, []string, error) {
	modes := map[string]string{}
	strict := []string{}
	for _, item := range items {
		if _, known := modes[item.OrganizationID]; known {
			continue
		}
		var mode string
		err := q.QueryRow(ctx, "SELECT isolation_mode FROM organizations WHERE id=$1::uuid", item.OrganizationID).Scan(&mode)
		if errors.Is(err, pgx.ErrNoRows) {
			modes[item.OrganizationID] = ""
			continue
		}
		if err != nil {
			return nil, nil, err
		}
		modes[item.OrganizationID] = mode
		if mode == IsolationStrict {
			strict = append(strict, item.OrganizationID)
		}
	}
	sort.Strings(strict)

	outcomes := make([]OrgBackfillOutcome, 0, len(items))
	for _, item := range items {
		outcome := OrgBackfillOutcome{Kind: item.Kind, ID: item.ID, OrganizationID: item.OrganizationID}
		if modes[item.OrganizationID] == "" {
			outcome.Action = OrgBackfillActionConflict
			outcome.Conflict = OrgBackfillConflictOrgNotFound
			outcomes = append(outcomes, outcome)
			continue
		}
		current, err := orgBackfillCurrentOrg(ctx, q, item.Kind, item.ID, lock)
		if errors.Is(err, ErrNotFound) {
			outcome.Action = OrgBackfillActionConflict
			outcome.Conflict = OrgBackfillConflictNotFound
			outcomes = append(outcomes, outcome)
			continue
		}
		if err != nil {
			return nil, nil, err
		}
		outcome.CurrentOrganizationID = current
		// A record already owned by the target organization is a no-op, which
		// keeps a repeated apply idempotent instead of turning it into a
		// conflict against the original-value guard.
		if current != nil && *current == item.OrganizationID {
			outcome.Action = OrgBackfillActionUnchanged
			outcomes = append(outcomes, outcome)
			continue
		}
		if !orgBackfillSameOrg(current, item.ExpectedOrganizationID) {
			outcome.Action = OrgBackfillActionConflict
			outcome.Conflict = OrgBackfillConflictOriginalValue
			outcomes = append(outcomes, outcome)
			continue
		}
		if current == nil {
			outcome.Action = OrgBackfillActionAssign
		} else {
			outcome.Action = OrgBackfillActionReassign
		}
		outcomes = append(outcomes, outcome)
	}
	return outcomes, strict, nil
}

// orgBackfillSameOrg compares two optional organization ids.
func orgBackfillSameOrg(current, expected *string) bool {
	if current == nil || expected == nil {
		return current == nil && expected == nil
	}
	return *current == *expected
}

// orgBackfillCounts tallies the outcome actions.
func orgBackfillCounts(outcomes []OrgBackfillOutcome) map[string]int {
	counts := map[string]int{
		OrgBackfillActionAssign:    0,
		OrgBackfillActionReassign:  0,
		OrgBackfillActionUnchanged: 0,
		OrgBackfillActionConflict:  0,
	}
	for _, outcome := range outcomes {
		counts[outcome.Action]++
	}
	return counts
}

// BackfillOrganizationOwnership previews (the default) or applies an explicit
// set of organization ownership mappings.
//
// Preview returns per-item verdicts and the digest that an apply must echo.
// Apply re-runs the plan under row locks inside one transaction, refuses with
// OrgBackfillConflictError when any item conflicts (nothing written), refuses a
// strict-mode target the caller did not acknowledge, and otherwise updates the
// records and inserts their audit rows in the same transaction. Applying an
// already-applied mapping is a no-op: the item reports unchanged and no audit
// row is added, so repeated applies are idempotent.
func (s *Store) BackfillOrganizationOwnership(ctx context.Context, actor OrgBackfillActor, req OrgBackfillRequest) (OrgBackfillResult, error) {
	items, err := normalizeOrgBackfillItems(req.Items)
	if err != nil {
		return OrgBackfillResult{}, err
	}
	digest := orgBackfillDigest(items, req.AcknowledgeStrict)
	result := OrgBackfillResult{DryRun: !req.Apply, Digest: digest, StrictOrganizations: []string{}}

	if !req.Apply {
		outcomes, strict, err := planOrgBackfill(ctx, s.pool, items, false)
		if err != nil {
			return OrgBackfillResult{}, err
		}
		result.Items = outcomes
		result.Counts = orgBackfillCounts(outcomes)
		result.StrictOrganizations = strict
		return result, nil
	}
	if strings.TrimSpace(req.Confirm) == "" {
		return OrgBackfillResult{}, RuleError{Status: 422, Detail: "apply=true 必须回传 dry run 预览返回的 confirm 摘要"}
	}
	if strings.TrimSpace(req.Confirm) != digest {
		return OrgBackfillResult{}, RuleError{Status: 422, Detail: "confirm 摘要与本次映射不匹配，请重新 dry run 预览后确认"}
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return OrgBackfillResult{}, err
	}
	defer tx.Rollback(ctx)

	outcomes, strict, err := planOrgBackfill(ctx, tx, items, true)
	if err != nil {
		return OrgBackfillResult{}, err
	}
	result.Items = outcomes
	result.Counts = orgBackfillCounts(outcomes)
	result.StrictOrganizations = strict
	if len(strict) > 0 && !req.AcknowledgeStrict {
		return OrgBackfillResult{}, RuleError{Status: 422, Detail: "目标组织处于 strict 隔离模式，需显式 acknowledge_strict=true 后再回填：" + strings.Join(strict, ",")}
	}
	if result.Counts[OrgBackfillActionConflict] > 0 {
		return result, OrgBackfillConflictError{Result: result}
	}

	applied := 0
	for index, item := range items {
		outcome := outcomes[index]
		if outcome.Action != OrgBackfillActionAssign && outcome.Action != OrgBackfillActionReassign {
			continue
		}
		if err := applyOrgBackfillItem(ctx, tx, actor, item, outcome, digest); err != nil {
			return OrgBackfillResult{}, err
		}
		applied++
	}
	if applied > 0 {
		summary, err := orgBackfillJSON(map[string]any{
			"digest": digest, "applied": applied, "counts": result.Counts,
		})
		if err != nil {
			return OrgBackfillResult{}, err
		}
		if _, err := tx.Exec(ctx, `INSERT INTO audit_logs
			(id, user_id, action, entity_type, entity_id, changes, ip_address, user_agent, actor_type, created_at)
			VALUES (gen_random_uuid(), $1::uuid, 'organization.backfill', 'organization_backfill', NULL, $2, $3, $4, 'human', now())`,
			actor.UserID, summary, orgBackfillText(actor.IPAddress), orgBackfillText(actor.UserAgent)); err != nil {
			return OrgBackfillResult{}, err
		}
	}
	if err := tx.Commit(ctx); err != nil {
		return OrgBackfillResult{}, err
	}
	result.Applied = applied
	return result, nil
}

// applyOrgBackfillItem writes one organization assignment and its audit row
// inside the caller's transaction.
func applyOrgBackfillItem(ctx context.Context, tx pgx.Tx, actor OrgBackfillActor, item OrgBackfillItem, outcome OrgBackfillOutcome, digest string) error {
	if item.Kind == OrgBackfillKindProject {
		if _, err := tx.Exec(ctx, "UPDATE projects SET organization_id=$2::uuid, updated_at=now() WHERE id=$1::uuid", item.ID, item.OrganizationID); err != nil {
			return err
		}
	} else {
		if _, err := tx.Exec(ctx, "UPDATE users SET organization_id=$2::uuid WHERE id=$1::uuid", item.ID, item.OrganizationID); err != nil {
			return err
		}
	}
	changes, err := orgBackfillJSON(map[string]any{
		"kind": item.Kind, "organization_id": item.OrganizationID,
		"previous_organization_id": outcome.CurrentOrganizationID,
		"action":                   outcome.Action, "digest": digest,
	})
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO audit_logs
		(id, user_id, action, entity_type, entity_id, changes, ip_address, user_agent, actor_type, created_at)
		VALUES (gen_random_uuid(), $1::uuid, 'organization.backfill', $2, $3, $4, $5, $6, 'human', now())`,
		actor.UserID, item.Kind, item.ID, changes, orgBackfillText(actor.IPAddress), orgBackfillText(actor.UserAgent))
	return err
}
