package store

import (
	"context"
	"html"
	"regexp"
	"sort"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
)

// CommentEmailConfig carries only enqueue settings; SMTP delivery belongs to the outbox worker.
type CommentEmailConfig struct {
	Enabled    bool
	AppBaseURL string
}

var commentMentionPattern = regexp.MustCompile(`@\[([^\]\n]+)\]\(user:([0-9a-fA-F]{32}|[0-9a-fA-F-]{36})\)`)
var commentUUIDHex = regexp.MustCompile(`^[0-9a-f]{32}$`)

// ExtractCommentMentionIDs extracts referenced user IDs from comment text.
func ExtractCommentMentionIDs(text string) []string {
	result := []string{}
	seen := map[string]bool{}
	for _, m := range commentMentionPattern.FindAllStringSubmatch(text, -1) {
		hex := strings.ToLower(strings.ReplaceAll(m[2], "-", ""))
		if !commentUUIDHex.MatchString(hex) {
			continue
		}
		id := hex[:8] + "-" + hex[8:12] + "-" + hex[12:16] + "-" + hex[16:20] + "-" + hex[20:]
		if !seen[id] {
			result = append(result, id)
			seen[id] = true
		}
	}
	return result
}
func commentMentions(ctx context.Context, q Querier, text, project string) (map[string]bool, error) {
	result := map[string]bool{}
	for _, id := range ExtractCommentMentionIDs(text) {
		var member bool
		err := q.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM project_members WHERE project_id=$1::uuid AND user_id=$2::uuid UNION ALL SELECT 1 FROM projects WHERE id=$1::uuid AND owner_id=$2::uuid)`, project, id).Scan(&member)
		if err != nil {
			return nil, err
		}
		if member {
			result[id] = true
		}
	}
	return result, nil
}
func commentChannelEnabled(ctx context.Context, q Querier, user, event, project, channel string) (bool, error) {
	rows, err := q.Query(ctx, `SELECT enabled,channels FROM notification_preferences WHERE user_id=$1::uuid AND event_type=$2 AND (project_id IS NULL OR project_id=$3::uuid) ORDER BY enabled ASC,project_id DESC NULLS LAST`, user, event, project)
	if err != nil {
		return false, err
	}
	defer rows.Close()
	for rows.Next() {
		var enabled bool
		var channels *string
		if err := rows.Scan(&enabled, &channels); err != nil {
			return false, err
		}
		if !enabled {
			return false, nil
		}
		if channels == nil || *channels == "" {
			return true, nil
		}
		for _, c := range strings.Split(*channels, ",") {
			if strings.TrimSpace(c) == channel {
				return true, nil
			}
		}
		return false, nil
	}
	return true, rows.Err()
}
func commentActorName(user User) string {
	if user.FullName != nil && *user.FullName != "" {
		return *user.FullName
	}
	return user.Username
}

// commentCreateEffects records the activity and notifications associated with a new comment in the caller's transaction.
func commentCreateEffects(ctx context.Context, tx pgx.Tx, user User, project string, c Comment, email CommentEmailConfig) error {
	mentioned, err := commentMentions(ctx, tx, c.Content, project)
	if err != nil {
		return err
	}
	ids := map[string]bool{user.ID: true}
	for id := range mentioned {
		ids[id] = true
	}
	for _, id := range commentSortedIDs(ids) {
		if _, err = tx.Exec(ctx, `INSERT INTO watches(id,user_id,entity_type,entity_id,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,'work_item',$2::uuid,now(),now()) ON CONFLICT(user_id,entity_type,entity_id) DO NOTHING`, id, c.EntityID); err != nil {
			return err
		}
	}
	rows, err := tx.Query(ctx, `SELECT user_id::text FROM watches WHERE entity_type='work_item' AND entity_id=$1::uuid`, c.EntityID)
	if err != nil {
		return err
	}
	watchers := []string{}
	for rows.Next() {
		var id string
		if err := rows.Scan(&id); err != nil {
			rows.Close()
			return err
		}
		watchers = append(watchers, id)
	}
	err = rows.Err()
	rows.Close()
	if err != nil {
		return err
	}
	sort.Strings(watchers)
	name := commentActorName(user)
	runes := []rune(c.Content)
	if len(runes) > 200 {
		runes = runes[:200]
	}
	for _, id := range watchers {
		if id == user.ID || mentioned[id] {
			continue
		}
		enabled, err := commentChannelEnabled(ctx, tx, id, "comment.added", project, "in_app")
		if err != nil {
			return err
		}
		if !enabled {
			continue
		}
		if err := commentNotify(ctx, tx, project, id, "comment.added", name+" 评论了「"+c.EntityType+"」", name+"："+string(runes), "新评论", c, email); err != nil {
			return err
		}
	}
	return commentMentionEffects(ctx, tx, user, project, c, "", email)
}
func commentSortedIDs(ids map[string]bool) []string {
	out := make([]string, 0, len(ids))
	for id := range ids {
		out = append(out, id)
	}
	sort.Strings(out)
	return out
}
func commentMentionEffects(ctx context.Context, tx pgx.Tx, user User, project string, c Comment, old string, email CommentEmailConfig) error {
	before, err := commentMentions(ctx, tx, old, project)
	if err != nil {
		return err
	}
	after, err := commentMentions(ctx, tx, c.Content, project)
	if err != nil {
		return err
	}
	name := commentActorName(user)
	for _, id := range commentSortedIDs(after) {
		if before[id] || id == user.ID {
			continue
		}
		if err := commentNotify(ctx, tx, project, id, "mention.added", name+" 提及了你", name+" 在「评论」中提及了你", "提及", c, email); err != nil {
			return err
		}
	}
	return nil
}
func commentNotify(ctx context.Context, tx pgx.Tx, project, user, event, title, message, prefix string, c Comment, email CommentEmailConfig) error {
	var notification string
	err := tx.QueryRow(ctx, `INSERT INTO notifications(id,project_id,channel_id,recipient_id,title,message,status,provider_response,sent_at,mention_context,related_entity_type,related_entity_id,created_at,updated_at)
 SELECT gen_random_uuid(),$1::uuid,ch.id,$2::uuid,$3,$4,'sent',CASE WHEN ch.id IS NULL THEN 'delivered in-app without explicit channel' ELSE 'delivered via in_app:'||ch.name END,now(),$5,$6,$7::uuid,now(),now()
 FROM (SELECT 1) seed LEFT JOIN LATERAL (SELECT id,name FROM notification_channels WHERE project_id=$1::uuid AND channel_type='in_app' AND is_active=true LIMIT 1) ch ON true RETURNING id::text`, project, user, title, message, event, c.EntityType, c.EntityID).Scan(&notification)
	if err != nil || !email.Enabled {
		return err
	}
	enabled, err := commentChannelEnabled(ctx, tx, user, event, project, "email")
	if err != nil || !enabled {
		return err
	}
	var address string
	if err = tx.QueryRow(ctx, `SELECT email FROM users WHERE id=$1::uuid`, user).Scan(&address); err != nil {
		return err
	}
	if strings.TrimSpace(address) == "" {
		return nil
	}
	link := ""
	if c.EntityType == "work_item" {
		var key *string
		var number *int
		err = tx.QueryRow(ctx, `SELECT p.key,w.number FROM work_items w LEFT JOIN projects p ON p.id=w.project_id WHERE w.id=$1::uuid`, c.EntityID).Scan(&key, &number)
		if err != nil {
			return err
		}
		if key != nil && number != nil {
			link = "/browse/" + *key + "-" + strconv.Itoa(*number)
		}
	}
	text, body := renderCommentEmail(prefix, title, message, link, email.AppBaseURL)
	_, err = tx.Exec(ctx, `INSERT INTO email_outbox(id,notification_id,recipient,subject,body_html,body_text,status,attempts,next_attempt_at,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4,$5,'pending',0,now(),now(),now())`, notification, address, "[RDTools] "+prefix+"："+title, body, text)
	return err
}
func renderCommentEmail(prefix, title, message, link, base string) (string, string) {
	base = strings.TrimRight(base, "/")
	url := base + link
	if strings.HasPrefix(link, "http://") || strings.HasPrefix(link, "https://") {
		url = link
	}
	prefs := base + "/notifications"
	text := prefix + "：" + title + "\n\n" + message + "\n\n查看详情：" + url + "\n通知偏好设置：" + prefs + "\n\n本邮件由 RDTools 自动发送，请勿直接回复。"
	esc := func(s string) string {
		return strings.ReplaceAll(strings.ReplaceAll(html.EscapeString(s), "&#39;", "&#x27;"), "&#34;", "&quot;")
	}
	body := `<!DOCTYPE html>
<html lang="zh-CN">
  <body style="font-family: -apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif; color: #1f2937; margin: 0; padding: 24px; background: #f9fafb;">
    <div style="max-width: 560px; margin: 0 auto; background: #ffffff; border-radius: 8px; padding: 24px;">
      <p style="margin: 0 0 4px; font-size: 13px; color: #6b7280;">` + esc(prefix) + `</p>
      <h1 style="margin: 0 0 16px; font-size: 18px;">` + esc(title) + `</h1>
      <div style="font-size: 14px; line-height: 1.6;">` + strings.ReplaceAll(esc(message), "\n", "<br/>") + `</div>
      <p style="margin: 24px 0 8px;">
        <a href="` + esc(url) + `" style="color: #2563eb;">查看详情</a>
        &nbsp;·&nbsp;
        <a href="` + esc(prefs) + `" style="color: #6b7280;">通知偏好设置</a>
      </p>
      <p style="margin: 16px 0 0; font-size: 12px; color: #9ca3af;">本邮件由 RDTools 自动发送，请勿直接回复。</p>
    </div>
  </body>
</html>`
	return text, body
}
