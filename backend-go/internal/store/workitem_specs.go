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

// ExtraSpecInput is one executable spec rule in a replace request. RuleID
// keeps an existing rule; nil creates a new one.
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

// ExtraSpecGuard carries the optimistic-concurrency tokens of a spec mutation:
// the expected work item revision, the expected rule set hash, and the
// idempotency operation ID.
type ExtraSpecGuard struct {
	Revision  int    `json:"expected_work_item_revision"`
	Hash      string `json:"expected_rule_set_hash"`
	Operation string `json:"operation_id"`
}

var specDigestPattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
var specCheckID = regexp.MustCompile(`^[a-zA-Z0-9_-]{1,100}$`)
var specAPIPath = regexp.MustCompile(`^/([^/\\\s][^\\\s]*)?$`)

func specError(detail string) error { return RuleError{Status: 422, Detail: detail} }

// validate normalizes and checks one spec input: rule ID, assertion type,
// verification method, clause lengths and the type-specific payload. It
// returns a 422 rule error on the first violation. It edits input in place.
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
	return input.wiSpecValidatePayload()
}

// wiSpecValidatePayload checks assertion_payload against the assertion type.
// A nil payload is valid for every known type. api_contract fills in the
// default method GET.
func (input *ExtraSpecInput) wiSpecValidatePayload() error {
	payload := input.Payload
	var valid bool
	switch input.Type {
	case "manual_observation":
		valid = payload == nil || wiSpecManualPayloadValid(payload)
	case "regex_output":
		valid = payload == nil || wiSpecRegexPayloadValid(payload)
	case "api_contract":
		valid = payload == nil || wiSpecAPIPayloadValid(payload)
	case "unit_test":
		if payload == nil {
			return nil
		}
		return wiSpecUnitPayloadError(payload)
	default:
		return specError("assertion_type 无效")
	}
	if valid {
		return nil
	}
	return specError("assertion_payload 无效")
}

func wiSpecManualPayloadValid(payload map[string]any) bool {
	value, ok := payload["instructions"].(string)
	return ok && value != "" && len(payload) == 1
}

func wiSpecRegexPayloadValid(payload map[string]any) bool {
	value, ok := payload["pattern"].(string)
	if !ok || value == "" || len(payload) != 1 {
		return false
	}
	_, err := regexp.Compile(value)
	return err == nil
}

// wiSpecAPIPayloadValid checks method, path and expected status code. It sets
// the default method GET when the payload has none.
func wiSpecAPIPayloadValid(payload map[string]any) bool {
	if _, ok := payload["method"]; !ok {
		payload["method"] = "GET"
	}
	method, _ := payload["method"].(string)
	path, _ := payload["path"].(string)
	code, ok := payload["expected"].(float64)
	if !ok || code < 100 || code > 599 || float64(int(code)) != code || len(payload) != 3 || !specAPIPath.MatchString(path) {
		return false
	}
	switch method {
	case "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS":
		return true
	}
	return false
}

func wiSpecUnitPayloadError(payload map[string]any) error {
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

// ExtraSpecSet returns the work item's rule set with its revision and rule set
// hash. It runs in a read-only RepeatableRead transaction and needs view access
// to the work item.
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

// MutateExtraSpecs replaces a work item's rule set (rule == "") or records a
// manual verification of one rule (rule != ""). Lock order: the work_items row
// FOR UPDATE first, then executable_specs writes, a work_items revision bump,
// the audit row and the work_item_spec_operations receipt. Permission: edit
// access to the item; manual verification also needs a human user kind.
// Idempotency: guard.Operation with a request hash replays the stored response
// and a different hash returns 409. CAS: guard.Revision and guard.Hash must
// match the current work item revision and rule set hash, or 409.
func (s *Store) MutateExtraSpecs(ctx context.Context, p authz.Principal, id, rule string, guard ExtraSpecGuard, inputs []ExtraSpecInput, passed *bool) (WikiObject, error) {
	if guard.Revision < 1 || !specDigestPattern.MatchString(guard.Hash) || guard.Operation == "" || utf8.RuneCountInString(guard.Operation) > 100 {
		return nil, specError("规约版本或 operation_id 无效")
	}
	request, err := wiSpecRequest(guard, rule, inputs, passed)
	if err != nil {
		return nil, err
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
	change, err := wiSpecApply(ctx, tx, item, rule, inputs, passed, existing, guard.Operation)
	if err != nil {
		return nil, err
	}
	if change.changed {
		if current, err = s.wiSpecRecordChange(ctx, tx, p, &item, guard.Operation, rule, len(inputs), change); err != nil {
			return nil, err
		}
	}
	_, err = tx.Exec(ctx, `INSERT INTO work_item_spec_operations(id,work_item_id,operation_id,request_hash,response_payload) VALUES(gen_random_uuid(),$1::uuid,$2,$3,$4::json)`, id, guard.Operation, hash, current)
	if err != nil {
		return nil, err
	}
	return current, tx.Commit(ctx)
}

// wiSpecRequest builds the canonical request map that feeds the idempotency
// hash. It validates every input for a replace request and requires passed
// for a manual verification.
func wiSpecRequest(guard ExtraSpecGuard, rule string, inputs []ExtraSpecInput, passed *bool) (map[string]any, error) {
	request := map[string]any{"expected_work_item_revision": guard.Revision, "expected_rule_set_hash": guard.Hash}
	if rule != "" {
		if passed == nil {
			return nil, specError("passed 必须是布尔值")
		}
		request["action"], request["rule_id"], request["passed"] = "manual_verification", rule, *passed
		return request, nil
	}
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
	return request, nil
}

// wiSpecChange describes the outcome of a spec mutation for the audit step.
type wiSpecChange struct {
	changed bool
	action  string
	fields  []string
	audit   map[string]any
}

// wiSpecApply writes the rule replacement or the manual verification inside
// the caller's transaction. It does not bump the work item revision.
func wiSpecApply(ctx context.Context, tx pgx.Tx, item WorkItem, rule string, inputs []ExtraSpecInput, passed *bool, existing map[string]WikiObject, operation string) (wiSpecChange, error) {
	change := wiSpecChange{action: "work_item.specs_replace", fields: []string{"executable_specs"}, audit: map[string]any{"operation_id": operation}}
	if rule == "" {
		var err error
		change.changed, err = replaceExtraSpecRules(ctx, tx, item.ID, inputs, existing)
		return change, err
	}
	spec, ok := existing[rule]
	if !ok {
		return change, RuleError{Status: 404, Detail: "规约规则不存在"}
	}
	if spec["verification_method"] != "manual" {
		return change, specError("自动规约必须由绑定规则版本的执行回执验证")
	}
	if spec["content_hash"] == nil {
		return change, specError("旧版规约须先重新版本化")
	}
	status := "failed"
	if *passed {
		status = "passed"
	}
	if _, err := tx.Exec(ctx, `UPDATE executable_specs SET status=$2,last_verified_at=now() AT TIME ZONE 'UTC',updated_at=now() WHERE rule_id=$1::uuid`, rule, status); err != nil {
		return change, err
	}
	change.changed = true
	change.action = "work_item.spec.manual_verification"
	change.fields = []string{"executable_specs." + rule + ".status"}
	change.audit["rule_id"], change.audit["rule_version"], change.audit["passed"] = rule, spec["rule_version"], *passed
	return change, nil
}

// wiSpecRecordChange bumps the work item revision, reloads the rule set and
// writes the audit row. It updates item.Revision and returns the new rule set.
func (s *Store) wiSpecRecordChange(ctx context.Context, tx pgx.Tx, p authz.Principal, item *WorkItem, operation, rule string, ruleCount int, change wiSpecChange) (WikiObject, error) {
	before := item.Revision
	if err := tx.QueryRow(ctx, `UPDATE work_items SET revision=revision+1 WHERE id=$1::uuid RETURNING revision`, item.ID).Scan(&item.Revision); err != nil {
		return nil, err
	}
	current, err := loadExtraSpecSet(ctx, tx, *item, &operation)
	if err != nil {
		return nil, err
	}
	change.audit["rule_set_hash"] = current["rule_set_hash"]
	if rule == "" {
		change.audit["rule_count"] = ruleCount
	}
	if err = s.insertAudit(ctx, tx, p.UserID, change.action, item.ID, auditPayload{Entrypoint: "http", FromStatus: &item.Status, ToStatus: &item.Status, BeforeRevision: &before, AfterRevision: &item.Revision, ChangedFields: change.fields, Extra: change.audit}); err != nil {
		return nil, err
	}
	return current, nil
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
