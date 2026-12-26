package store

import (
	"context"

	"github.com/jackc/pgx/v5"
)

// DispatchIntegrationDelivery routes a queued provider delivery to its handler.
func DispatchIntegrationDelivery(ctx context.Context, tx pgx.Tx, d IntegrationDelivery) error {
	if (d.Provider == "github" || d.Provider == "github_actions") && (d.Event == "check_run" || d.Event == "workflow_run") {
		return ProcessCIBuild(ctx, tx, d)
	}
	switch d.Provider {
	case "github":
		if GitHubLinkageEvent(d) {
			return ProcessGitHubLinkage(ctx, tx, d)
		}
		if _, has := d.Payload["pull_request"]; has || integrationText(d.Payload["object_kind"]) == "merge_request" {
			if err := observeGitHubPullRequestHead(ctx, tx, d); err != nil {
				return err
			}
			return processGitPortPullRequest(ctx, tx, d)
		}
		return processGitPortPush(ctx, tx, d)
	case "gitlab":
		if _, has := d.Payload["pull_request"]; has || integrationText(d.Payload["object_kind"]) == "merge_request" {
			return processGitPortPullRequest(ctx, tx, d)
		}
		return processGitPortPush(ctx, tx, d)
	case "jenkins", "github_actions":
		return ProcessCIBuild(ctx, tx, d)
	case "feishu", "dingtalk", "slack":
		event := "im_message"
		if ParseIMCommand(ExtractIMMessageText(d.Provider, d.Payload)) != nil {
			event = "im_command"
		}
		return RecordIntegrationEvent(ctx, tx, d.Integration, event, d.Payload["event_id"], d.Payload, nil, false)
	default:
		return RecordIntegrationEvent(ctx, tx, d.Integration, "custom", d.Payload["event_id"], d.Payload, nil, false)
	}
}
