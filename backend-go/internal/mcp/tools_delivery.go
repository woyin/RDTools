package mcp

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/woyin/RDTools/backend-go/internal/store"
)

func specHash(value any) (string, error) {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	if err := enc.Encode(value); err != nil {
		return "", err
	}
	return fmt.Sprintf("%x", sha256.Sum256(bytes.TrimSuffix(buf.Bytes(), []byte("\n")))), nil
}

type deliverySpecs struct {
	Item  map[string]any
	Specs []map[string]any
	Hash  string
}

func readDeliverySpecs(ctx context.Context, q store.Querier, id string, lock bool) (deliverySpecs, error) {
	var state deliverySpecs
	query := `SELECT jsonb_build_object('id',id,'title',title,'status',status,'description',description,'project_id',project_id,'acceptance_criteria',acceptance_criteria,'revision',revision,'target_repository_id',target_repository_id) FROM work_items WHERE id=$1`
	if lock {
		query += " FOR UPDATE"
	}
	if err := q.QueryRow(ctx, query, id).Scan(&state.Item); err != nil {
		return state, err
	}
	err := q.QueryRow(ctx, `SELECT COALESCE(json_agg(to_jsonb(w)-'created_at'-'updated_at' ORDER BY w.created_at,w.rule_id),'[]') FROM executable_specs w WHERE work_item_id=$1`, id).Scan(&state.Specs)
	if err != nil {
		return state, err
	}
	entries := make([]map[string]any, 0, len(state.Specs))
	for _, spec := range state.Specs {
		digest := spec["content_hash"]
		if digest == nil || digest == "" {
			digest, err = specHash(map[string]any{"given": spec["given_clause"], "when": spec["when_clause"], "then": spec["then_clause"], "type": spec["assertion_type"], "payload": spec["assertion_payload"], "verification_method": spec["verification_method"]})
			if err != nil {
				return state, err
			}
		}
		entries = append(entries, map[string]any{"rule_id": spec["rule_id"], "rule_version": spec["rule_version"], "content_hash": digest})
		spec["verification_unavailable_reason"] = nil
		if spec["verification_method"] == "automated" {
			kind := spec["assertion_type"].(string)
			switch {
			case spec["assertion_payload"] == nil:
				spec["verification_unavailable_reason"] = "missing_assertion_payload"
			default:
				spec["verification_unavailable_reason"] = "unsupported:" + kind
			}
		}
	}
	state.Hash, err = specHash(entries)
	return state, err
}

func (s *Server) registerDeliveryTools() {
	access := func(resource, action string) ToolPolicy {
		return object(resource, action, "work_items", "work_item_id")
	}
	s.register("get_executable_task_brief", "获取可执行任务简报。", "!work_item_id", access("work_items", "view"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		state, err := readDeliverySpecs(ctx, s.db, argString(a, "work_item_id"), false)
		if err != nil {
			return "", err
		}
		passed, failed, auto := 0, 0, 0
		specs := make([]map[string]any, 0, len(state.Specs))
		for _, row := range state.Specs {
			if row["status"] == "passed" {
				passed++
			}
			if row["status"] == "failed" {
				failed++
			}
			if row["auto_verifiable"] == true {
				auto++
			}
			spec := map[string]any{}
			for _, key := range strings.Fields("rule_id rule_version content_hash assertion_type assertion_payload verification_method verification_unavailable_reason auto_verifiable status") {
				spec[key] = row[key]
			}
			for _, clause := range []string{"given", "when", "then"} {
				spec[clause] = row[clause+"_clause"]
			}
			specs = append(specs, spec)
		}
		total := len(specs)
		briefItem := map[string]any{}
		for _, key := range strings.Fields("id title status description project_id acceptance_criteria") {
			briefItem[key] = state.Item[key]
		}
		return jsonText(map[string]any{"ok": true, "task_brief": map[string]any{"work_item": briefItem, "work_item_revision": state.Item["revision"], "rule_set_hash": state.Hash, "legacy_acceptance_criteria": state.Item["acceptance_criteria"], "executable_specs": specs, "dod_summary": map[string]any{"total": total, "passed": passed, "failed": failed, "unverified": total - passed - failed, "auto_verifiable": auto, "all_passed": total > 0 && passed == total}}})
	})
	const mutation = "!work_item_id !expected_work_item_revision:int !expected_rule_set_hash !operation_id"
	s.register("replace_executable_task_specs", "替换事项的可执行规约。", mutation+" !specs:objects", access("work_items", "edit"), s.mutateDeliverySpecs)
	s.register("confirm_manual_executable_spec", "人工确认可执行规约。", mutation+" !rule_id !passed:boolean", access("work_items", "edit"), s.mutateDeliverySpecs)
	s.register("emit_delivery_evidence", "保存待审核的交付证据。", "!work_item_id !diff_content !commit_hash !operation_id test_summary:= base_revision", access("code_agent", "create"), s.emitDeliveryEvidence)
}

func (s *Server) emitDeliveryEvidence(ctx context.Context, i Identity, a Arguments) (string, error) {
	id := uuidValue(a["work_item_id"])
	if err := s.authorize(ctx, i, object("work_items", "view", "work_items", "work_item_id"), a); err != nil {
		return "", err
	}
	state, err := readDeliverySpecs(ctx, s.db, id, false)
	if err != nil {
		return "", err
	}
	project, _ := state.Item["project_id"].(string)
	if project == "" {
		return "", errors.New("交付证据必须关联项目")
	}
	root := s.options.ArtifactRoot
	if root == "" {
		root = "./uploads/delivery_artifacts"
	}
	binding := map[string]any{"work_item_id": id, "work_item_revision": state.Item["revision"], "rule_set_hash": state.Hash}
	version, err := specHash(binding)
	if err != nil {
		return "", err
	}
	binding["test_summary"] = a["test_summary"]
	binding["review_state"] = "pending_review"
	binding["source"] = "mcp"
	receipt, err := s.db.StoreDeliveryArtifact(ctx, i.Principal, root, store.DeliveryArtifactInput{Project: project, WorkItem: &id, InputVersion: &version, Attempt: 1, Kind: "change_snapshot", Trust: "self_reported", Operation: optionalString(a, "operation_id"), Base: optionalString(a, "base_revision"), Head: optionalString(a, "commit_hash"), Content: []byte(argString(a, "diff_content")), Manifest: binding})
	if err != nil {
		return "", err
	}
	return jsonText(map[string]any{"ok": true, "artifact": map[string]any{"id": receipt.ID, "sha256": receipt.Digest, "size_bytes": receipt.Size, "head_revision": a["commit_hash"], "operation_id": strings.TrimSpace(argString(a, "operation_id")), "trust_source": "self_reported", "input_version": version, "review_state": "pending_review"}})
}

var ruleHashPattern = regexp.MustCompile("^[0-9a-f]{64}$")

// mutateDeliverySpecs applies a version-checked change and records its idempotent response within one transaction.
func (s *Server) mutateDeliverySpecs(ctx context.Context, i Identity, a Arguments) (string, error) {
	id := uuidValue(a["work_item_id"])
	operation := argString(a, "operation_id")
	revision := a["expected_work_item_revision"].(float64)
	if revision < 1 || !ruleHashPattern.MatchString(argString(a, "expected_rule_set_hash")) || strings.TrimSpace(operation) == "" || utf8.RuneCountInString(operation) > 100 {
		return "", errors.New("无效的规约版本或 operation_id")
	}
	request := pick(a, "expected_work_item_revision expected_rule_set_hash specs rule_id passed")
	manual := a["passed"] != nil && a["specs"] == nil
	request["action"] = "replace"
	if manual {
		request["action"] = "manual_verification"
	}
	hash, err := specHash(request)
	if err != nil {
		return "", err
	}
	tx, err := s.db.Begin(ctx)
	if err != nil {
		return "", err
	}
	defer tx.Rollback(ctx)
	if manual {
		var human bool
		if err := tx.QueryRow(ctx, "SELECT user_kind='human' FROM users WHERE id=$1", i.Principal.UserID).Scan(&human); err != nil {
			return "", err
		}
		if !human {
			return "", errors.New("自动化身份不能提交人工规约确认")
		}
	}
	state, err := readDeliverySpecs(ctx, tx, id, true)
	if err != nil {
		return "", err
	}
	var storedHash, response string
	err = tx.QueryRow(ctx, "SELECT request_hash,response_payload::text FROM work_item_spec_operations WHERE work_item_id=$1 AND operation_id=$2", id, operation).Scan(&storedHash, &response)
	if err == nil {
		if storedHash != hash {
			return "", errors.New("operation_id 已用于不同规约请求")
		}
		return jsonText(map[string]any{"ok": true, "spec_set": json.RawMessage(response)})
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return "", err
	}
	if state.Item["revision"] != revision || state.Hash != a["expected_rule_set_hash"] {
		return "", errors.New("revision_conflict：事项或规约版本已变化")
	}
	action := "work_item.specs_replace"
	changed := true
	if manual {
		action = "work_item.spec.manual_verification"
		if err := verifyManualDeliveryRule(ctx, tx, id, a); err != nil {
			return "", err
		}
	} else {
		changed, err = replaceDeliveryRules(ctx, tx, id, state.Specs, a["specs"].([]any))
		if err != nil {
			return "", err
		}
	}
	if changed {
		state, err = recordDeliverySpecChange(ctx, tx, i, id, operation, action, revision)
		if err != nil {
			return "", err
		}
	}
	result := map[string]any{"work_item_id": id, "work_item_revision": state.Item["revision"], "rule_set_hash": state.Hash, "legacy_acceptance_criteria": state.Item["acceptance_criteria"], "specs": state.Specs, "operation_id": operation}
	if _, err = tx.Exec(ctx, `INSERT INTO work_item_spec_operations(id,work_item_id,operation_id,request_hash,response_payload) VALUES(gen_random_uuid(),$1,$2,$3,$4::json)`, id, operation, hash, result); err != nil {
		return "", err
	}
	if err := tx.Commit(ctx); err != nil {
		return "", err
	}
	return jsonText(map[string]any{"ok": true, "spec_set": result})
}

func replaceDeliveryRules(ctx context.Context, tx pgx.Tx, id string, current []map[string]any, inputs []any) (bool, error) {
	if len(inputs) > 200 {
		return false, errors.New("规约不能超过 200 条")
	}
	byID := map[string]any{}
	for _, row := range current {
		byID[row["rule_id"].(string)] = row["content_hash"]
	}
	seen := map[string]bool{}
	ids := []string{}
	changed := len(current) != len(inputs)
	for _, raw := range inputs {
		spec := raw.(map[string]any)
		rule, digest, args, err := normalizeDeliveryRule(spec)
		if err != nil {
			return false, err
		}
		if seen[rule] {
			return false, errors.New("重复的 rule_id")
		}
		seen[rule] = true
		ids = append(ids, rule)
		if byID[rule] == digest {
			continue
		}
		changed = true
		tag, err := tx.Exec(ctx, `INSERT INTO executable_specs AS w(id,work_item_id,rule_id,given_clause,when_clause,then_clause,assertion_type,assertion_payload,auto_verifiable,verification_method,content_hash) VALUES(gen_random_uuid(),$1,$2,$3,$4,$5,$6,$7::json,$8,$9,$10) ON CONFLICT(rule_id) DO UPDATE SET given_clause=excluded.given_clause,when_clause=excluded.when_clause,then_clause=excluded.then_clause,assertion_type=excluded.assertion_type,assertion_payload=excluded.assertion_payload,auto_verifiable=excluded.auto_verifiable,verification_method=excluded.verification_method,content_hash=excluded.content_hash,rule_version=w.rule_version+1,status='unverified',last_verified_at=NULL,updated_at=now() WHERE w.work_item_id=excluded.work_item_id`, append([]any{id, rule}, args...)...)
		if err != nil {
			return false, err
		}
		if tag.RowsAffected() == 0 {
			return false, errors.New("rule_id 已属于另一事项")
		}
	}
	if changed {
		_, err := tx.Exec(ctx, "DELETE FROM executable_specs WHERE work_item_id=$1 AND NOT(rule_id::text=ANY($2::text[]))", id, ids)
		if err != nil {
			return false, err
		}
	}
	return changed, nil
}

// normalizeDeliveryRule validates supported fields and builds normalized values for persistence.
func normalizeDeliveryRule(spec map[string]any) (string, string, []any, error) {
	invalid := errors.New("无效的规约字段或断言")
	allowed := map[string]string{"rule_id": "string", "given_clause": "string", "when_clause": "string", "then_clause": "string", "assertion_type": "string", "assertion_payload": "object", "auto_verifiable": "boolean", "verification_method": "string"}
	for key, value := range spec {
		kind, ok := allowed[key]
		if !ok || (value != nil && !(Property{Type: kind}).valid(value)) {
			return "", "", nil, invalid
		}
	}
	rule := uuidValue(spec["rule_id"])
	if rule == "" {
		if spec["rule_id"] != nil {
			return "", "", nil, invalid
		}
		rule = randomID()
	}
	given, when, then := strings.TrimSpace(argString(spec, "given_clause")), strings.TrimSpace(argString(spec, "when_clause")), strings.TrimSpace(argString(spec, "then_clause"))
	if then == "" || utf8.RuneCountInString(given) > 500 || utf8.RuneCountInString(when) > 500 || utf8.RuneCountInString(then) > 500 {
		return "", "", nil, invalid
	}
	kind, method := argString(spec, "assertion_type"), argString(spec, "verification_method")
	if kind == "" {
		kind = "manual_observation"
	}
	payload, _ := spec["assertion_payload"].(map[string]any)
	automated := kind != "manual_observation"
	if method == "" {
		method = "manual"
		if automated {
			method = "automated"
		}
	}
	if method != "manual" && method != "automated" || (!automated && (method == "automated" || spec["auto_verifiable"] == true)) {
		return "", "", nil, invalid
	}
	if !validAssertion(kind, payload) {
		return "", "", nil, invalid
	}
	digest, err := specHash(map[string]any{"schema": 1, "given": given, "when": when, "then": then, "type": kind, "payload": payload, "verification_method": method})
	return rule, digest, []any{given, when, then, kind, payload, false, method, digest}, err
}

var checkIDPattern = regexp.MustCompile("^[a-zA-Z0-9_-]{1,100}$")
var assertionPathPattern = regexp.MustCompile(`^/([^/\\\s][^\\\s]*)?$`)

// validAssertion validates the payload for the declared assertion kind and may supply a default API method.
func validAssertion(kind string, payload map[string]any) bool {
	switch kind {
	case "unit_test":
		if payload == nil {
			return true
		}
		ids, ok := payload["test_ids"].([]any)
		if !ok || len(ids) == 0 || len(payload) != 2 || !checkIDPattern.MatchString(argString(payload, "check_id")) {
			return false
		}
		for _, entry := range ids {
			value, ok := entry.(string)
			if !ok || value == "" {
				return false
			}
		}
		return true
	case "api_contract":
		return validAPIAssertion(payload)
	case "regex_output":
		if payload == nil {
			return true
		}
		pattern := argString(payload, "pattern")
		_, err := regexp.Compile(pattern)
		return len(payload) == 1 && pattern != "" && err == nil
	case "manual_observation":
		return payload == nil || (len(payload) == 1 && argString(payload, "instructions") != "")
	default:
		return false
	}
}

func verifyManualDeliveryRule(ctx context.Context, tx pgx.Tx, id string, a Arguments) error {
	rule := uuidValue(a["rule_id"])
	if rule == "" {
		return errors.New("无效的 rule_id")
	}
	status := "failed"
	if a["passed"] == true {
		status = "passed"
	}
	tag, err := tx.Exec(ctx, `UPDATE executable_specs SET status=$3,last_verified_at=timezone('UTC',now()),updated_at=now() WHERE work_item_id=$1 AND rule_id=$2 AND verification_method='manual' AND content_hash IS NOT NULL`, id, rule, status)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return errors.New("没有可确认的已版本化人工规约")
	}
	return nil
}

func validAPIAssertion(payload map[string]any) bool {
	if payload == nil {
		return true
	}
	if payload["method"] == nil {
		payload["method"] = "GET"
	}
	switch payload["method"] {
	case "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS":
	default:
		return false
	}
	n, ok := payload["expected"].(float64)
	return len(payload) == 3 && ok && n >= 100 && n <= 599 && n == float64(int(n)) && assertionPathPattern.MatchString(argString(payload, "path"))
}

func recordDeliverySpecChange(ctx context.Context, tx pgx.Tx, i Identity, id, operation, action string, revision float64) (deliverySpecs, error) {
	if _, err := tx.Exec(ctx, "UPDATE work_items SET revision=revision+1,updated_at=now() WHERE id=$1", id); err != nil {
		return deliverySpecs{}, err
	}
	state, err := readDeliverySpecs(ctx, tx, id, false)
	if err != nil {
		return deliverySpecs{}, err
	}
	audit, err := jsonText(map[string]any{"entrypoint": "mcp", "before_revision": revision, "after_revision": state.Item["revision"], "operation_id": operation, "rule_set_hash": state.Hash})
	if err != nil {
		return deliverySpecs{}, err
	}
	if _, err = tx.Exec(ctx, `INSERT INTO audit_logs(id,user_id,action,entity_type,entity_id,changes,actor_type) SELECT gen_random_uuid(),id,$3,'work_item',$2,$4,CASE WHEN user_kind='agent' THEN 'agent' ELSE 'human' END FROM users WHERE id=$1`, i.Principal.UserID, id, action, audit); err != nil {
		return deliverySpecs{}, err
	}
	return state, nil
}
