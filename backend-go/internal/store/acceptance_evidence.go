package store

// F3 (§4.3): human acceptance evidence.
//
// Mirrors backend/app/work_items/acceptance_evidence.py: the same four kinds,
// the same field matrix, the same canonical fingerprint, the same frozen
// three-state conclusion. Executable specs are deliberately not ported.

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

// AcceptanceEvidenceKinds fixes the kind order used by lists and summaries.
var AcceptanceEvidenceKinds = []string{"pull_request", "commit", "test_result", "human_conclusion"}

// AcceptanceKindLimit is the per-kind, per-item cap (§4.3).
const AcceptanceKindLimit = 50

// Evidence validation messages, identical to the Python service.
const (
	EvidenceFieldMismatch    = "字段与证据类型不匹配"
	EvidenceBlankField       = "字段不能为空白"
	EvidenceMissingField     = "缺少该证据类型的必填字段"
	EvidenceInvalidURL       = "链接必须是 http(s) 地址"
	EvidenceInvalidSHA       = "提交 SHA 必须是 7-40 位小写十六进制"
	EvidenceKindLimit        = "该类验收证据已达上限"
	EvidenceRevisionStale    = "事项已更新，请刷新后确认当前版本"
	EvidenceHumanOnly        = "自动化身份不能提交人工验收证据"
	EvidencePermissionDenied = "当前角色没有执行该操作的权限"
	EvidenceProjectMissing   = "事项没有所属项目，不能保存验收证据"
	EvidenceDeleteDenied     = "只有作者或项目管理员可以删除该证据"
	EvidenceDeleteHumanOnly  = "自动化身份不能删除人工验收证据"
	EvidenceNotFound         = "验收证据不存在"
)

var (
	evidenceSHAPattern = regexp.MustCompile(`^[0-9a-f]{7,40}$`)
	evidenceURLPattern = regexp.MustCompile(`^https?://[^\s]+$`)
)

// evidenceFields lists each kind's accepted fields and the subset it requires.
var (
	evidenceAllowedFields = map[string][]string{
		"pull_request":     {"url", "title"},
		"commit":           {"sha"},
		"test_result":      {"url", "test_name", "test_status"},
		"human_conclusion": {"verdict", "note"},
	}
	evidenceRequiredFields = map[string][]string{
		"pull_request":     {"url"},
		"commit":           {"sha"},
		"test_result":      {"test_name", "test_status"},
		"human_conclusion": {"verdict", "note"},
	}
)

// EvidenceValidationError reports a 422 with a stable detail.
type EvidenceValidationError struct{ Detail string }

// Error returns the rejection detail for callers.
func (e EvidenceValidationError) Error() string { return e.Detail }

// AcceptanceEvidenceInput is one submission; ExpectedRevision carries the CAS.
type AcceptanceEvidenceInput struct {
	ExpectedRevision int
	Kind             string
	URL              *string
	Title            *string
	SHA              *string
	TestName         *string
	TestStatus       *string
	Verdict          *string
	Note             *string
}

func (in AcceptanceEvidenceInput) field(name string) *string {
	switch name {
	case "url":
		return in.URL
	case "title":
		return in.Title
	case "sha":
		return in.SHA
	case "test_name":
		return in.TestName
	case "test_status":
		return in.TestStatus
	case "verdict":
		return in.Verdict
	case "note":
		return in.Note
	}
	return nil
}

// isBlankValue reports an empty or whitespace-only string: such a value is
// not evidence, so it is rejected instead of being stored verbatim.
func isBlankValue(value *string) bool { return value != nil && strings.TrimSpace(*value) == "" }

// ValidateAcceptanceEvidence applies the frozen field matrix (§4.3).
func ValidateAcceptanceEvidence(in AcceptanceEvidenceInput) error {
	allowed := evidenceAllowedFields[in.Kind]
	if allowed == nil {
		return EvidenceValidationError{Detail: "kind 必须是 pull_request、commit、test_result 或 human_conclusion"}
	}
	for _, name := range []string{"url", "title", "sha", "test_name", "test_status", "verdict", "note"} {
		if in.field(name) == nil {
			continue
		}
		permitted := false
		for _, candidate := range allowed {
			if candidate == name {
				permitted = true
				break
			}
		}
		if !permitted {
			return EvidenceValidationError{Detail: EvidenceFieldMismatch}
		}
	}
	for _, name := range []string{"url", "title", "sha", "test_name", "test_status", "verdict", "note"} {
		if isBlankValue(in.field(name)) {
			return EvidenceValidationError{Detail: EvidenceBlankField}
		}
	}
	for _, name := range evidenceRequiredFields[in.Kind] {
		if in.field(name) == nil {
			return EvidenceValidationError{Detail: EvidenceMissingField}
		}
	}
	if in.URL != nil && !evidenceURLPattern.MatchString(*in.URL) {
		return EvidenceValidationError{Detail: EvidenceInvalidURL}
	}
	if in.SHA != nil && !evidenceSHAPattern.MatchString(*in.SHA) {
		return EvidenceValidationError{Detail: EvidenceInvalidSHA}
	}
	return nil
}

// AcceptanceEvidenceFingerprint is sha256 of the canonical payload JSON plus
// the revision the evidence was filed against: re-confirming the same
// conclusion for a newer revision must be a new row, not a repeat of the
// stale one. encodeJSONString (search.go) is the shared Python-compatible
// string encoder.
func AcceptanceEvidenceFingerprint(in AcceptanceEvidenceInput, revision int) string {
	fields := map[string]*string{
		"url":         in.URL,
		"title":       in.Title,
		"sha":         in.SHA,
		"test_name":   in.TestName,
		"test_status": in.TestStatus,
		"verdict":     in.Verdict,
		"note":        in.Note,
	}
	names := []string{"kind", "note", "sha", "test_name", "test_status", "title", "url", "verdict", "work_item_revision"}
	parts := make([]string, 0, len(names))
	for _, name := range names {
		value := "null"
		if name == "kind" {
			value = encodeJSONString(in.Kind)
		} else if name == "work_item_revision" {
			value = strconv.Itoa(revision)
		} else if entry := fields[name]; entry != nil {
			value = encodeJSONString(*entry)
		}
		parts = append(parts, encodeJSONString(name)+":"+value)
	}
	sum := sha256.Sum256([]byte("{" + strings.Join(parts, ",") + "}"))
	return hex.EncodeToString(sum[:])
}

// AcceptanceEvidence carries one stored evidence row.
type AcceptanceEvidence struct {
	ID               string
	Kind             string
	URL              *string
	Title            *string
	SHA              *string
	TestName         *string
	TestStatus       *string
	Verdict          *string
	Note             *string
	Fingerprint      string
	WorkItemRevision int
	CreatedBy        string
	CreatedAt        time.Time
}

// AcceptanceEvidenceEntry is the serialized row (with the stale flag).
type AcceptanceEvidenceEntry struct {
	ID               string  `json:"id"`
	Kind             string  `json:"kind"`
	URL              *string `json:"url"`
	Title            *string `json:"title"`
	SHA              *string `json:"sha"`
	TestName         *string `json:"test_name"`
	TestStatus       *string `json:"test_status"`
	Verdict          *string `json:"verdict"`
	Note             *string `json:"note"`
	WorkItemRevision int     `json:"work_item_revision"`
	Stale            bool    `json:"stale"`
	CreatedBy        string  `json:"created_by"`
	CreatedAt        string  `json:"created_at"`
}

// AcceptanceEvidenceSummary is the frozen conclusion block.
type AcceptanceEvidenceSummary struct {
	Conclusion   string   `json:"conclusion"`
	SelfReported bool     `json:"self_reported"`
	CurrentCount int      `json:"current_count"`
	StaleCount   int      `json:"stale_count"`
	KindsPresent []string `json:"kinds_present"`
	MissingKinds []string `json:"missing_kinds"`
	Conflicts    []string `json:"conflicts"`
}

// AcceptanceEvidencePayload is the GET response body.
type AcceptanceEvidencePayload struct {
	WorkItemRevision int                       `json:"work_item_revision"`
	Items            []AcceptanceEvidenceEntry `json:"items"`
	Summary          AcceptanceEvidenceSummary `json:"summary"`
}

// ToAcceptanceEntry serializes one row against the current item revision.
func ToAcceptanceEntry(row AcceptanceEvidence, revision int) AcceptanceEvidenceEntry {
	created := ""
	if !row.CreatedAt.IsZero() {
		// Same shape as Python's datetime.isoformat(): microseconds only when set.
		created = row.CreatedAt.Format("2006-01-02T15:04:05")
		if row.CreatedAt.Nanosecond() != 0 {
			created += fmt.Sprintf(".%06d", row.CreatedAt.Nanosecond()/1000)
		}
	}
	return AcceptanceEvidenceEntry{
		ID:               row.ID,
		Kind:             row.Kind,
		URL:              row.URL,
		Title:            row.Title,
		SHA:              row.SHA,
		TestName:         row.TestName,
		TestStatus:       row.TestStatus,
		Verdict:          row.Verdict,
		Note:             row.Note,
		WorkItemRevision: row.WorkItemRevision,
		Stale:            row.WorkItemRevision != revision,
		CreatedBy:        row.CreatedBy,
		CreatedAt:        created,
	}
}

// SummarizeAcceptanceEvidence computes the frozen three-state conclusion.
func SummarizeAcceptanceEvidence(rows []AcceptanceEvidence, revision int) AcceptanceEvidenceSummary {
	kindsPresent := []string{}
	failed := false
	passed := false
	current := 0
	for _, kind := range AcceptanceEvidenceKinds {
		for _, row := range rows {
			if row.Kind != kind {
				continue
			}
			if row.WorkItemRevision != revision {
				continue
			}
			kindsPresent = append(kindsPresent, kind)
			break
		}
	}
	for _, row := range rows {
		if row.WorkItemRevision != revision {
			continue
		}
		current++
		if row.TestStatus != nil && *row.TestStatus == "failed" {
			failed = true
		}
		if row.Verdict != nil && *row.Verdict == "fail" {
			failed = true
		}
		if row.Verdict != nil && *row.Verdict == "pass" {
			passed = true
		}
	}
	conclusion := "unknown"
	if failed {
		conclusion = "not_satisfied"
	} else if passed {
		conclusion = "satisfied"
	}
	missing := []string{}
	for _, kind := range AcceptanceEvidenceKinds {
		present := false
		for _, found := range kindsPresent {
			if found == kind {
				present = true
				break
			}
		}
		if !present {
			missing = append(missing, kind)
		}
	}
	conflicts := []string{}
	if failed && passed {
		conflicts = append(conflicts, "current_revision_has_conflicting_conclusions")
	}
	return AcceptanceEvidenceSummary{
		Conclusion:   conclusion,
		SelfReported: true,
		CurrentCount: current,
		StaleCount:   len(rows) - current,
		KindsPresent: kindsPresent,
		MissingKinds: missing,
		Conflicts:    conflicts,
	}
}

// SortAcceptanceEvidence applies the frozen list order: filing time, kind
// order, then id.
func SortAcceptanceEvidence(rows []AcceptanceEvidence) {
	order := map[string]int{}
	for index, kind := range AcceptanceEvidenceKinds {
		order[kind] = index
	}
	sort.SliceStable(rows, func(i, j int) bool {
		if !rows[i].CreatedAt.Equal(rows[j].CreatedAt) {
			return rows[i].CreatedAt.Before(rows[j].CreatedAt)
		}
		if order[rows[i].Kind] != order[rows[j].Kind] {
			return order[rows[i].Kind] < order[rows[j].Kind]
		}
		return rows[i].ID < rows[j].ID
	})
}

const acceptanceEvidenceSelect = `
SELECT id::text, kind, url, title, sha, test_name, test_status, verdict, note,
       fingerprint, work_item_revision, created_by::text, created_at
FROM work_item_acceptance_evidence`

func scanAcceptanceEvidence(row pgx.Row) (AcceptanceEvidence, error) {
	var evidence AcceptanceEvidence
	err := row.Scan(&evidence.ID, &evidence.Kind, &evidence.URL, &evidence.Title, &evidence.SHA,
		&evidence.TestName, &evidence.TestStatus, &evidence.Verdict, &evidence.Note,
		&evidence.Fingerprint, &evidence.WorkItemRevision, &evidence.CreatedBy, &evidence.CreatedAt)
	if errors.Is(err, pgx.ErrNoRows) {
		return AcceptanceEvidence{}, ErrNotFound
	}
	return evidence, err
}

// ListAcceptanceEvidence returns one item's rows in the frozen order.
func (s *Store) ListAcceptanceEvidence(ctx context.Context, workItemID string) ([]AcceptanceEvidence, error) {
	rows, err := s.pool.Query(ctx, acceptanceEvidenceSelect+" WHERE work_item_id = $1", workItemID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	stored := []AcceptanceEvidence{}
	for rows.Next() {
		evidence, err := scanAcceptanceEvidence(rows)
		if err != nil {
			return nil, err
		}
		stored = append(stored, evidence)
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	SortAcceptanceEvidence(stored)
	return stored, nil
}

// AcceptanceEvidenceByFingerprint finds the idempotent hit for one payload.
func (s *Store) AcceptanceEvidenceByFingerprint(ctx context.Context, workItemID, fingerprint string) (AcceptanceEvidence, error) {
	row := s.pool.QueryRow(ctx,
		acceptanceEvidenceSelect+" WHERE work_item_id = $1 AND fingerprint = $2", workItemID, fingerprint)
	return scanAcceptanceEvidence(row)
}

// AcceptanceEvidenceByID loads one row scoped to its work item.
func (s *Store) AcceptanceEvidenceByID(ctx context.Context, workItemID, evidenceID string) (AcceptanceEvidence, error) {
	row := s.pool.QueryRow(ctx,
		acceptanceEvidenceSelect+" WHERE work_item_id = $1 AND id = $2", workItemID, evidenceID)
	return scanAcceptanceEvidence(row)
}

// CountAcceptanceEvidenceKind reports how many rows of one kind exist.
func (s *Store) CountAcceptanceEvidenceKind(ctx context.Context, workItemID, kind string) (int, error) {
	var count int
	err := s.pool.QueryRow(ctx,
		`SELECT count(*) FROM work_item_acceptance_evidence WHERE work_item_id = $1 AND kind = $2`,
		workItemID, kind).Scan(&count)
	return count, err
}

// acceptanceEvidenceInsert keeps the CAS inside the statement: the row is only
// written when the work item still sits at the expected revision, so a
// concurrent bump cannot slip evidence in against a stale revision.
const AcceptanceEvidenceInsertSQL = `
INSERT INTO work_item_acceptance_evidence
  (id, created_at, updated_at, project_id, work_item_id, kind, url, title, sha,
   test_name, test_status, verdict, note, fingerprint, work_item_revision, created_by)
SELECT gen_random_uuid(), now(), now(), $1::uuid, w.id, $3, $4, $5, $6, $7, $8, $9, $10, $11, w.revision, $12::uuid
FROM work_items w
WHERE w.id = $2::uuid AND w.revision = $13
RETURNING id::text, kind, url, title, sha, test_name, test_status, verdict, note,
          fingerprint, work_item_revision, created_by::text, created_at`

// ErrEvidenceRevisionStale means the item moved on before the save landed.
var ErrEvidenceRevisionStale = errors.New("work item revision changed")

// IsUniqueViolation reports a PostgreSQL unique-constraint error (23505), the
// outcome of two identical saves racing.
func IsUniqueViolation(err error) bool {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		return pgErr.Code == "23505"
	}
	return false
}

// InsertAcceptanceEvidence stores one row atomically: the returned bool is
// false when an identical row already existed (the loser of a race returns the
// winner's row instead of failing).
func (s *Store) InsertAcceptanceEvidence(ctx context.Context, projectID, workItemID, userID string,
	in AcceptanceEvidenceInput, fingerprint string, expectedRevision int) (AcceptanceEvidence, bool, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return AcceptanceEvidence{}, false, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	// The lock is what closes the CAS window: a writer that bumps the revision
	// must wait for this transaction, and this transaction then reads the
	// committed revision instead of a stale snapshot.
	var revision int
	err = tx.QueryRow(ctx,
		`SELECT revision FROM work_items WHERE id = $1::uuid FOR UPDATE`, workItemID).Scan(&revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return AcceptanceEvidence{}, false, ErrNotFound
	}
	if err != nil {
		return AcceptanceEvidence{}, false, err
	}
	if revision != expectedRevision {
		return AcceptanceEvidence{}, false, ErrEvidenceRevisionStale
	}

	row := tx.QueryRow(ctx, AcceptanceEvidenceInsertSQL,
		projectID, workItemID, in.Kind, in.URL, in.Title, in.SHA, in.TestName, in.TestStatus,
		in.Verdict, in.Note, fingerprint, userID, expectedRevision)
	stored, err := scanAcceptanceEvidence(row)
	if err == nil {
		if commitErr := tx.Commit(ctx); commitErr != nil {
			return AcceptanceEvidence{}, false, commitErr
		}
		return stored, true, nil
	}
	if errors.Is(err, ErrNotFound) {
		// The guard fired between the lock and the insert: treat it as a
		// revision move so the handler can answer 409.
		return AcceptanceEvidence{}, false, ErrEvidenceRevisionStale
	}
	if IsUniqueViolation(err) {
		_ = tx.Rollback(ctx)
		existing, lookupErr := s.AcceptanceEvidenceByFingerprint(ctx, workItemID, fingerprint)
		if lookupErr != nil {
			return AcceptanceEvidence{}, false, lookupErr
		}
		return existing, false, nil
	}
	return AcceptanceEvidence{}, false, err
}

// CheckEvidenceDelete applies the §4.3 delete guard: humans only, and either
// the author or an editor who also administers project settings.
func CheckEvidenceDelete(authorID, userID string, human, canEdit, canAdminister bool) error {
	if !human {
		return EvidenceValidationError{Detail: EvidenceDeleteHumanOnly}
	}
	if !canEdit {
		return EvidenceValidationError{Detail: EvidencePermissionDenied}
	}
	if authorID != userID && !canAdminister {
		return EvidenceValidationError{Detail: EvidenceDeleteDenied}
	}
	return nil
}

// DeleteAcceptanceEvidence removes one row and audits the removal in the same
// transaction (action work_item.acceptance_evidence.remove).
func (s *Store) DeleteAcceptanceEvidence(ctx context.Context, workItemID, evidenceID, userID string, extra map[string]any) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() { _ = tx.Rollback(ctx) }()
	tag, err := tx.Exec(ctx,
		`DELETE FROM work_item_acceptance_evidence WHERE work_item_id = $1 AND id = $2`,
		workItemID, evidenceID)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	changes, err := auditPayload{Entrypoint: "acceptance_evidence", Extra: extra}.encode()
	if err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, auditInsert, userID, "work_item.acceptance_evidence.remove", workItemID, changes, "human"); err != nil {
		return err
	}
	return tx.Commit(ctx)
}
