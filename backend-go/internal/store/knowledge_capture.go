package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

const (
	knowledgeSourceLimit  = 20
	knowledgeReviewLimit  = 10
	knowledgeRetroLimit   = 5
	knowledgeTitleLimit   = 200
	knowledgeContentLimit = 20000
	knowledgeTextLimit    = 1200
)

// KnowledgeSource identifies one real project record that contributed to a draft.
type KnowledgeSource struct {
	Type       string `json:"type"`
	ID         string `json:"id,omitempty"`
	Title      string `json:"title,omitempty"`
	URL        string `json:"url,omitempty"`
	WorkItemID string `json:"work_item_id,omitempty"`
	ProjectID  string `json:"project_id,omitempty"`
}

// KnowledgeDraft is one editable knowledge candidate derived without a model.
type KnowledgeDraft struct {
	Key            string            `json:"key"`
	DraftKey       string            `json:"draft_key"`
	WorkItemID     string            `json:"work_item_id"`
	SourceRevision int               `json:"source_revision"`
	Title          string            `json:"title"`
	Category       string            `json:"category"`
	Content        string            `json:"content"`
	SourceURL      string            `json:"source_url"`
	Sources        []KnowledgeSource `json:"sources"`
	Missing        []string          `json:"missing"`
	Editable       bool              `json:"editable"`
	Redacted       bool              `json:"redacted"`
	Truncated      bool              `json:"truncated"`
}

// KnowledgePreview is the non-persistent rule-based capture response.
type KnowledgePreview struct {
	ProjectID            string            `json:"project_id"`
	WorkItemID           string            `json:"work_item_id"`
	SourceRevision       int               `json:"source_revision"`
	GeneratedAt          time.Time         `json:"generated_at"`
	Mode                 string            `json:"mode"`
	RequiresModel        bool              `json:"requires_model"`
	RequiresConfirmation bool              `json:"requires_confirmation"`
	Drafts               []KnowledgeDraft  `json:"drafts"`
	Sources              []KnowledgeSource `json:"sources"`
	Missing              []string          `json:"missing"`
	MissingNotes         []string          `json:"missing_notes"`
	Redacted             bool              `json:"redacted"`
	Truncated            bool              `json:"truncated"`
	Persisted            bool              `json:"persisted"`
}

// KnowledgeDraftInput is one human-edited draft supplied for publication.
type KnowledgeDraftInput struct {
	WorkItemID     string            `json:"work_item_id"`
	Title          string            `json:"title"`
	Category       string            `json:"category"`
	Content        string            `json:"content"`
	SourceURL      string            `json:"source_url"`
	SourceRevision *int              `json:"source_revision"`
	Sources        []KnowledgeSource `json:"sources"`
}

// KnowledgePublishInput is the explicit confirmed publication request.
type KnowledgePublishInput struct {
	Confirm          bool                  `json:"confirm"`
	ExpectedRevision int                   `json:"expected_revision"`
	Drafts           []KnowledgeDraftInput `json:"drafts"`
}

// KnowledgePublishResult reports the shared-context rows created by publication.
type KnowledgePublishResult struct {
	ProjectID      string          `json:"project_id"`
	WorkItemID     string          `json:"work_item_id"`
	SourceRevision int             `json:"source_revision"`
	Published      []SharedContext `json:"published"`
	SharedContexts []SharedContext `json:"shared_contexts"`
	Count          int             `json:"count"`
	Redacted       bool            `json:"redacted"`
	ID             string          `json:"id,omitempty"`
	Title          string          `json:"title,omitempty"`
	Category       string          `json:"category,omitempty"`
	Content        string          `json:"content,omitempty"`
	SourceURL      string          `json:"source_url,omitempty"`
	Version        int             `json:"version,omitempty"`
	IsActive       bool            `json:"is_active,omitempty"`
}

type knowledgeLinkedItem struct {
	ID          string
	Title       string
	Description string
	Type        string
	Status      string
	Priority    string
	Resolution  string
	Acceptance  string
	LinkType    string
}

type knowledgePR struct {
	ID          string
	ExternalID  string
	Title       string
	URL         string
	Branch      string
	Author      string
	Integration string
	Provider    string
}

type knowledgePRMetric struct {
	ID             string
	RepositoryName string
	PRNumber       int
	PRURL          string
	State          string
	AIAssisted     bool
	LinesChanged   int
	ReworkLines    int
}

type knowledgeReview struct {
	ID        string
	Snapshot  string
	Status    string
	Findings  string
	CreatedAt time.Time
}

type knowledgeComment struct {
	ID        string
	Content   string
	CreatedAt time.Time
}

type knowledgeRetro struct {
	ID      string
	From    string
	To      string
	Summary string
	Lines   []string
}

type knowledgeMaterial struct {
	item      WorkItem
	linked    []knowledgeLinkedItem
	defects   []knowledgeLinkedItem
	prs       []knowledgePR
	metrics   []knowledgePRMetric
	reviews   []knowledgeReview
	comments  []knowledgeComment
	retros    []knowledgeRetro
	sources   []KnowledgeSource
	missing   []string
	redacted  bool
	truncated bool
}

type knowledgeDraftBuilder struct {
	sb        strings.Builder
	redacted  bool
	truncated bool
}

func (b *knowledgeDraftBuilder) add(text string) {
	if strings.TrimSpace(text) == "" {
		return
	}
	clean, trunc, red := codingContextText(text, knowledgeTextLimit)
	b.redacted = b.redacted || red
	b.truncated = b.truncated || trunc
	if b.sb.Len() > 0 {
		b.sb.WriteString("\n")
	}
	b.sb.WriteString(clean)
}

func knowledgeAddSource(mat *knowledgeMaterial, source KnowledgeSource) {
	title, trunc, red := codingContextText(source.Title, knowledgeTitleLimit)
	url, urlTrunc, urlRed := codingContextText(source.URL, 1000)
	source.Title = title
	source.URL = url
	mat.sources = append(mat.sources, source)
	mat.truncated = mat.truncated || trunc || urlTrunc
	mat.redacted = mat.redacted || red || urlRed
}

// PreviewKnowledge derives an editable, redacted, sourced draft from real
// visible project records without persisting anything or calling a model.
func (s *Store) PreviewKnowledge(ctx context.Context, p authz.Principal, projectID, workItemID string) (KnowledgePreview, error) {
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionView); err != nil {
		return KnowledgePreview{}, err
	}
	item, err := s.WorkItemByID(ctx, workItemID)
	if err != nil {
		return KnowledgePreview{}, err
	}
	if item.ProjectID == nil || *item.ProjectID != projectID {
		return KnowledgePreview{}, ruleError(422, "事项不属于当前项目")
	}
	if err := EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, authz.ActionView); err != nil {
		return KnowledgePreview{}, err
	}
	mat, err := s.loadKnowledgeMaterial(ctx, p, projectID, item)
	if err != nil {
		return KnowledgePreview{}, err
	}
	draft := buildKnowledgeDraft(item, mat)
	preview := KnowledgePreview{
		ProjectID: projectID, WorkItemID: item.ID, SourceRevision: item.Revision,
		GeneratedAt: time.Now().UTC(), Mode: "rules", RequiresModel: false,
		RequiresConfirmation: true, Drafts: []KnowledgeDraft{draft},
		Sources: append([]KnowledgeSource{}, mat.sources...), Missing: draft.Missing,
		MissingNotes: knowledgeMissingNotes(draft.Missing),
		Redacted:     draft.Redacted || mat.redacted, Truncated: draft.Truncated || mat.truncated,
		Persisted: false,
	}
	return preview, nil
}

// loadKnowledgeMaterial gathers bounded, project-scoped and visibility-filtered
// real records for one work item before deterministic draft extraction.
func (s *Store) loadKnowledgeMaterial(ctx context.Context, p authz.Principal, projectID string, item WorkItem) (*knowledgeMaterial, error) {
	mat := &knowledgeMaterial{item: item, sources: []KnowledgeSource{}}
	knowledgeAddSource(mat, KnowledgeSource{Type: "work_item", ID: item.ID, WorkItemID: item.ID, ProjectID: projectID, Title: item.Title})
	linked, err := s.knowledgeLinkedItems(ctx, p, projectID, item.ID)
	if err != nil {
		return nil, err
	}
	for _, entry := range linked {
		mat.linked = append(mat.linked, entry)
		kind := "linked_work_item"
		if entry.Type == "bug" || entry.Type == "defect" {
			mat.defects = append(mat.defects, entry)
			kind = "defect"
		}
		knowledgeAddSource(mat, KnowledgeSource{Type: kind, ID: entry.ID, WorkItemID: entry.ID, ProjectID: projectID, Title: entry.Title})
	}
	prs, err := s.knowledgePullRequests(ctx, projectID, item.ID)
	if err != nil {
		return nil, err
	}
	mat.prs = prs
	for _, pr := range prs {
		knowledgeAddSource(mat, KnowledgeSource{Type: "pull_request", ID: pr.ID, ProjectID: projectID, Title: fmt.Sprintf("%s #%s %s", pr.Integration, pr.ExternalID, pr.Title), URL: pr.URL})
	}
	metrics, err := s.knowledgePRMetrics(ctx, projectID, item.ID)
	if err != nil {
		return nil, err
	}
	mat.metrics = metrics
	for _, metric := range metrics {
		knowledgeAddSource(mat, KnowledgeSource{Type: "pr_review_metric", ID: metric.ID, ProjectID: projectID, Title: fmt.Sprintf("%s #%d %s", metric.RepositoryName, metric.PRNumber, metric.State), URL: metric.PRURL})
	}
	reviews, err := s.knowledgeReviews(ctx, projectID, item.ID, prs)
	if err != nil {
		return nil, err
	}
	mat.reviews = reviews
	for _, review := range reviews {
		knowledgeAddSource(mat, KnowledgeSource{Type: "review", ID: review.ID, ProjectID: projectID, Title: review.Snapshot})
	}
	comments, err := s.knowledgeComments(ctx, item.ID)
	if err != nil {
		return nil, err
	}
	mat.comments = comments
	for _, comment := range comments {
		knowledgeAddSource(mat, KnowledgeSource{Type: "comment", ID: comment.ID, ProjectID: projectID, Title: "工作事项评论"})
	}
	retros, err := s.knowledgeRetrospectives(ctx, projectID)
	if err != nil {
		return nil, err
	}
	mat.retros = retros
	for _, retro := range retros {
		knowledgeAddSource(mat, KnowledgeSource{Type: "retrospective", ID: retro.ID, ProjectID: projectID, Title: fmt.Sprintf("复盘 %s~%s", retro.From, retro.To)})
	}
	if len(mat.defects) == 0 {
		mat.missing = append(mat.missing, "linked_defects")
	}
	if len(mat.prs) == 0 && len(mat.metrics) == 0 {
		mat.missing = append(mat.missing, "pull_requests")
	}
	if len(mat.reviews) == 0 && len(mat.comments) == 0 {
		mat.missing = append(mat.missing, "reviews")
	}
	if len(mat.retros) == 0 {
		mat.missing = append(mat.missing, "retrospective")
	}
	return mat, nil
}

func (s *Store) knowledgeLinkedItems(ctx context.Context, p authz.Principal, projectID, itemID string) ([]knowledgeLinkedItem, error) {
	args := []any{itemID, projectID}
	visibility := ""
	if !p.IsAdmin {
		args = append(args, p.UserID)
		visibility = " AND " + visibilityClauseForAlias("w", fmt.Sprintf("$%d", len(args)))
	}
	args = append(args, knowledgeSourceLimit)
	query := fmt.Sprintf(`SELECT w.id::text, w.title, COALESCE(w.description,''), w.type, w.status, w.priority,
		COALESCE(w.resolution,''), COALESCE(w.acceptance_criteria,''),
		COALESCE((SELECT l.link_type FROM work_item_links l
			WHERE (l.source_id=$1::uuid AND l.target_id=w.id) OR (l.target_id=$1::uuid AND l.source_id=w.id)
			ORDER BY l.created_at LIMIT 1), 'parent_child')
		FROM work_items w
		WHERE w.project_id=$2::uuid AND w.id<>$1::uuid%s
		AND (w.parent_id=$1::uuid OR w.id=(SELECT parent_id FROM work_items WHERE id=$1::uuid)
			OR EXISTS (SELECT 1 FROM work_item_links l
				WHERE (l.source_id=$1::uuid AND l.target_id=w.id) OR (l.target_id=$1::uuid AND l.source_id=w.id)))
		ORDER BY w.created_at DESC, w.id DESC LIMIT $%d`, visibility, len(args))
	rows, err := s.pool.Query(ctx, query, args...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgeLinkedItem{}
	for rows.Next() {
		var entry knowledgeLinkedItem
		if err := rows.Scan(&entry.ID, &entry.Title, &entry.Description, &entry.Type, &entry.Status,
			&entry.Priority, &entry.Resolution, &entry.Acceptance, &entry.LinkType); err != nil {
			return nil, err
		}
		out = append(out, entry)
	}
	return out, rows.Err()
}

func (s *Store) knowledgePullRequests(ctx context.Context, projectID, itemID string) ([]knowledgePR, error) {
	rows, err := s.pool.Query(ctx, `SELECT l.id::text, l.external_id, l.title, COALESCE(l.url,''),
		COALESCE(l.branch,''), COALESCE(l.author,''), i.name, i.integration_type
		FROM git_work_item_links l JOIN integrations i ON i.id=l.integration_id AND i.project_id=l.project_id
		WHERE l.project_id=$1::uuid AND l.work_item_id=$2::uuid AND l.link_type='pull_request'
		ORDER BY l.created_at DESC, l.id LIMIT $3`, projectID, itemID, knowledgeSourceLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgePR{}
	for rows.Next() {
		var pr knowledgePR
		if err := rows.Scan(&pr.ID, &pr.ExternalID, &pr.Title, &pr.URL, &pr.Branch, &pr.Author,
			&pr.Integration, &pr.Provider); err != nil {
			return nil, err
		}
		out = append(out, pr)
	}
	return out, rows.Err()
}

func (s *Store) knowledgePRMetrics(ctx context.Context, projectID, itemID string) ([]knowledgePRMetric, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, repository_name, pr_number, pr_url, state,
		ai_assisted, lines_changed, rework_lines_14d
		FROM pr_review_metrics WHERE project_id=$1::uuid AND work_item_id=$2::uuid
		ORDER BY updated_at DESC, id LIMIT $3`, projectID, itemID, knowledgeReviewLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgePRMetric{}
	for rows.Next() {
		var metric knowledgePRMetric
		if err := rows.Scan(&metric.ID, &metric.RepositoryName, &metric.PRNumber, &metric.PRURL,
			&metric.State, &metric.AIAssisted, &metric.LinesChanged, &metric.ReworkLines); err != nil {
			return nil, err
		}
		out = append(out, metric)
	}
	return out, rows.Err()
}

func knowledgeReviewMatches(snapshot, itemID string, prs []knowledgePR) bool {
	lower := strings.ToLower(snapshot)
	if strings.Contains(lower, strings.ToLower(itemID)) {
		return true
	}
	for _, pr := range prs {
		for _, token := range []string{pr.URL, pr.ExternalID, pr.Branch, pr.Title} {
			if token != "" && strings.Contains(lower, strings.ToLower(token)) {
				return true
			}
		}
	}
	return false
}

func (s *Store) knowledgeReviews(ctx context.Context, projectID, itemID string, prs []knowledgePR) ([]knowledgeReview, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, snapshot_ref, review_status,
		COALESCE(findings::text,'[]'), created_at FROM review_records
		WHERE project_id=$1::uuid ORDER BY created_at DESC, id DESC LIMIT 50`, projectID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgeReview{}
	for rows.Next() {
		var review knowledgeReview
		if err := rows.Scan(&review.ID, &review.Snapshot, &review.Status, &review.Findings, &review.CreatedAt); err != nil {
			return nil, err
		}
		if !knowledgeReviewMatches(review.Snapshot, itemID, prs) {
			continue
		}
		out = append(out, review)
		if len(out) >= knowledgeReviewLimit {
			break
		}
	}
	return out, rows.Err()
}

func (s *Store) knowledgeComments(ctx context.Context, itemID string) ([]knowledgeComment, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, content, created_at FROM comments
		WHERE entity_type='work_item' AND entity_id=$1::uuid
		ORDER BY created_at DESC, id LIMIT $2`, itemID, knowledgeReviewLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgeComment{}
	for rows.Next() {
		var comment knowledgeComment
		if err := rows.Scan(&comment.ID, &comment.Content, &comment.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, comment)
	}
	return out, rows.Err()
}

func knowledgeRetroText(raw any) []string {
	out := []string{}
	switch value := raw.(type) {
	case string:
		if strings.TrimSpace(value) != "" {
			out = append(out, strings.TrimSpace(value))
		}
	case []any:
		for _, entry := range value {
			if row, ok := entry.(map[string]any); ok {
				if text, ok := row["text"].(string); ok && strings.TrimSpace(text) != "" {
					out = append(out, strings.TrimSpace(text))
				}
			}
		}
	}
	return out
}

func (s *Store) knowledgeRetrospectives(ctx context.Context, projectID string) ([]knowledgeRetro, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text, date_from::text, date_to::text, narrative::text
		FROM project_reports WHERE project_id=$1::uuid AND report_type='retrospective'
		ORDER BY published_at DESC, id DESC LIMIT $2`, projectID, knowledgeRetroLimit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []knowledgeRetro{}
	for rows.Next() {
		var retro knowledgeRetro
		var narrative string
		if err := rows.Scan(&retro.ID, &retro.From, &retro.To, &narrative); err != nil {
			return nil, err
		}
		var parsed map[string]any
		if err := json.Unmarshal([]byte(narrative), &parsed); err != nil {
			continue
		}
		if summary, ok := parsed["summary"].(string); ok {
			retro.Summary = summary
		}
		for _, section := range []string{"highlights", "risks", "next_steps"} {
			retro.Lines = append(retro.Lines, knowledgeRetroText(parsed[section])...)
		}
		out = append(out, retro)
	}
	return out, rows.Err()
}

func knowledgeCategory(item WorkItem, mat *knowledgeMaterial) string {
	switch {
	case item.Type == "bug" || item.Type == "defect" || len(mat.defects) > 0:
		return "defect_lesson"
	case len(mat.prs) > 0 || len(mat.metrics) > 0 || len(mat.reviews) > 0:
		return "engineering_practice"
	case len(mat.retros) > 0:
		return "retrospective_lesson"
	default:
		return "domain_rule"
	}
}

func knowledgeDraftMissing(item WorkItem, mat *knowledgeMaterial) []string {
	out := []string{}
	add := func(value string) {
		for _, existing := range out {
			if existing == value {
				return
			}
		}
		out = append(out, value)
	}
	if item.Description == nil || strings.TrimSpace(*item.Description) == "" {
		add("description")
	}
	if item.AcceptanceCriteria == nil || strings.TrimSpace(*item.AcceptanceCriteria) == "" {
		add("acceptance_criteria")
	}
	if item.Resolution == nil || strings.TrimSpace(*item.Resolution) == "" {
		add("resolution")
	}
	for _, value := range mat.missing {
		add(value)
	}
	return out
}

func knowledgeMissingNote(key string) string {
	switch key {
	case "description":
		return "事项缺少描述"
	case "acceptance_criteria":
		return "事项缺少验收标准"
	case "resolution":
		return "事项尚未记录解决方式"
	case "linked_defects":
		return "未发现同项目关联缺陷"
	case "pull_requests":
		return "未发现关联 PR"
	case "reviews":
		return "未发现关联评审记录"
	case "retrospective":
		return "未发现项目复盘报告"
	default:
		return "缺少 " + key
	}
}

func knowledgeMissingNotes(keys []string) []string {
	out := make([]string, 0, len(keys))
	for _, key := range keys {
		out = append(out, knowledgeMissingNote(key))
	}
	return out
}

func knowledgeAddItemFields(b *knowledgeDraftBuilder, item WorkItem) {
	b.add("- 类型/状态/优先级：" + item.Type + " / " + item.Status + " / " + item.Priority)
	if item.Description != nil && strings.TrimSpace(*item.Description) != "" {
		b.add("- 描述：" + *item.Description)
	}
	if item.AcceptanceCriteria != nil && strings.TrimSpace(*item.AcceptanceCriteria) != "" {
		b.add("- 验收标准：" + *item.AcceptanceCriteria)
	}
	if item.Resolution != nil && strings.TrimSpace(*item.Resolution) != "" {
		b.add("- 解决方式：" + *item.Resolution)
	}
	if item.Risk != nil && strings.TrimSpace(*item.Risk) != "" {
		b.add("- 风险：" + *item.Risk)
	}
}

func knowledgeAddDefects(b *knowledgeDraftBuilder, defects []knowledgeLinkedItem) {
	if len(defects) == 0 {
		return
	}
	b.add("## 关联缺陷")
	for _, defect := range defects {
		line := fmt.Sprintf("- [%s/%s] %s：%s", defect.Type, defect.Status, defect.Title, defect.Description)
		if strings.TrimSpace(defect.Resolution) != "" {
			line += "；解决：" + defect.Resolution
		}
		b.add(line)
	}
}

func knowledgeAddPRs(b *knowledgeDraftBuilder, prs []knowledgePR, metrics []knowledgePRMetric) {
	if len(prs) == 0 && len(metrics) == 0 {
		return
	}
	b.add("## 关联 PR")
	for _, pr := range prs {
		b.add(fmt.Sprintf("- %s #%s %s %s", pr.Integration, pr.ExternalID, pr.Title, pr.URL))
	}
	for _, metric := range metrics {
		b.add(fmt.Sprintf("- %s #%d 状态=%s AI辅助=%t 变更行=%d 返工行=%d %s",
			metric.RepositoryName, metric.PRNumber, metric.State, metric.AIAssisted,
			metric.LinesChanged, metric.ReworkLines, metric.PRURL))
	}
}

func knowledgeAddReviews(b *knowledgeDraftBuilder, reviews []knowledgeReview, comments []knowledgeComment) {
	if len(reviews) == 0 && len(comments) == 0 {
		return
	}
	b.add("## 评审记录")
	for _, review := range reviews {
		b.add(fmt.Sprintf("- %s [%s] %s", review.Snapshot, review.Status, review.Findings))
	}
	for _, comment := range comments {
		b.add("- 评论：" + comment.Content)
	}
}

func knowledgeAddRetros(b *knowledgeDraftBuilder, retros []knowledgeRetro) {
	if len(retros) == 0 {
		return
	}
	b.add("## 复盘")
	for _, retro := range retros {
		b.add(fmt.Sprintf("- %s~%s：%s", retro.From, retro.To, retro.Summary))
		for _, line := range retro.Lines {
			b.add("  - " + line)
		}
	}
}

func knowledgeAddMissing(b *knowledgeDraftBuilder, missing []string) {
	if len(missing) == 0 {
		return
	}
	b.add("## 缺失说明")
	for _, key := range missing {
		b.add("- " + knowledgeMissingNote(key))
	}
}

func buildKnowledgeContent(item WorkItem, mat *knowledgeMaterial, missing []string) (string, bool, bool) {
	b := &knowledgeDraftBuilder{}
	b.add("## 事项")
	b.add("- 标题：" + item.Title)
	knowledgeAddItemFields(b, item)
	knowledgeAddDefects(b, mat.defects)
	knowledgeAddPRs(b, mat.prs, mat.metrics)
	knowledgeAddReviews(b, mat.reviews, mat.comments)
	knowledgeAddRetros(b, mat.retros)
	knowledgeAddMissing(b, missing)
	return b.sb.String(), b.redacted, b.truncated
}

func buildKnowledgeDraft(item WorkItem, mat *knowledgeMaterial) KnowledgeDraft {
	cleanTitle, titleTrunc, titleRed := codingContextText(strings.TrimSpace(item.Title), knowledgeTitleLimit)
	title, _, _ := codingContextText("事项经验："+cleanTitle, knowledgeTitleLimit)
	missing := knowledgeDraftMissing(item, mat)
	content, contentRed, contentTrunc := buildKnowledgeContent(item, mat, missing)
	sources := make([]KnowledgeSource, 0, len(mat.sources))
	for _, source := range mat.sources {
		cleanSource, _, _ := knowledgeSanitizeSource(source)
		sources = append(sources, cleanSource)
	}
	sourceURL := ""
	if len(mat.prs) > 0 {
		sourceURL, _, _ = codingContextText(mat.prs[0].URL, 1000)
	}
	key := fmt.Sprintf("%s:%d", item.ID, item.Revision)
	return KnowledgeDraft{
		Key: key, DraftKey: key, WorkItemID: item.ID, SourceRevision: item.Revision,
		Title: title, Category: knowledgeCategory(item, mat), Content: content,
		SourceURL: sourceURL, Sources: sources, Missing: missing, Editable: true,
		Redacted:  titleRed || contentRed || mat.redacted,
		Truncated: titleTrunc || contentTrunc || mat.truncated,
	}
}

func knowledgeSanitizeSource(source KnowledgeSource) (KnowledgeSource, bool, bool) {
	title, titleTrunc, titleRed := codingContextText(source.Title, knowledgeTitleLimit)
	url, urlTrunc, urlRed := codingContextText(source.URL, 1000)
	source.Title = title
	source.URL = url
	return source, titleTrunc || urlTrunc, titleRed || urlRed
}

type knowledgePreparedDraft struct {
	title     string
	category  string
	content   string
	sourceURL string
	sources   []KnowledgeSource
	redacted  bool
}

func normalizeKnowledgeDraft(draft KnowledgeDraftInput, workItemID string, expectedRevision int) (knowledgePreparedDraft, error) {
	if draft.WorkItemID != "" && draft.WorkItemID != workItemID {
		return knowledgePreparedDraft{}, ruleError(422, "草稿来源事项与请求不一致")
	}
	if draft.SourceRevision != nil && *draft.SourceRevision != expectedRevision {
		return knowledgePreparedDraft{}, ruleError(409, "源事项版本已过期，请重新预览后再发布")
	}
	title, titleRed := RedactCodingContextText(strings.TrimSpace(draft.Title))
	if title == "" || utf8.RuneCountInString(title) > knowledgeTitleLimit {
		return knowledgePreparedDraft{}, ruleError(422, "知识标题不能为空且不能超过 200 字")
	}
	content, contentRed := RedactCodingContextText(strings.TrimSpace(draft.Content))
	if content == "" || utf8.RuneCountInString(content) > knowledgeContentLimit {
		return knowledgePreparedDraft{}, ruleError(422, "知识内容不能为空且不能超过 20000 字")
	}
	category := strings.TrimSpace(draft.Category)
	if category == "" {
		category = "domain_rule"
	}
	category, categoryRed := RedactCodingContextText(category)
	if utf8.RuneCountInString(category) > 50 {
		return knowledgePreparedDraft{}, ruleError(422, "知识分类不能超过 50 字")
	}
	sourceURL, urlRed := RedactCodingContextText(strings.TrimSpace(draft.SourceURL))
	if utf8.RuneCountInString(sourceURL) > 1000 {
		return knowledgePreparedDraft{}, ruleError(422, "来源链接不能超过 1000 字")
	}
	return knowledgePreparedDraft{
		title: title, category: category, content: content, sourceURL: sourceURL,
		sources: draft.Sources, redacted: titleRed || contentRed || categoryRed || urlRed,
	}, nil
}

func (s *Store) knowledgeAllowedItems(ctx context.Context, q Querier, projectID, workItemID string) (map[string]bool, error) {
	rows, err := q.Query(ctx, `SELECT w.id::text FROM work_items w
		WHERE w.project_id=$1::uuid AND (w.id=$2::uuid OR EXISTS (
			SELECT 1 FROM work_item_links l
			WHERE (l.source_id=$2::uuid AND l.target_id=w.id) OR (l.target_id=$2::uuid AND l.source_id=w.id)))`,
		projectID, workItemID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	allowed := map[string]bool{workItemID: true}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		allowed[id] = true
	}
	return allowed, rows.Err()
}

func validateKnowledgeSources(ctx context.Context, q Querier, projectID, workItemID string, sources []KnowledgeSource, allowed map[string]bool) error {
	for _, source := range sources {
		if source.ProjectID != "" && source.ProjectID != projectID {
			return ruleError(422, "草稿来源包含跨项目资料")
		}
		if source.WorkItemID != "" && !allowed[source.WorkItemID] {
			return ruleError(422, "草稿来源不属于当前事项")
		}
		if source.ID == "" || !codingContextUUIDPattern.MatchString(source.ID) {
			continue
		}
		var sourceProject string
		err := q.QueryRow(ctx, `SELECT project_id::text FROM work_items WHERE id=$1::uuid`, source.ID).Scan(&sourceProject)
		if errors.Is(err, pgx.ErrNoRows) {
			continue
		}
		if err != nil {
			return err
		}
		if sourceProject != projectID || !allowed[source.ID] {
			return ruleError(422, "草稿来源不属于当前事项")
		}
	}
	return nil
}

func (s *Store) knowledgeExistingDuplicate(ctx context.Context, tx pgx.Tx, projectID string, draft knowledgePreparedDraft) (bool, error) {
	var existing string
	err := tx.QueryRow(ctx, `SELECT id::text FROM shared_contexts
		WHERE project_id=$1::uuid AND is_active=true
		AND (lower(btrim(title))=lower(btrim($2)) OR lower(btrim(content))=lower(btrim($3)))
		LIMIT 1`, projectID, draft.title, draft.content).Scan(&existing)
	if errors.Is(err, pgx.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return true, nil
}

func (s *Store) insertKnowledgeSharedContext(ctx context.Context, tx pgx.Tx, projectID string, p authz.Principal, draft knowledgePreparedDraft) (SharedContext, error) {
	row := tx.QueryRow(ctx, `INSERT INTO shared_contexts (
		id, portfolio_id, project_id, title, category, content, source_url, version,
		is_active, created_by, updated_by, created_at, updated_at)
		VALUES (gen_random_uuid(), NULL, $1::uuid, $2, $3, $4, $5, 1, true, $6::uuid, $6::uuid, now(), now())
		RETURNING `+sharedContextColumns,
		projectID, draft.title, draft.category, draft.content, draft.sourceURL, p.UserID)
	return scanSharedContext(row)
}

// PublishKnowledge validates explicit human confirmation, source revision and
// project edit permission, then atomically creates deduplicated shared contexts.
func (s *Store) PublishKnowledge(ctx context.Context, p authz.Principal, projectID, workItemID string, input KnowledgePublishInput) (KnowledgePublishResult, error) {
	if !input.Confirm {
		return KnowledgePublishResult{}, ruleError(422, "需要显式人工确认后发布")
	}
	if input.ExpectedRevision <= 0 {
		return KnowledgePublishResult{}, ruleError(422, "缺少源事项版本")
	}
	if len(input.Drafts) == 0 {
		return KnowledgePublishResult{}, ruleError(422, "缺少知识草稿")
	}
	if err := authz.EnsureProjectPermission(ctx, s.pool, p, &projectID, authz.ResourceProjects, authz.ActionEdit); err != nil {
		return KnowledgePublishResult{}, err
	}
	item, err := s.WorkItemByID(ctx, workItemID)
	if err != nil {
		return KnowledgePublishResult{}, err
	}
	if item.ProjectID == nil || *item.ProjectID != projectID {
		return KnowledgePublishResult{}, ruleError(422, "事项不属于当前项目")
	}
	if err := EnsureWorkItemAccess(ctx, s.pool, p.UserID, p.IsAdmin, item, authz.ActionView); err != nil {
		return KnowledgePublishResult{}, err
	}
	prepared := make([]knowledgePreparedDraft, 0, len(input.Drafts))
	for _, draft := range input.Drafts {
		entry, err := normalizeKnowledgeDraft(draft, workItemID, input.ExpectedRevision)
		if err != nil {
			return KnowledgePublishResult{}, err
		}
		prepared = append(prepared, entry)
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return KnowledgePublishResult{}, err
	}
	defer tx.Rollback(ctx)
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(hashtextextended($1, 0))`, "knowledge:"+projectID); err != nil {
		return KnowledgePublishResult{}, err
	}
	var revision int
	err = tx.QueryRow(ctx, `SELECT revision FROM work_items WHERE id=$1::uuid AND project_id=$2::uuid FOR SHARE`, workItemID, projectID).Scan(&revision)
	if errors.Is(err, pgx.ErrNoRows) {
		return KnowledgePublishResult{}, ruleError(404, "事项不存在")
	}
	if err != nil {
		return KnowledgePublishResult{}, err
	}
	if revision != input.ExpectedRevision {
		return KnowledgePublishResult{}, ruleError(409, "源事项版本已过期，请重新预览后再发布")
	}
	allowed, err := s.knowledgeAllowedItems(ctx, tx, projectID, workItemID)
	if err != nil {
		return KnowledgePublishResult{}, err
	}
	result := KnowledgePublishResult{
		ProjectID: projectID, WorkItemID: workItemID, SourceRevision: revision,
		Published: []SharedContext{}, SharedContexts: []SharedContext{},
	}
	for _, draft := range prepared {
		if err := validateKnowledgeSources(ctx, tx, projectID, workItemID, draft.sources, allowed); err != nil {
			return KnowledgePublishResult{}, err
		}
		duplicate, err := s.knowledgeExistingDuplicate(ctx, tx, projectID, draft)
		if err != nil {
			return KnowledgePublishResult{}, err
		}
		if duplicate {
			return KnowledgePublishResult{}, ruleError(409, "相同知识条目已发布")
		}
		created, err := s.insertKnowledgeSharedContext(ctx, tx, projectID, p, draft)
		if err != nil {
			return KnowledgePublishResult{}, err
		}
		result.Published = append(result.Published, created)
		result.SharedContexts = append(result.SharedContexts, created)
		result.Redacted = result.Redacted || draft.redacted
	}
	if err := tx.Commit(ctx); err != nil {
		return KnowledgePublishResult{}, err
	}
	result.Count = len(result.Published)
	if len(result.Published) > 0 {
		first := result.Published[0]
		result.ID = first.ID
		result.Title = first.Title
		result.Category = first.Category
		result.Content = first.Content
		result.SourceURL = first.SourceURL
		result.Version = first.Version
		result.IsActive = first.IsActive
	}
	return result, nil
}
