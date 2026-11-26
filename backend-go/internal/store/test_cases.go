package store

import "context"

// TestCaseByID returns one test case document.
func (s *Store) TestCaseByID(ctx context.Context, id string) (TestingDocument, error) {
	return s.testingGet(ctx, "test_cases", id, "测试用例不存在")
}

// ListTestCases returns test case documents that match the UUID filters.
func (s *Store) ListTestCases(ctx context.Context, filters map[string]any, skip, limit int) ([]TestingDocument, error) {
	return s.testingList(ctx, "test_cases", filters, skip, limit)
}

// SaveTestCase updates one test case with the given fields.
func (s *Store) SaveTestCase(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "test_cases", id, "测试用例不存在", data)
}

// DeleteTestCase deletes one test case row.
func (s *Store) DeleteTestCase(ctx context.Context, id string) error {
	_, err := s.pool.Exec(ctx, `DELETE FROM test_cases WHERE id=$1::uuid`, id)
	return err
}

// ResolveTestingRequirement maps a requirement ID, including a legacy ID, to
// the current work item ID.
func (s *Store) ResolveTestingRequirement(ctx context.Context, id string) (string, error) {
	var resolved string
	err := s.pool.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid UNION ALL SELECT work_item_id::text FROM legacy_id_map WHERE legacy_id=$1::uuid AND entity_type='requirement' LIMIT 1`, id).Scan(&resolved)
	return resolved, err
}
