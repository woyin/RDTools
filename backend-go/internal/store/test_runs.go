package store

import (
	"context"
	"errors"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
)

// TestRunByID returns one test run. When detail is true the results are
// embedded under the results key.
func (s *Store) TestRunByID(ctx context.Context, id string, detail bool) (TestingDocument, error) {
	run, err := s.testingGet(ctx, "test_runs", id, "测试执行不存在")
	if err == nil && detail {
		run["results"], err = s.ListTestRunResults(ctx, id)
	}
	return run, err
}

// ListTestRuns returns test run documents that match the UUID filters.
func (s *Store) ListTestRuns(ctx context.Context, filters map[string]any) ([]TestingDocument, error) {
	return s.testingList(ctx, "test_runs", filters, 0, 2147483647)
}

// SaveTestRun updates one test run with the given fields.
func (s *Store) SaveTestRun(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "test_runs", id, "测试执行不存在", data)
}

// DeleteTestRun deletes one test run and its results in one transaction.
func (s *Store) DeleteTestRun(ctx context.Context, id string) error {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, `DELETE FROM test_run_results WHERE run_id=$1::uuid`, id); err != nil {
		return err
	}
	if _, err = tx.Exec(ctx, `DELETE FROM test_runs WHERE id=$1::uuid`, id); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// ListTestRunResults returns all results of one test run.
func (s *Store) ListTestRunResults(ctx context.Context, id string) ([]TestingDocument, error) {
	return s.testingList(ctx, "test_run_results", map[string]any{"run_id": id}, 0, 2147483647)
}

// TestRunResultByID returns one result of the given run. A result of another
// run returns a 404 rule error.
func (s *Store) TestRunResultByID(ctx context.Context, run, id string) (TestingDocument, error) {
	doc, err := s.testingGet(ctx, "test_run_results", id, "测试执行结果不存在")
	if err == nil && doc["run_id"] != run {
		return nil, ruleError(404, "测试执行结果不存在")
	}
	return doc, err
}

// SaveTestRunResult updates one test run result with the given fields.
func (s *Store) SaveTestRunResult(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "test_run_results", id, "测试执行结果不存在", data)
}

// TestRunDefectOrigin returns the test run that produced a defect. It returns
// nil without error when the item has no test run source.
func (s *Store) TestRunDefectOrigin(ctx context.Context, id string) (TestingDocument, error) {
	var source *string
	err := s.pool.QueryRow(ctx, `SELECT source_summary FROM work_items WHERE id=$1::uuid`, id).Scan(&source)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if source == nil || !strings.HasPrefix(*source, "test_run:") {
		return nil, nil
	}
	runID, _, _ := strings.Cut(strings.TrimPrefix(*source, "test_run:"), ":")
	var uuid pgtype.UUID
	if err := uuid.Scan(runID); err != nil {
		return nil, nil
	}
	return s.TestRunByID(ctx, runID, false)
}

// CreateTestRun inserts a test run with its results in one transaction and
// returns the run with the results embedded.
func (s *Store) CreateTestRun(ctx context.Context, data map[string]any, results []map[string]any) (TestingDocument, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	run, err := testingWriteOn(ctx, tx, "test_runs", "", "测试执行不存在", data)
	if err != nil {
		return nil, err
	}
	out := []TestingDocument{}
	for _, result := range results {
		result["run_id"] = run["id"]
		if _, ok := result["status"]; !ok {
			result["status"] = "not_run"
		}
		delete(result, "create_bug_on_failure")
		doc, e := testingWriteOn(ctx, tx, "test_run_results", "", "测试执行结果不存在", result)
		if e != nil {
			return nil, e
		}
		out = append(out, doc)
	}
	if err = tx.Commit(ctx); err != nil {
		return nil, err
	}
	run["results"] = out
	return run, nil
}
