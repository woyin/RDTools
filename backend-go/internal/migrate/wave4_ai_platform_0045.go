package migrate

import (
	"context"

	"github.com/jackc/pgx/v5"
)

func init() { steps["20261223_0045"] = wave4AIPlatform0045 }

func wave4AIPlatform0045(ctx context.Context, tx pgx.Tx, up bool) error {
	if up {
		return execSQL(ctx, tx, `
CREATE TABLE entity_embeddings (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  entity_type VARCHAR(40) NOT NULL,
  entity_id VARCHAR(100) NOT NULL,
  title VARCHAR(300) NOT NULL DEFAULT '',
  content_snippet TEXT NOT NULL DEFAULT '',
  embedding_model VARCHAR(100) NOT NULL DEFAULT '',
  vector_json JSONB NOT NULL DEFAULT '[]'::jsonb,
  updated_at TIMESTAMP NOT NULL DEFAULT now(),
  CONSTRAINT uq_entity_embeddings_target UNIQUE (project_id, entity_type, entity_id)
);
CREATE INDEX ix_entity_embeddings_project ON entity_embeddings(project_id);
`)
	}
	return execSQL(ctx, tx, `DROP TABLE IF EXISTS entity_embeddings;`)
}
