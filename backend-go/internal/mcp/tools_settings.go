package mcp

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
)

func (s *Server) registerSettingsTools() {
	s.registerAuditTool()
	const settings = "settings"
	fields := relation{"custom_fields", "CustomField", `to_jsonb(w)||jsonb_build_object('options',NULLIF(w.options,'')::jsonb)`}
	const changes = "name field_type options required default_value description sort_order"
	const signature = "field_type options:object required:boolean default_value description sort_order:int"
	access := func(action string) ToolPolicy { return object(settings, action, fields.table, "field_id") }
	s.register("list_custom_fields", "列出自定义字段。", "project_id "+pagination, collection(ToolPolicy{Resource: settings, Action: "view"}), s.projectCollection(fields, settings, "project_id"))
	s.register("get_custom_field", "获取自定义字段。", "!field_id", access("view"), getRelation(s, fields, "field_id"))
	s.register("create_custom_field", "创建自定义字段。", "!project_id !name !field_key field_type:=text options:object required:boolean=false default_value description sort_order:int=0", argument(settings, "edit"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		data, err := encodeOptions(pick(a, changes+" project_id field_key"))
		if err != nil {
			return "", err
		}
		return s.insertRow(ctx, fields, data, "field_key")
	})
	s.register("update_custom_field", "更新自定义字段。", "!field_id name "+signature, access("edit"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		data, err := encodeOptions(pick(a, changes))
		if err != nil {
			return "", err
		}
		return s.updateRow(ctx, fields, argString(a, "field_id"), data, "", "更新")
	})
	s.registerIntegrationTools()
	webhooks := relation{"outbound_webhooks", "OutboundWebhook", `to_jsonb(w)-'secret' || jsonb_build_object('secret_configured',COALESCE(w.secret<>'' ,false),'events',NULLIF(w.events,'')::jsonb,'headers',NULLIF(w.headers,'')::jsonb)`}
	s.register("list_webhooks", "列出出站 Webhook。", "project_id "+pagination, collection(ToolPolicy{Resource: settings, Action: "view"}), s.projectCollection(webhooks, settings, "project_id"))
	s.register("trigger_webhook", "记录一次手动 Webhook 触发。", "!webhook_id payload:object", object(settings, "edit", webhooks.table, "webhook_id"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		data := Arguments{"webhook_id": a["webhook_id"], "event_type": "manual_trigger", "success": false, "attempts": 0}
		if payload, _ := a["payload"].(map[string]any); len(payload) != 0 {
			value, err := jsonText(a["payload"])
			if err != nil {
				return "", err
			}
			data["payload"] = value
		}
		return s.insertRow(ctx, relation{"webhook_delivery_logs", "WebhookDeliveryLog", "to_jsonb(w)"}, data, "webhook_id")
	})
}

func encodeOptions(data Arguments) (Arguments, error) {
	if value, ok := data["options"]; ok {
		raw, err := jsonText(value)
		if err != nil {
			return nil, err
		}
		data["options"] = raw
	}
	return data, nil
}

func redactIntegration(value any) {
	switch item := value.(type) {
	case map[string]any:
		for key, v := range item {
			switch strings.ToLower(key) {
			case "token", "secret", "webhook_secret", "password", "api_key", "client_secret", "private_key":
				if v != nil && v != "" {
					item[key] = "***"
				}
			default:
				redactIntegration(v)
			}
		}
	case []any:
		for _, v := range item {
			redactIntegration(v)
		}
	}
}

func (s *Server) registerIntegrationTools() {
	const resource = "integrations"
	r := relation{"integrations", "Integration", `to_jsonb(w)-'webhook_token' || jsonb_build_object('config',NULLIF(w.config,'')::jsonb)`}
	access := func(action string) ToolPolicy { return object(resource, action, r.table, "integration_id") }
	s.register("list_integrations", "列出集成。", "project_id "+pagination, collection(ToolPolicy{Resource: resource, Action: "view"}), func(ctx context.Context, i Identity, a Arguments) (string, error) {
		raw, err := s.projectCollection(r, resource, "project_id")(ctx, i, a)
		if err != nil {
			return "", err
		}
		var page struct {
			Items    []map[string]any `json:"items"`
			Page     int              `json:"page"`
			PageSize int              `json:"page_size"`
			Total    int              `json:"total"`
		}
		if err = json.Unmarshal([]byte(raw), &page); err != nil {
			return "", err
		}
		for _, item := range page.Items {
			redactIntegration(item["config"])
		}
		return jsonText(page)
	})
	s.register("get_integration", "获取集成。", "!integration_id", access("view"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		raw, err := s.db.GetIntegration(ctx, argString(a, "integration_id"))
		if err != nil {
			return "", err
		}
		return integrationText(raw)
	})
	s.register("create_integration", "创建集成。", "!project_id !integration_type !name config:object", argument(resource, "create"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		config, _ := a["config"].(map[string]any)
		raw, err := s.db.CreateIntegration(ctx, argString(a, "project_id"), argString(a, "integration_type"), argString(a, "name"), config)
		if err != nil {
			return "", err
		}
		text, err := integrationText(raw)
		if err != nil {
			return "", err
		}
		return confirmed(r.model, argString(a, "name"), "创建", text), nil
	})
	s.register("delete_integration", "删除集成。", "!integration_id", access("delete"), func(ctx context.Context, _ Identity, a Arguments) (string, error) {
		id := argString(a, "integration_id")
		if err := s.db.DeleteIntegration(ctx, id); err != nil {
			return "", err
		}
		return confirmation(r.model, id, "删除"), nil
	})
}

func integrationText(raw json.RawMessage) (string, error) {
	var item map[string]any
	if err := json.Unmarshal(raw, &item); err != nil {
		return "", err
	}
	delete(item, "webhook_token")
	redactIntegration(item["config"])
	return jsonText(item)
}

func (s *Server) registerPersonalTools() {
	const dashboardResource = "dashboards"
	dashboards := relation{"dashboards", "Dashboard", "to_jsonb(w)"}
	access := func(action string) ToolPolicy {
		return object(dashboardResource, action, dashboards.table, "dashboard_id")
	}
	s.register("list_dashboards", "列出仪表盘。", "project_id "+pagination, collection(ToolPolicy{Resource: dashboardResource, Action: "view"}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		projects, err := s.readableProjects(ctx, i, dashboardResource)
		if err != nil {
			return "", err
		}
		p := predicates{}
		p.add("(w.owner_id=$%d OR (w.is_shared AND w.project_id IS NOT NULL))", i.Principal.UserID)
		p.filters(a, "project_id")
		if projects != nil {
			p.add("(w.project_id IS NULL OR w.project_id::text=ANY($%d::text[]))", projects)
		}
		return s.listRows(ctx, dashboards, p, "w.created_at DESC, w.id", a)
	}, "project_id", ""))
	s.register("get_dashboard", "获取仪表盘。", "!dashboard_id", access("view"), func(ctx context.Context, i Identity, a Arguments) (string, error) {
		p := predicates{}
		p.add("w.id=$%d", a["dashboard_id"])
		p.add("(w.owner_id=$%d OR (w.is_shared AND w.project_id IS NOT NULL))", i.Principal.UserID)
		return s.getRow(ctx, dashboards, p)
	})
	s.register("create_dashboard", "创建仪表盘。", "!name project_id is_shared:boolean=false layout", argument(dashboardResource, "create"), func(ctx context.Context, i Identity, a Arguments) (string, error) {
		data := pick(a, "name project_id is_shared layout")
		data["owner_id"] = i.Principal.UserID
		return s.insertRow(ctx, dashboards, data, "name")
	})
	s.register("update_dashboard", "更新自己的仪表盘。", "!dashboard_id name is_shared:boolean layout", access("edit"), func(ctx context.Context, i Identity, a Arguments) (string, error) {
		id := argString(a, "dashboard_id")
		value, err := s.db.DashboardMutate(ctx, i.Principal.UserID, id, "", "PATCH", pick(a, "name is_shared layout"))
		if err != nil {
			return "", err
		}
		text, err := jsonText(value)
		if err != nil {
			return "", err
		}
		return confirmed("Dashboard", id, "更新", text), nil
	})
	const resource = "interactions"
	notifications := relation{"notifications", "Notification", "to_jsonb(w)"}
	s.register("list_notifications", "列出自己的通知。", "user_id "+pagination, collection(ToolPolicy{Resource: resource, Action: "view"}), validate(func(ctx context.Context, i Identity, a Arguments) (string, error) {
		if a["user_id"] != nil && uuidValue(a["user_id"]) != i.Principal.UserID {
			return "", errors.New("只能查看自己的通知")
		}
		p := predicates{}
		p.add("w.recipient_id=$%d", i.Principal.UserID)
		p.scope(i, "w.project_id", false)
		return s.listRows(ctx, notifications, p, "w.created_at DESC, w.id", a)
	}, "user_id", ""))
	s.register("update_notification_preferences", "更新自己的通知偏好。", "!preference_id enabled:boolean channels", object(resource, "edit", "notification_preferences", "preference_id"), func(ctx context.Context, i Identity, a Arguments) (string, error) {
		id := argString(a, "preference_id")
		if a["enabled"] == nil && a["channels"] == nil {
			return "", errors.New("至少需要提供一个要更新的字段")
		}
		tag, err := s.db.Exec(ctx, `UPDATE notification_preferences SET enabled=COALESCE($3,enabled),channels=COALESCE($4,channels),updated_at=now() WHERE id=$1 AND user_id=$2`, id, i.Principal.UserID, a["enabled"], a["channels"])
		if err != nil {
			return "", err
		}
		if tag.RowsAffected() == 0 {
			return "", errors.New("只能更新自己的通知偏好")
		}
		return confirmation("NotificationPreference", id, "更新"), nil
	})
}
