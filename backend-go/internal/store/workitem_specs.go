package store

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

type ExtraSpecInput struct {
	RuleID  *string        `json:"rule_id"`
	Given   string         `json:"given_clause"`
	When    string         `json:"when_clause"`
	Then    string         `json:"then_clause"`
	Type    string         `json:"assertion_type"`
	Payload map[string]any `json:"assertion_payload"`
	Auto    bool           `json:"auto_verifiable"`
	Method  *string        `json:"verification_method"`
}

type ExtraSpecGuard struct {
	Revision  int    `json:"expected_work_item_revision"`
	Hash      string `json:"expected_rule_set_hash"`
	Operation string `json:"operation_id"`
}

var specDigestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
var specCheckID = regexp.MustCompile(`^[a-zA-Z0-9_-]{1,100}$`)
var specAPIPath = regexp.MustCompile(`^/([^/\\\s][^\\\s]*)?$`)

func specError(detail string) error { return RuleError{Status: 422, Detail: detail} }

func (input *ExtraSpecInput) validate() error {
	if input.RuleID != nil {
		var id pgtype.UUID
		if err := id.Scan(*input.RuleID); err != nil || !id.Valid {
			return specError("rule_id 无效")
		}
		normalized := id.String()
		input.RuleID = &normalized
	}
	if input.Type == "" {
		input.Type = "manual_observation"
	}
	automatic := input.Type != "manual_observation"
	if input.Method != nil && *input.Method != "manual" && *input.Method != "automated" {
		return specError("verification_method 无效")
	}
	if !automatic && (input.Auto || input.Method != nil && *input.Method == "automated") {
		return specError("automatic verification requires a machine-readable assertion_type")
	}
	if strings.TrimSpace(input.Then) == "" {
		return specError("executable spec requires a non-empty then_clause")
	}
	for _, clause := range []string{input.Given, input.When, input.Then} {
		if utf8.RuneCountInString(strings.TrimSpace(clause)) > 500 {
			return specError("规约语句最多 500 字符")
		}
	}
	payload := input.Payload
	switch input.Type {
	case "manual_observation":
		if payload == nil {
			return nil
		}
		value, ok := payload["instructions"].(string)
		if ok && value != "" && len(payload) == 1 {
			return nil
		}
	case "regex_output":
		if payload == nil {
			return nil
		}
		value, ok := payload["pattern"].(string)
		if ok && value != "" && len(payload) == 1 {
			if _, err := regexp.Compile(value); err == nil {
				return nil
			}
		}
	case "api_contract":
		if payload == nil {
			return nil
		}
		if _, ok := payload["method"]; !ok {
			payload["method"] = "GET"
		}
		method, _ := payload["method"].(string)
		path, _ := payload["path"].(string)
		code, ok := payload["expected"].(float64)
		if ok && code >= 100 && code <= 599 && float64(int(code)) == code && len(payload) == 3 && specAPIPath.MatchString(path) {
			switch method {
			case "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS":
				return nil
			}
		}
	case "unit_test":
		if payload == nil {
			return nil
		}
		id, _ := payload["check_id"].(string)
		ids, _ := payload["test_ids"].([]any)
		if len(payload) == 2 && specCheckID.MatchString(id) && len(ids) > 0 {
			for _, value := range ids {
				str, ok := value.(string)
				if !ok || str == "" {
					return specError("test_ids 必须是非空字符串列表")
				}
			}
			return nil
		}
	default:
		return specError("assertion_type 无效")
	}
	return specError("assertion_payload 无效")
}

func specContent(given, when, then, kind string, payload any, method string) map[string]any {
	return map[string]any{"given": given, "when": when, "then": then, "type": kind, "payload": payload, "verification_method": method}
}

func loadExtraSpecSet(ctx context.Context, tx pgx.Tx, item WorkItem, operation *string) (WikiObject, error) {
	specs, err := wikiMany(ctx, tx, `SELECT to_jsonb(e)-'created_at'-'updated_at' FROM executable_specs e WHERE work_item_id=$1::uuid ORDER BY rule_id`, item.ID)
	if err != nil {
		return nil, err
	}
	entries := make([]map[string]any, 0, len(specs))
	for _, spec := range specs {
		spec["verification_unavailable_reason"] = nil
		if spec["verification_method"] == "automated" {
			spec["verification_unavailable_reason"] = "unsupported:" + spec["assertion_type"].(string)
			if spec["assertion_payload"] == nil {
				spec["verification_unavailable_reason"] = "missing_assertion_payload"
			}
		}
		hash := spec["content_hash"]
		if hash == nil {
			hash, err = snapshotHash(specContent(spec["given_clause"].(string), spec["when_clause"].(string), spec["then_clause"].(string), spec["assertion_type"].(string), spec["assertion_payload"], spec["verification_method"].(string)))
			if err != nil {
				return nil, err
			}
		}
		entries = append(entries, map[string]any{"rule_id": spec["rule_id"], "rule_version": spec["rule_version"], "content_hash": hash})
	}
	raw, err := json.Marshal(entries)
	if err != nil {
		return nil, err
	}
	hash := sha256.Sum256(raw)
	return WikiObject{"work_item_id": item.ID, "work_item_revision": item.Revision, "rule_set_hash": hex.EncodeToString(hash[:]), "legacy_acceptance_criteria": item.AcceptanceCriteria, "specs": specs, "operation_id": operation}, nil
}

func (s *Store) ExtraSpecSet(ctx context.Context, p authz.Principal, id string) (WikiObject, error) {
	tx, err := s.pool.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.RepeatableRead, AccessMode: pgx.ReadOnly})
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	item, err := extraLinkEndpoint(ctx, tx, p, id, authz.ActionView)
	if err != nil {
		return nil, err
	}
	result, err := loadExtraSpecSet(ctx, tx, item, nil)
	if err != nil {
		return nil, err
	}
	return result, tx.Commit(ctx)
}

func (s *Store) MutateExtraSpecs(ctx context.Context, p authz.Principal, id, rule string, guard ExtraSpecGuard, inputs []ExtraSpecInput, passed *bool) (WikiObject, error) {
	if guard.Revision < 1 || !specDigestPattern.MatchString(guard.Hash) || guard.Operation == "" || utf8.RuneCountInString(guard.Operation) > 100 {
		return nil, specError("规约版本或 operation_id 无效")
	}
	request := map[string]any{"expected_work_item_revision": guard.Revision, "expected_rule_set_hash": guard.Hash}
	if rule == "" {
		if inputs == nil || len(inputs) > 200 {
			return nil, specError("specs 必须是最多 200 条规则的数组")
		}
		normalized := make([]map[string]any, 0, len(inputs))
		for i := range inputs {
			input := &inputs[i]
			if err := input.validate(); err != nil {
				return nil, err
			}
			normalized = append(normalized, map[string]any{"rule_id": input.RuleID, "given_clause": input.Given, "when_clause": input.When, "then_clause": input.Then, "assertion_type": input.Type, "assertion_payload": input.Payload, "auto_verifiable": input.Auto, "verification_method": input.Method})
		}
		request["action"], request["specs"] = "replace", normalized
	} else {
		if passed == nil {
			return nil, specError("passed 必须是布尔值")
		}
		request["action"], request["rule_id"], request["passed"] = "manual_verification", rule, *passed
	}
	hash, err := snapshotHash(request)
	if err != nil {
		return nil, err
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx)
	var locked string
	err = tx.QueryRow(ctx, `SELECT id::text FROM work_items WHERE id=$1::uuid FOR UPDATE`, id).Scan(&locked)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	item, err := extraLinkEndpoint(ctx, tx, p, id, authz.ActionEdit)
	if err != nil {
		return nil, err
	}
	if rule != "" {
		var kind string
		if err = tx.QueryRow(ctx, `SELECT user_kind FROM users WHERE id=$1::uuid`, p.UserID).Scan(&kind); err != nil {
			return nil, err
		}
		if kind != "human" {
			return nil, RuleError{Status: 403, Detail: "自动化身份不能提交人工规约确认"}
		}
	}
	var priorHash string
	var replay WikiObject
	err = tx.QueryRow(ctx, `SELECT request_hash,response_payload FROM work_item_spec_operations WHERE work_item_id=$1::uuid AND operation_id=$2`, id, guard.Operation).Scan(&priorHash, &replay)
	if err == nil {
		if priorHash != hash {
			return nil, RuleError{Status: 409, Detail: "operation_id 已用于不同请求"}
		}
		return replay, tx.Commit(ctx)
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return nil, err
	}
	current, err := loadExtraSpecSet(ctx, tx, item, &guard.Operation)
	if err != nil {
		return nil, err
	}
	if item.Revision != guard.Revision || current["rule_set_hash"] != guard.Hash {
		return nil, RuleError{Status: 409, Detail: "事项或规约版本已更新，请刷新后重试"}
	}
	specs := current["specs"].([]WikiObject)
	existing := make(map[string]WikiObject, len(specs))
	for _, spec := range specs {
		existing[spec["rule_id"].(string)] = spec
	}
	action := "work_item.specs_replace"
	fields := []string{"executable_specs"}
	audit := map[string]any{"operation_id": guard.Operation}
	changed := false
	if rule == "" {
		changed, err = replaceExtraSpecRules(ctx, tx, item.ID, inputs, existing)
	} else {
		spec, ok := existing[rule]
		if !ok {
			return nil, RuleError{Status: 404, Detail: "规约规则不存在"}
		}
		if spec["verification_method"] != "manual" {
			return nil, specError("自动规约必须由绑定规则版本的执行回执验证")
		}
		if spec["content_hash"] == nil {
			return nil, specError("旧版规约须先重新版本化")
		}
		status := "failed"
		if *passed {
			status = "passed"
		}
		_, err = tx.Exec(ctx, `UPDATE executable_specs SET status=$2,last_verified_at=now() AT TIME ZONE 'UTC',updated_at=now() WHERE rule_id=$1::uuid`, rule, status)
		changed = true
		action = "work_item.spec.manual_verification"
		fields = []string{"executable_specs." + rule + ".status"}
		audit["rule_id"], audit["rule_version"], audit["passed"] = rule, spec["rule_version"], *passed
	}
	if err != nil {
		return nil, err
	}
	if changed {
		before := item.Revision
		if err = tx.QueryRow(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid RETURNING revision`, id).Scan(&item.Revision); err != nil {
			return nil, err
		}
		current, err = loadExtraSpecSet(ctx, tx, item, &guard.Operation)
		if err != nil {
			return nil, err
		}
		audit["rule_set_hash"] = current["rule_set_hash"]
		if rule == "" {
			audit["rule_count"] = len(inputs)
		}
		if err = s.insertAudit(ctx, tx, p.UserID, action, id, auditPayload{Entrypoint: "http", FromStatus: &item.Status, ToStatus: &item.Status, BeforeRevision: &before, AfterRevision: &item.Revision, ChangedFields: fields, Extra: audit}); err != nil {
			return nil, err
		}
	}
	_, err = tx.Exec(ctx, `INSERT INTO work_item_spec_operations(id,work_item_id,operation_id,request_hash,response_payload) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::json)`, id, guard.Operation, hash, current)
	if err != nil {
		return nil, err
	}
	return current, tx.Commit(ctx)
}

func replaceExtraSpecRules(ctx context.Context, tx pgx.Tx, id string, inputs []ExtraSpecInput, existing map[string]WikiObject) (bool, error) {
	seen := make(map[string]bool, len(inputs))
	changed := len(inputs) != len(existing)
	for _, input := range inputs {
		var rule string
		if input.RuleID != nil {
			rule = *input.RuleID
		} else if err := tx.QueryRow(ctx, `SELECT gen_random_uuid()::text`).Scan(&rule); err != nil {
			return false, err
		}
		if seen[rule] {
			return false, specError("同一规则集不能重复使用 rule_id")
		}
		seen[rule] = true
		method := "automated"
		if input.Type == "manual_observation" {
			method = "manual"
		}
		if input.Method != nil {
			method = *input.Method
		}
		given, when, then := strings.TrimSpace(input.Given), strings.TrimSpace(input.When), strings.TrimSpace(input.Then)
		content := specContent(given, when, then, input.Type, input.Payload, method)
		content["schema"] = 1
		hash, err := snapshotHash(content)
		if err != nil {
			return false, err
		}
		if prior, ok := existing[rule]; ok && prior["content_hash"] == hash {
			continue
		}
		tag, err := tx.Exec(ctx, `INSERT INTO executable_specs AS e(id,work_item_id,rule_id,given_clause,when_clause,then_clause,assertion_type,assertion_payload,auto_verifiable,verification_method,content_hash,status,created_at,updated_at) VALUES(gen_random_uuid(),$1::uuid,$2::uuid,$3,$4,$5,$6,$7::json,false,$8,$9,'unverified',now(),now()) ON CONFLICT(rule_id) DO UPDATE SET given_clause=excluded.given_clause,when_clause=excluded.when_clause,then_clause=excluded.then_clause,assertion_type=excluded.assertion_type,assertion_payload=excluded.assertion_payload,auto_verifiable=false,verification_method=excluded.verification_method,content_hash=excluded.content_hash,rule_version=e.rule_version+1,status='unverified',last_verified_at=NULL,updated_at=now() WHERE e.work_item_id=excluded.work_item_id`, id, rule, given, when, then, input.Type, input.Payload, method, hash)
		if err != nil {
			return false, err
		}
		if tag.RowsAffected() == 0 {
			return false, RuleError{Status: 409, Detail: "rule_id 已属于另一事项"}
		}
		changed = true
	}
	for rule := range existing {
		if !seen[rule] {
			if _, err := tx.Exec(ctx, `DELETE FROM executable_specs WHERE work_item_id=$1::uuid AND rule_id=$2::uuid`, id, rule); err != nil {
				return false, err
			}
		}
	}
	return changed, nil
}
