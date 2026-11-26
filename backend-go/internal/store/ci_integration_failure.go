package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
)

// syncCIFailure updates the triage item for a required check using its publication-scoped source key. It locks the project before allocating a new item number.
func syncCIFailure(ctx context.Context, tx pgx.Tx, d IntegrationDelivery, repo string, pr int, b CIBuildStatus) error {
	required, err := ciFailureRequiredCheck(d.Config, b.CheckName)
	if err != nil || !required {
		return err
	}
	var publication, item, reporter, state, revision string
	var number int
	var conclusion, details *string
	err = tx.QueryRow(ctx, `SELECT p.id,w.id,w.reporter_id,a.check_status,a.head_sha,a.attempt_number,a.conclusion,a.details_url
 FROM delivery_check_attempts a JOIN delivery_publication_intents p ON p.id=a.publication_intent_id
 JOIN delivery_artifacts artifact ON artifact.id=p.artifact_id JOIN work_items w ON w.id=artifact.work_item_id AND w.project_id=p.project_id
 WHERE a.integration_id=$1 AND a.repository_id=$2 AND a.pull_request_number=$3 AND a.head_sha=lower($4) AND a.check_name=$5
 AND a.head_sha=lower(p.head_revision)
 ORDER BY a.provider_created_at DESC NULLS LAST,a.attempt_number DESC,a.provider_updated_at DESC NULLS LAST,a.created_at DESC,a.provider_run_id DESC LIMIT 1`, d.Integration, repo, pr, b.Commit, b.CheckName).Scan(&publication, &item, &reporter, &state, &revision, &number, &conclusion, &details)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil
	}
	if err != nil {
		return err
	}
	if state != "completed" || conclusion == nil {
		return nil
	}
	key := "ci:" + publication + ":" + ciPublicationUUID5(publication, b.CheckName)
	if *conclusion == "success" {
		_, err := tx.Exec(ctx, `UPDATE work_items SET status='done',updated_at=now() WHERE source_key=$1 AND status NOT IN ('done','closed')`, key)
		return err
	}
	if !slices.Contains([]string{"failure", "failed", "timed_out", "action_required"}, *conclusion) {
		return nil
	}
	link := "provider 未提供链接"
	if details != nil && *details != "" {
		link = *details
	}
	description := fmt.Sprintf("必需 CI 检查失败。\nWork Item: %s\nPR: %d\nHead SHA: %s\n检查: %s\nAttempt: %d\n详情: %s", item, pr, revision, b.CheckName, number, link)
	title := "CI 检查失败: " + b.CheckName
	if _, err := tx.Exec(ctx, `SELECT 1 FROM projects WHERE id=$1 FOR UPDATE`, d.Project); err != nil {
		return err
	}
	tag, err := tx.Exec(ctx, `UPDATE work_items SET title=left($2,500),description=$3,status=CASE WHEN status IN ('done','closed') THEN 'needs_triage' ELSE status END,updated_at=now() WHERE source_key=$1`, key, title, description)
	if err != nil || tag.RowsAffected() != 0 {
		return err
	}
	var allocated int
	if err := tx.QueryRow(ctx, `UPDATE projects SET next_work_item_number=next_work_item_number+1 WHERE id=$1 RETURNING next_work_item_number-1`, d.Project).Scan(&allocated); err != nil {
		return err
	}
	var tail string
	if err := tx.QueryRow(ctx, `SELECT COALESCE(max(rank),'') FROM work_items WHERE project_id=$1`, d.Project).Scan(&tail); err != nil {
		return err
	}
	rank, err := IncrementRank(tail)
	if err != nil {
		return err
	}
	var bug string
	err = tx.QueryRow(ctx, `INSERT INTO work_items(id,project_id,number,rank,type,title,description,status,priority,severity,reporter_id,source_key,clarification_questions,revision)
 VALUES(gen_random_uuid(),$1,$2,$3,'bug',left($4,500),$5,'needs_triage','high','major',$6,$7,'[]',1) RETURNING id`, d.Project, allocated, rank, title, description, reporter, key).Scan(&bug)
	if err != nil {
		return err
	}
	_, err = tx.Exec(ctx, `INSERT INTO work_item_key_aliases(id,key,work_item_id) VALUES(gen_random_uuid(),'CI-'||upper(left(replace(gen_random_uuid()::text,'-',''),12)),$1)`, bug)
	return err
}

func ciFailureRequiredCheck(rawConfig *string, check string) (bool, error) {
	var config map[string]any
	if rawConfig == nil {
		return false, nil
	}
	if err := json.Unmarshal([]byte(*rawConfig), &config); err != nil {
		return false, err
	}
	if raw, exists := config["required_checks"]; exists {
		names, ok := raw.([]any)
		if !ok || len(names) == 0 || len(names) > 100 {
			return false, errors.New("required_checks_invalid")
		}
		seen := make(map[string]bool)
		for _, value := range names {
			name := strings.TrimSpace(integrationText(value))
			if name == "" || len([]rune(name)) > 255 || seen[name] {
				return false, errors.New("required_checks_invalid")
			}
			seen[name] = true
		}
		if !seen[check] {
			return false, nil
		}
	} else {
		return false, nil
	}
	return true, nil
}
