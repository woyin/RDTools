package migrate

import (
	"context"
	"github.com/jackc/pgx/v5"
)

func init() {
	steps["20260713_0016"] = indexes([][3]string{{"work_items", "ix_work_items_reporter_id", "reporter_id"}, {"intake_sources", "ix_intake_sources_created_by_id", "created_by_id"}, {"releases", "ix_releases_owner_id", "owner_id"}, {"release_items", "ix_release_items_owner_id", "owner_id"}, {"test_runs", "ix_test_runs_sprint_id", "sprint_id"}, {"test_runs", "ix_test_runs_release_id", "release_id"}, {"test_runs", "ix_test_runs_owner_id", "owner_id"}, {"test_run_results", "ix_test_run_results_executed_by_id", "executed_by_id"}}, false)
	steps["20260713_0017"] = indexes([][3]string{{"issues", "ix_issues_requirement_id", "requirement_id"}, {"issues", "ix_issues_sprint_id", "sprint_id"}, {"issues", "ix_issues_test_case_id", "test_case_id"}, {"issues", "ix_issues_release_id", "release_id"}, {"issues", "ix_issues_assignee_id", "assignee_id"}, {"issues", "ix_issues_reporter_id", "reporter_id"}, {"test_cases", "ix_test_cases_requirement_id", "requirement_id"}, {"test_cases", "ix_test_cases_assignee_id", "assignee_id"}, {"requirements", "ix_requirements_reporter_id", "reporter_id"}, {"comments", "ix_comments_author_id", "author_id"}, {"comments", "ix_comments_parent_id", "parent_id"}, {"notifications", "ix_notifications_recipient_id", "recipient_id"}, {"notifications", "ix_notifications_channel_id", "channel_id"}, {"wiki_pages", "ix_wiki_pages_space_id", "space_id"}, {"wiki_pages", "ix_wiki_pages_parent_id", "parent_id"}, {"wiki_pages", "ix_wiki_pages_project_id", "project_id"}, {"wiki_pages", "ix_wiki_pages_author_id", "author_id"}, {"wiki_comments", "ix_wiki_comments_page_id", "page_id"}, {"wiki_comments", "ix_wiki_comments_author_id", "author_id"}, {"projects", "ix_projects_owner_id", "owner_id"}, {"components", "ix_components_lead_id", "lead_id"}}, true)
}

// 0016 inspects indexes on required tables. 0017 also skips missing tables/columns.
func indexes(items [][3]string, optional bool) step {
	return func(ctx context.Context, tx pgx.Tx, up bool) error {
		for i := 0; i < len(items); i++ {
			n := i
			if !up {
				n = len(items) - 1 - i
			}
			v := items[n]
			table, name, column := v[0], v[1], v[2]
			if !up {
				// Bug fix: 0017 may have skipped this index on upgrade.
				drop := "DROP INDEX "
				if optional {
					drop += "IF EXISTS "
				}
				if e := execSQL(ctx, tx, drop+pgx.Identifier{name}.Sanitize()); e != nil {
					return e
				}
				continue
			}
			var present bool
			if e := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid WHERE n.nspname=current_schema() AND c.relname=$1 AND a.attname=$2 AND a.attnum>0 AND NOT a.attisdropped)`, table, column).Scan(&present); e != nil {
				return e
			}
			if optional && !present {
				continue
			}
			var exists bool
			if e := tx.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM pg_indexes WHERE schemaname=current_schema() AND tablename=$1 AND indexname=$2)`, table, name).Scan(&exists); e != nil {
				return e
			}
			if !exists {
				if e := execSQL(ctx, tx, "CREATE INDEX "+pgx.Identifier{name}.Sanitize()+" ON "+pgx.Identifier{table}.Sanitize()+" ("+pgx.Identifier{column}.Sanitize()+")"); e != nil {
					return e
				}
			}
		}
		return nil
	}
}
