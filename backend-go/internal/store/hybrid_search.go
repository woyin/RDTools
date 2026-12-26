package store

import (
	"context"
	"encoding/json"
	"math"
	"sort"
	"strings"
	"time"
)

// EntityEmbedding stores a searchable text snippet and its embedding vector for hybrid RAG retrieval.
type EntityEmbedding struct {
	ID             string    `json:"id"`
	ProjectID      string    `json:"project_id"`
	EntityType     string    `json:"entity_type"`
	EntityID       string    `json:"entity_id"`
	Title          string    `json:"title"`
	ContentSnippet string    `json:"content_snippet"`
	EmbeddingModel string    `json:"embedding_model"`
	Vector         []float64 `json:"vector"`
	UpdatedAt      time.Time `json:"updated_at"`
}

// HybridSearchHit represents one ranked result from vector + keyword hybrid retrieval.
type HybridSearchHit struct {
	EntityType     string  `json:"entity_type"`
	EntityID       string  `json:"entity_id"`
	Title          string  `json:"title"`
	ContentSnippet string  `json:"content_snippet"`
	VectorScore    float64 `json:"vector_score"`
	KeywordScore   float64 `json:"keyword_score"`
	CombinedScore  float64 `json:"combined_score"`
}

// UpsertEntityEmbedding inserts or updates an entity's vector embedding record.
func (s *Store) UpsertEntityEmbedding(ctx context.Context, e EntityEmbedding) (EntityEmbedding, error) {
	if strings.TrimSpace(e.EntityType) == "" || strings.TrimSpace(e.EntityID) == "" {
		return EntityEmbedding{}, RuleError{Status: 422, Detail: "entity_type 与 entity_id 必填"}
	}
	if e.Vector == nil {
		e.Vector = []float64{}
	}
	vecJSON, _ := json.Marshal(e.Vector)
	err := s.pool.QueryRow(ctx, `
INSERT INTO entity_embeddings (id, project_id, entity_type, entity_id, title, content_snippet, embedding_model, vector_json)
VALUES (gen_random_uuid(), $1::uuid, $2, $3, $4, $5, $6, $7::jsonb)
ON CONFLICT (project_id, entity_type, entity_id) DO UPDATE SET
  title = EXCLUDED.title,
  content_snippet = EXCLUDED.content_snippet,
  embedding_model = EXCLUDED.embedding_model,
  vector_json = EXCLUDED.vector_json,
  updated_at = now()
RETURNING id::text, updated_at
`, e.ProjectID, e.EntityType, e.EntityID, e.Title, e.ContentSnippet, e.EmbeddingModel, vecJSON).Scan(&e.ID, &e.UpdatedAt)
	return e, err
}

// HybridSearchEmbeddings ranks project entities by cosine similarity combined with keyword matching,
// gracefully falling back to pure keyword scoring when no query vector is supplied.
func (s *Store) HybridSearchEmbeddings(ctx context.Context, projectID, query string, queryVector []float64, limit int) ([]HybridSearchHit, error) {
	if limit <= 0 || limit > 100 {
		limit = 10
	}
	qLower := strings.ToLower(strings.TrimSpace(query))
	tokens := strings.Fields(qLower)
	// Don't fetch TOASTed vectors for keyword searches. For short queries, discard
	// ASCII rows with no matching word before transfer. Let Go handle non-ASCII
	// text so results do not depend on the database locale or Unicode version.
	statement := `SELECT entity_type, entity_id, title, content_snippet,
	 CASE WHEN $2::boolean THEN vector_json END FROM entity_embeddings WHERE project_id=$1::uuid`
	args := []any{projectID, len(queryVector) > 0}
	if len(queryVector) == 0 && len(tokens) > 0 && len(tokens) <= 16 && !strings.ContainsRune(qLower, 0) {
		escape := strings.NewReplacer(`\`, `\\`, `%`, `\%`, `_`, `\_`)
		patterns := make([]string, len(tokens))
		for i, token := range tokens {
			patterns[i] = "%" + escape.Replace(token) + "%"
		}
		statement += ` AND (octet_length(title) <> length(title) OR octet_length(content_snippet) <> length(content_snippet)
		 OR lower((title || ' ' || content_snippet) COLLATE "C") LIKE ANY($3::text[]))`
		args = append(args, patterns)
	}
	rows, err := s.pool.Query(ctx, statement, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	hits := []HybridSearchHit{}
	for rows.Next() {
		var h HybridSearchHit
		var vecRaw []byte
		if err := rows.Scan(&h.EntityType, &h.EntityID, &h.Title, &h.ContentSnippet, &vecRaw); err != nil {
			return nil, err
		}
		if len(vecRaw) > 0 {
			var vec []float64
			if err := json.Unmarshal(vecRaw, &vec); err != nil {
				return nil, err
			}
			h.VectorScore = cosineSimilarity(queryVector, vec)
		}
		h.KeywordScore = keywordScore(qLower, tokens, h.Title+" "+h.ContentSnippet)
		if len(queryVector) > 0 {
			h.CombinedScore = math.Round((0.7*h.VectorScore+0.3*h.KeywordScore)*10000) / 10000
		} else {
			h.CombinedScore = h.KeywordScore
		}
		if h.CombinedScore > 0 || (qLower == "" && len(queryVector) == 0) {
			hits = append(hits, h)
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	sort.Slice(hits, func(i, j int) bool { return hits[i].CombinedScore > hits[j].CombinedScore })
	if len(hits) > limit {
		hits = hits[:limit]
	}
	return hits, nil
}

func cosineSimilarity(a, b []float64) float64 {
	if len(a) == 0 || len(a) != len(b) {
		return 0
	}
	var dot, normA, normB float64
	for i := range a {
		dot += a[i] * b[i]
		normA += a[i] * a[i]
		normB += b[i] * b[i]
	}
	if normA == 0 || normB == 0 {
		return 0
	}
	return math.Round((dot/(math.Sqrt(normA)*math.Sqrt(normB)))*10000) / 10000
}

func keywordScore(qLower string, tokens []string, text string) float64 {
	if qLower == "" {
		return 0
	}
	tLower := strings.ToLower(text)
	if strings.Contains(tLower, qLower) {
		return 1.0
	}
	if len(tokens) == 0 {
		return 0
	}
	matched := 0
	for _, tok := range tokens {
		if strings.Contains(tLower, tok) {
			matched++
		}
	}
	return math.Round((float64(matched)/float64(len(tokens)))*10000) / 10000
}
