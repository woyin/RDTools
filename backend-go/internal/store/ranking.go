package store

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"github.com/jackc/pgx/v5"

	"github.com/woyin/RDTools/backend-go/internal/authz"
)

// Ranking ports app/work_items/ranking.py: fractional ranks are plain ASCII
// strings compared bytewise, and every helper here is a pure string function.
const (
	// RankMaxLength triggers a project rebalance once a rank grows past it.
	RankMaxLength = 64
	// rankWidth is the fixed integer part of backfilled sequence ranks.
	rankWidth = 6
)

const (
	rankMin  = "0"
	rankBase = len(rankAlphabet)
)

// ErrRankUnavailable reports that no string fits in the requested gap.
var ErrRankUnavailable = errors.New("no rank available")

// ValidateRank rejects ranks outside the bytewise-comparable ASCII space.
func ValidateRank(rank string) error {
	for _, char := range rank {
		if !strings.ContainsRune(rankAlphabet, char) {
			return fmt.Errorf("rank must only contain base62 ASCII characters")
		}
	}
	return nil
}

// DecrementRank is a minimal-length strict predecessor (empty when none).
func DecrementRank(rank string) (string, error) {
	if err := ValidateRank(rank); err != nil {
		return "", err
	}
	if rank == "" {
		return "", fmt.Errorf("cannot decrement the empty rank")
	}
	stripped := strings.TrimRight(rank, "0")
	if stripped == "" {
		return rank[:len(rank)-1], nil
	}
	last := stripped[len(stripped)-1]
	return stripped[:len(stripped)-1] + string(rankAlphabet[strings.IndexByte(rankAlphabet, last)-1]), nil
}

// HeadRank is a rank strictly smaller than after (head insert).
func HeadRank(after *string) (string, error) {
	if after == nil {
		return rankMin, nil
	}
	if err := ValidateRank(*after); err != nil {
		return "", err
	}
	if *after == "" {
		return rankMin, nil
	}
	result, err := DecrementRank(*after)
	if err != nil {
		return "", err
	}
	if result == "" {
		return "", ErrRankUnavailable
	}
	return result, nil
}

// RankMidpoint is a rank strictly between before and after (either may be nil).
func RankMidpoint(before, after *string) (string, error) {
	if before != nil {
		if err := ValidateRank(*before); err != nil {
			return "", err
		}
	}
	if after != nil {
		if err := ValidateRank(*after); err != nil {
			return "", err
		}
	}
	if before != nil && after != nil && !(*before < *after) {
		return "", fmt.Errorf("midpoint requires before < after")
	}
	if before == nil {
		return HeadRank(after)
	}
	if after == nil {
		return IncrementRank(*before)
	}
	left := *before
	right := *after
	position := 0
	for {
		leftDigit, rightDigit := -1, rankBase
		if position < len(left) {
			leftDigit = strings.IndexByte(rankAlphabet, left[position])
		}
		if position < len(right) {
			rightDigit = strings.IndexByte(rankAlphabet, right[position])
		}
		if rightDigit-leftDigit > 1 {
			mid := (leftDigit + rightDigit) / 2
			result := left[:position] + string(rankAlphabet[mid])
			if len(result) > RankMaxLength {
				return "", fmt.Errorf("midpoint exceeded the rank length budget")
			}
			return result, nil
		}
		if leftDigit == -1 && rightDigit == 0 {
			return "", ErrRankUnavailable
		}
		position++
	}
}

// BackfillRankAt is the deterministic fixed-width rank of the n-th item.
func BackfillRankAt(index int) (string, error) {
	if index < 0 {
		return "", fmt.Errorf("index must be non-negative")
	}
	out := make([]byte, rankWidth)
	value := index
	for position := rankWidth - 1; position >= 0; position-- {
		out[position] = rankAlphabet[value%rankBase]
		value /= rankBase
	}
	if value != 0 {
		return "", fmt.Errorf("backfill index exceeds the rank width")
	}
	return string(out), nil
}

func rankRejected(detail string) error { return RuleError{Status: 422, Detail: detail} }

// neighborRank is the rank adjacent to anchorRank on the requested side.
func (s *Store) neighborRank(ctx context.Context, q Querier, projectID, anchorRank string, after bool) (*string, error) {
	comparison, order := "w.rank < $2", "DESC"
	if after {
		comparison, order = "w.rank > $2", "ASC"
	}
	var rank *string
	err := q.QueryRow(ctx,
		`SELECT w.rank FROM work_items w WHERE w.project_id = $1::uuid AND `+comparison+
			` ORDER BY w.rank `+order+` LIMIT 1`, projectID, anchorRank).Scan(&rank)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	return rank, err
}

// rebalanceProjectRanks rewrites the project's ranks as fixed-width sequence
// ranks through a temporary out-of-alphabet prefix, so every intermediate rank
// stays unique while the whole project is rewritten.
func (s *Store) rebalanceProjectRanks(ctx context.Context, q Querier, projectID string) error {
	rows, err := q.Query(ctx,
		`SELECT w.id::text FROM work_items w WHERE w.project_id = $1::uuid
		 ORDER BY w.rank ASC NULLS LAST, w.created_at ASC, w.id ASC`, projectID)
	if err != nil {
		return err
	}
	ids := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return err
		}
		ids = append(ids, id)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return err
	}
	for index, id := range ids {
		temporary := "~" + rankAt(index)
		if _, err := q.Exec(ctx, `UPDATE work_items SET rank = $2 WHERE id = $1::uuid`, id, temporary); err != nil {
			return err
		}
	}
	for index, id := range ids {
		if _, err := q.Exec(ctx, `UPDATE work_items SET rank = $2 WHERE id = $1::uuid`, id, rankAt(index)); err != nil {
			return err
		}
	}
	return nil
}

func rankAt(index int) string {
	rank, err := BackfillRankAt(index)
	if err != nil {
		panic(err)
	}
	return rank
}

// computeRank is the midpoint against the anchor's live neighbours, with one
// rebalance-and-retry when the gap or the length budget runs out.
func (s *Store) computeRank(ctx context.Context, q Querier, projectID, anchorID string, useBefore bool) (string, error) {
	for attempt := 1; attempt <= 2; attempt++ {
		var anchorRank *string
		err := q.QueryRow(ctx, `SELECT rank FROM work_items WHERE id = $1::uuid`, anchorID).Scan(&anchorRank)
		if errors.Is(err, pgx.ErrNoRows) {
			return "", ErrNotFound
		}
		if err != nil {
			return "", err
		}
		if anchorRank == nil {
			if attempt == 2 {
				return "", rankRejected("排序参照事项无法参与排序")
			}
			if err := s.rebalanceProjectRanks(ctx, q, projectID); err != nil {
				return "", err
			}
			continue
		}
		var previous *string
		var following *string
		if useBefore {
			following = anchorRank
			previous, err = s.neighborRank(ctx, q, projectID, *anchorRank, false)
		} else {
			previous = anchorRank
			following, err = s.neighborRank(ctx, q, projectID, *anchorRank, true)
		}
		if err != nil {
			return "", err
		}
		rank, err := RankMidpoint(previous, following)
		if err == nil {
			return rank, nil
		}
		if attempt == 2 {
			return "", rankRejected("排序无法完成，请重试")
		}
		if err := s.rebalanceProjectRanks(ctx, q, projectID); err != nil {
			return "", err
		}
	}
	return "", rankRejected("排序无法完成，请重试")
}

// RankAnchorNotFound reports a missing before_id/after_id anchor.
type RankAnchorNotFound struct{}

// Error implements error.
func (RankAnchorNotFound) Error() string { return "rank anchor not found" }

// RankWorkItem ports commands.rank_work_item: place one item next to an anchor
// through a compare-and-set, keeping one audit row and one revision bump.
func (s *Store) RankWorkItem(
	ctx context.Context, p authz.Principal, workItemID string, beforeID, afterID *string, expected *int,
) (WorkItem, error) {
	if (beforeID == nil) == (afterID == nil) {
		return WorkItem{}, rankRejected("before_id 与 after_id 必须二选一")
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return WorkItem{}, err
	}
	defer func() { _ = tx.Rollback(ctx) }()

	item, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, workItemID))
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrNotFound
	}
	if err != nil {
		return WorkItem{}, err
	}
	if err := EnsureWorkItemAccess(ctx, tx, p.UserID, p.IsAdmin, item, "edit"); err != nil {
		return WorkItem{}, err
	}
	if item.ProjectID == nil {
		return WorkItem{}, rankRejected("事项不属于项目，无法参与项目排序")
	}
	anchorID := beforeID
	if anchorID == nil {
		anchorID = afterID
	}
	var anchorProject *string
	err = tx.QueryRow(ctx, `SELECT project_id::text FROM work_items WHERE id = $1::uuid`, *anchorID).Scan(&anchorProject)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, RankAnchorNotFound{}
	}
	if err != nil {
		return WorkItem{}, err
	}
	if anchorProject == nil || *anchorProject != *item.ProjectID {
		return WorkItem{}, rankRejected("排序参照事项与事项不属于同一项目")
	}
	newRank, err := s.computeRank(ctx, tx, *item.ProjectID, *anchorID, beforeID != nil)
	if err != nil {
		return WorkItem{}, err
	}
	guard := item.Revision
	if expected != nil {
		guard = *expected
	}
	var updatedID string
	err = tx.QueryRow(ctx,
		`UPDATE work_items SET rank = $1, revision = revision + 1, updated_at = now()
		 WHERE id = $2::uuid AND revision = $3 RETURNING id::text`, newRank, workItemID, guard).Scan(&updatedID)
	if errors.Is(err, pgx.ErrNoRows) {
		return WorkItem{}, ErrRevisionConflict
	}
	if err != nil {
		return WorkItem{}, err
	}
	updated, err := scanWorkItemRow(tx.QueryRow(ctx, workItemSelect+` WHERE w.id = $1::uuid`, updatedID))
	if err != nil {
		return WorkItem{}, err
	}
	status := updated.Status
	beforeRevision := item.Revision
	afterRevision := updated.Revision
	extra := map[string]any{"before_id": nil, "after_id": nil}
	if beforeID != nil {
		extra["before_id"] = *beforeID
	}
	if afterID != nil {
		extra["after_id"] = *afterID
	}
	payload := auditPayload{
		Entrypoint:     "http",
		FromStatus:     &status,
		ToStatus:       &status,
		BeforeRevision: &beforeRevision,
		AfterRevision:  &afterRevision,
		ChangedFields:  []string{"rank"},
		Extra:          extra,
	}
	if err := s.insertAudit(ctx, tx, p.UserID, "work_item.rank", updated.ID, payload); err != nil {
		return WorkItem{}, err
	}
	if err := appendWorkItemActivity(ctx, tx, p.UserID, updated, "work_item.rank"); err != nil {
		return WorkItem{}, err
	}
	if err := tx.Commit(ctx); err != nil {
		return WorkItem{}, err
	}
	return updated, nil
}
