package api

import (
	"context"
	"testing"
)

func TestGenericRuntimePG(t *testing.T) {
	h := testingIsolatedHarness(t)
	h.Handler = h.Server.Handler()
	ctx := context.Background()
	add := func(trigger, condition string, active bool, actions ...string) {
		t.Helper()
		list := []map[string]any{}
		for _, name := range actions {
			list = append(list, map[string]any{"type": name})
		}
		w := customFieldsRequest(h, h.Token, "POST", "/api/v1/automations-v2/projects/"+h.ProjectID+"/rules", map[string]any{"name": "状态提醒", "trigger_event": trigger, "rql_condition": condition, "actions": list, "is_active": active})
		customFieldsStatus(t, w, 201)
	}
	add("work_item.created", "priority = high", true, "notify_reporter", "notify_owner")
	add("work_item.created", "priority = low", true, "notify_reporter")
	add("work_item.created", "", false, "notify_reporter")
	add("work_item.updated", "", true, "notify_reporter", "notify_im")
	add("work_item.status_changed", "", true, "notify_reporter")
	// Sequences survive savepoint rollback. Fail the second action once and
	// prove retry rolls back the first delivery before replaying both actions.
	if _, err := h.Pool.Exec(ctx, `CREATE SEQUENCE notification_attempts;
 CREATE FUNCTION interrupt_notification() RETURNS trigger LANGUAGE plpgsql AS $$
 BEGIN
 IF NEW.mention_context='automation.rule' AND nextval('notification_attempts')=2 THEN
 RAISE EXCEPTION 'test lock conflict' USING ERRCODE='55P03';
 END IF; RETURN NEW;
 END $$;
 CREATE TRIGGER retry_notification BEFORE INSERT ON notifications FOR EACH ROW EXECUTE FUNCTION interrupt_notification()`); err != nil {
		t.Fatal(err)
	}
	w := customFieldsRequest(h, h.Token, "POST", "/api/v1/work-items/", map[string]any{"title": "匹配通知", "project_id": h.ProjectID, "priority": "high", "owner_id": h.UserID})
	customFieldsStatus(t, w, 201)
	verify := func(ok, failed, skipped, actions, notifications int) {
		t.Helper()
		var a, b, c, d, n int
		err := h.Pool.QueryRow(ctx, `SELECT count(*) FILTER (WHERE status='succeeded'),count(*) FILTER (WHERE status='failed'),count(*) FILTER (WHERE status='skipped'),coalesce(sum(actions_executed),0),(SELECT count(*) FROM notifications WHERE project_id=$1 AND mention_context='automation.rule') FROM generic_automation_executions WHERE project_id=$1 AND NOT dry_run`, h.ProjectID).Scan(&a, &b, &c, &d, &n)
		if err != nil || a != ok || b != failed || c != skipped || d != actions || n != notifications {
			t.Fatalf("runtime got %d/%d/%d/%d/%d err=%v", a, b, c, d, n, err)
		}
	}
	verify(1, 0, 1, 2, 2)
	var attempts int
	if err := h.Pool.QueryRow(ctx, `SELECT last_value FROM notification_attempts`).Scan(&attempts); err != nil || attempts != 4 {
		t.Fatalf("expected four attempts after rollback, got %d, %v", attempts, err)
	}
	w = customFieldsRequest(h, h.Token, "PATCH", "/api/v1/work-items/"+h.ItemID+"/status", map[string]any{"status": "in_progress"})
	customFieldsStatus(t, w, 200)
	verify(2, 1, 1, 3, 3)
}
