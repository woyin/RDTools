package store

import "context"

func (s *Store) TestCaseByID(ctx context.Context, id string) (TestingDocument, error) {
	return s.testingGet(ctx, "test_cases", id, "测试用例不存在")
}
func (s *Store) ListTestCases(ctx context.Context, filters map[string]any, skip, limit int) ([]TestingDocument, error) {
	return s.testingList(ctx, "test_cases", filters, skip, limit)
}
func (s *Store) SaveTestCase(ctx context.Context, id string, data map[string]any) (TestingDocument, error) {
	return s.testingWrite(ctx, "test_cases", id, "测试用例不存在", data)
}
func (s *Store) DeleteTestCase(ctx context.Context, id string) error {
	_, err := s.pool.Exec(ctx, `DELETE FROM test_cases WHERE id=$1::uuid`, id)
	return err
}
func (s *Store) ResolveTestingRequirement(ctx context.Context, id string) (string, error) {
	var resolved string
	err := s.pool.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid UNION ALL SELECT work_item_id::text FROM legacy_id_map WHERE legacy_id=$1::uuid AND entity_type='requirement' LIMIT 1`, id).Scan(&resolved)
	return resolved, err
}
