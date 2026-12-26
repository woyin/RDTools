package migrate

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"github.com/jackc/pgx/v5"
)

var automationOldTriggers = []string{"status_changed", "test_failed", "approval_decided", "release_ready", "manual", "work_item_created", "work_item_updated", "weekly_schedule"}
var automationNewTriggers = []string{"pilot_schedule", "sprint_closed"}

func seedAutomationProject(t *testing.T, ctx context.Context, c *pgx.Conn) {
	t.Helper()
	testExec(t, ctx, c, "INSERT INTO users(id,username,email,is_active,role) VALUES('00000000-0000-0000-0000-000000000001','automation','automation@example.test',true,'admin');INSERT INTO projects(id,name,key,status,owner_id) SELECT id,'Automation','AUT','active',id FROM users")
}

func automationRuleID(n int) string {
	return fmt.Sprintf("00000000-0000-0000-0000-%012d", n)
}

func insertAutomationRule(c *pgx.Conn, ctx context.Context, id, trigger string) error {
	_, err := c.Exec(ctx, "INSERT INTO automation_rules(id,project_id,name,trigger,action,action_config,is_active) SELECT $1::uuid,id,$2,$3,'generate_ai_draft','{}',true FROM projects", id, "rule-"+trigger, trigger)
	return err
}

func automationTriggerConstraint(t *testing.T, ctx context.Context, c *pgx.Conn) string {
	t.Helper()
	var def string
	if err := c.QueryRow(ctx, `SELECT pg_get_constraintdef(pc.oid) FROM pg_constraint pc
 JOIN pg_class r ON r.oid=pc.conrelid JOIN pg_namespace n ON n.oid=r.relnamespace
 WHERE n.nspname=current_schema() AND r.relname='automation_rules' AND pc.conname='ck_automation_rule_trigger'`).Scan(&def); err != nil {
		t.Fatal(err)
	}
	return def
}

func assertAutomationTriggerConstraint(t *testing.T, ctx context.Context, c *pgx.Conn, want []string) {
	t.Helper()
	def := automationTriggerConstraint(t, ctx, c)
	for _, trigger := range want {
		if !strings.Contains(def, "'"+trigger+"'") {
			t.Fatalf("constraint missing %s: %s", trigger, def)
		}
	}
	if len(want) == len(automationOldTriggers) {
		for _, trigger := range automationNewTriggers {
			if strings.Contains(def, "'"+trigger+"'") {
				t.Fatalf("constraint still allows %s: %s", trigger, def)
			}
		}
	}
}

// TestPostgres0048ReproRejectsNewTriggersAt0047 reproduces Q2: the frozen 0047
// schema rejects both E26 triggers with SQLSTATE 23514 on the CHECK constraint.
func TestPostgres0048ReproRejectsNewTriggersAt0047(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20261224_0047")
	seedAutomationProject(t, ctx, c)
	for i, trigger := range automationNewTriggers {
		err := insertAutomationRule(c, ctx, automationRuleID(11+i), trigger)
		if err == nil {
			t.Fatalf("%s accepted before 0048", trigger)
		}
		if !strings.Contains(err.Error(), "ck_automation_rule_trigger") || !strings.Contains(err.Error(), "23514") {
			t.Fatalf("%s rejected for the wrong reason: %v", trigger, err)
		}
	}
	// Existing triggers remain accepted at the frozen 0047 head.
	if err := insertAutomationRule(c, ctx, automationRuleID(21), "weekly_schedule"); err != nil {
		t.Fatalf("weekly_schedule rejected at 0047: %v", err)
	}
}

// TestPostgres0048WidensTriggersAndPreservesExistingRules proves every existing
// rule survives the incremental widening and unknown triggers stay rejected.
func TestPostgres0048WidensTriggersAndPreservesExistingRules(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "20261224_0047")
	seedAutomationProject(t, ctx, c)
	for i, trigger := range automationOldTriggers {
		if err := insertAutomationRule(c, ctx, automationRuleID(30+i), trigger); err != nil {
			t.Fatalf("seed %s at 0047: %v", trigger, err)
		}
	}
	assertAutomationTriggerConstraint(t, ctx, c, automationOldTriggers)

	heads, err := Run(ctx, c, schema, "up", "head")
	if err != nil || strings.Join(heads, ",") != "20261226_0051" {
		t.Fatalf("up to head heads=%v err=%v", heads, err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules", len(automationOldTriggers))
	testInt(t, ctx, c, "SELECT count(DISTINCT trigger) FROM automation_rules", len(automationOldTriggers))
	assertAutomationTriggerConstraint(t, ctx, c, append(append([]string{}, automationOldTriggers...), automationNewTriggers...))

	for i, trigger := range automationNewTriggers {
		if err := insertAutomationRule(c, ctx, automationRuleID(41+i), trigger); err != nil {
			t.Fatalf("%s rejected at 0048: %v", trigger, err)
		}
	}
	if err := insertAutomationRule(c, ctx, automationRuleID(49), "bogus_trigger"); err == nil || !strings.Contains(err.Error(), "23514") {
		t.Fatalf("unknown trigger accepted: %v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules", len(automationOldTriggers)+len(automationNewTriggers))
}

// TestPostgres0048DowngradeGuardAndUpDownUp covers the rollback guard, exact
// constraint restoration, preserved old rules and a clean up/down/up cycle.
func TestPostgres0048DowngradeGuardAndUpDownUp(t *testing.T) {
	ctx, c, schema := testDB(t)
	upgradeTo(t, ctx, c, schema, "head")
	seedAutomationProject(t, ctx, c)
	if err := insertAutomationRule(c, ctx, automationRuleID(51), "weekly_schedule"); err != nil {
		t.Fatal(err)
	}
	for i, trigger := range automationNewTriggers {
		if err := insertAutomationRule(c, ctx, automationRuleID(52+i), trigger); err != nil {
			t.Fatal(err)
		}
	}
	// Downgrade must refuse while new-trigger rules exist, before any DDL.
	if _, err := Run(ctx, c, schema, "down", "20261224_0047"); err == nil || !strings.Contains(err.Error(), "pilot_schedule or sprint_closed rules exist") {
		t.Fatalf("downgrade guard err=%v", err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM alembic_version WHERE version_num='20261224_0048'", 1)
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules", 3)
	assertAutomationTriggerConstraint(t, ctx, c, append(append([]string{}, automationOldTriggers...), automationNewTriggers...))

	testExec(t, ctx, c, "DELETE FROM automation_rules WHERE trigger IN ('pilot_schedule','sprint_closed')")
	heads, err := Run(ctx, c, schema, "down", "20261224_0047")
	if err != nil || strings.Join(heads, ",") != "20261224_0047" {
		t.Fatalf("down to 0047 heads=%v err=%v", heads, err)
	}
	assertAutomationTriggerConstraint(t, ctx, c, automationOldTriggers)
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules WHERE trigger='weekly_schedule'", 1)
	if err := insertAutomationRule(c, ctx, automationRuleID(59), "pilot_schedule"); err == nil || !strings.Contains(err.Error(), "23514") {
		t.Fatalf("pilot_schedule accepted after rollback: %v", err)
	}

	heads, err = Run(ctx, c, schema, "up", "head")
	if err != nil || strings.Join(heads, ",") != "20261226_0051" {
		t.Fatalf("re-up heads=%v err=%v", heads, err)
	}
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules WHERE trigger='weekly_schedule'", 1)
	for i, trigger := range automationNewTriggers {
		if err := insertAutomationRule(c, ctx, automationRuleID(61+i), trigger); err != nil {
			t.Fatalf("%s rejected after re-up: %v", trigger, err)
		}
	}
	testInt(t, ctx, c, "SELECT count(*) FROM automation_rules", 3)
}
