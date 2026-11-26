package store

import (
	"context"
	"encoding/json"
	"errors"
	"net/url"
	"regexp"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
)

// DeliveryPublicationClaim carries the provider and immutable inputs needed by a publication worker.
type DeliveryPublicationClaim struct {
	Publication json.RawMessage
	LeaseToken  string
}

// ClaimDeliveryPublication claims an eligible publication intent for processing.
func (s *Store) ClaimDeliveryPublication(ctx context.Context, id, worker string, seconds int) (*DeliveryPublicationClaim, error) {
	worker = strings.TrimSpace(worker)
	if worker == "" || utf8.RuneCountInString(worker) > 100 || seconds < 1 || seconds > 3600 {
		return nil, ProjectCRUDDetailError{Status: 422, Detail: "发布 worker 租约参数无效"}
	}
	var claim DeliveryPublicationClaim
	err := s.pool.QueryRow(ctx, `UPDATE delivery_publication_intents p SET lease_token=gen_random_uuid(),claimed_by=$2,
 lease_expires_at=timezone('UTC',now())+make_interval(secs=>$3::int),last_attempt_at=timezone('UTC',now()),attempt_count=attempt_count+1,updated_at=now()
 WHERE id=$1 AND status IN('pending','unknown') AND (lease_expires_at IS NULL OR lease_expires_at<=timezone('UTC',now())) RETURNING `+deliveryPublicationJSON+`,lease_token`, id, worker, seconds).Scan(&claim.Publication, &claim.LeaseToken)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	return &claim, err
}

var deliveryErrorCode = regexp.MustCompile(`^[A-Za-z0-9_.:-]+$`)

// DeliveryPublicationOutcome carries the provider result for a claimed intent.
type DeliveryPublicationOutcome struct {
	Status                                 string
	ProviderPRID, ProviderPRURL, ErrorCode *string
}

// RecordDeliveryPublicationOutcome records the provider result using the intent's claim state.
func (s *Store) RecordDeliveryPublicationOutcome(ctx context.Context, id, token string, outcome DeliveryPublicationOutcome) (json.RawMessage, error) {
	invalid := func(detail string) (json.RawMessage, error) {
		return nil, ProjectCRUDDetailError{Status: 422, Detail: detail}
	}
	if outcome.Status != "succeeded" && outcome.Status != "failed" && outcome.Status != "unknown" {
		return invalid("发布结果状态无效")
	}
	var provider string
	guard := ` WHERE id=$1 AND lease_token=$2 AND lease_expires_at>timezone('UTC',now()) AND status IN('pending','unknown')`
	err := s.pool.QueryRow(ctx, `SELECT provider FROM delivery_publication_intents`+guard, id, token).Scan(&provider)
	conflict := deliveryConflict("发布领取已失效或结果已记录")
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, conflict
	}
	if err != nil {
		return nil, err
	}
	u, pr, code := outcome.ProviderPRURL, outcome.ProviderPRID, outcome.ErrorCode
	if u != nil && *u != "" && !deliveryValidProviderURL(*u, provider) {
		return invalid("provider PR URL 必须使用仓库对应的 HTTPS host")
	}
	if pr != nil && (*pr == "" || strings.TrimSpace(*pr) != *pr || utf8.RuneCountInString(*pr) > 100) {
		return invalid("provider PR ID 无效")
	}
	switch outcome.Status {
	case "succeeded":
		if pr == nil || u == nil || *u == "" || code != nil {
			return invalid("成功回执必须包含 provider PR ID 和 HTTPS URL，且不能携带错误码")
		}
	case "failed":
		if code == nil || len(*code) > 100 || !deliveryErrorCode.MatchString(*code) || pr != nil || u != nil {
			return invalid("失败回执必须包含 error_code")
		}
	}
	var result json.RawMessage
	err = s.pool.QueryRow(ctx, `UPDATE delivery_publication_intents p SET status=$3,provider_pr_id=$4,provider_pr_url=$5,error_code=$6,lease_token=NULL,claimed_by=NULL,lease_expires_at=NULL,updated_at=now()`+guard+` RETURNING `+deliveryPublicationJSON, id, token, outcome.Status, pr, u, code).Scan(&result)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, conflict
	}
	return result, err
}

func deliveryValidProviderURL(raw, provider string) bool {
	if strings.TrimSpace(raw) != raw || utf8.RuneCountInString(raw) > 1000 {
		return false
	}
	for _, r := range raw {
		if r < 32 || r == 127 {
			return false
		}
	}
	u, err := url.Parse(raw)
	return err == nil && u.Scheme == "https" && u.User == nil && strings.EqualFold(u.Hostname(), provider) && (u.Port() == "" || u.Port() == "443") && u.Path != "" && u.Path != "/" && u.Fragment == ""
}
