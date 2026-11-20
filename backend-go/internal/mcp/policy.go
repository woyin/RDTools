package mcp

import (
	"context"
	"errors"
	"fmt"
	"slices"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/woyin/RDTools/backend-go/internal/authz"
)

type ToolPolicy struct {
	Resource           string
	Action             string
	ProjectSource      string
	Object             string
	ObjectIDArgument   string
	ParentTypeArgument string
	ParentIDArgument   string
	ProjectVia         []string
	Collection         bool
}

var errObjectNotFound = errors.New("对象不存在")

var polymorphicParents = map[string]string{
	"work_item": "work_items", "requirement": "work_items", "issue": "work_items",
}

func uuidValue(value any) string {
	raw, ok := value.(string)
	if !ok {
		return ""
	}
	var id pgtype.UUID
	if id.Scan(raw) != nil || !id.Valid {
		return ""
	}
	normalized, _ := id.Value()
	return normalized.(string)
}

func (s *Server) authorize(ctx context.Context, identity Identity, policy ToolPolicy, args Arguments) error {
	if err := requireIdentity(identity); err != nil {
		return err
	}
	action := policy.Action
	if action == "" {
		action = "view"
	}
	if !authz.ValidResource(policy.Resource) || !authz.ValidAction(action) {
		return errors.New("无效的工具授权策略")
	}
	var project *string
	var err error
	declared := uuidValue(args["project_id"])
	if args["project_id"] != nil && declared == "" {
		return errors.New("无效的 project_id")
	}
	switch policy.ProjectSource {
	case "", "none":
	case "argument":
		if declared != "" {
			project = &declared
		}
	case "object":
		key := policy.ObjectIDArgument
		if key == "" {
			key = "id"
		}
		id := uuidValue(args[key])
		if id == "" {
			return fmt.Errorf("缺少对象参数 %s", key)
		}
		project, err = s.objectProject(ctx, policy.Object, id, policy.ProjectVia)
		if errors.Is(err, pgx.ErrNoRows) {
			return errObjectNotFound
		}
		if err != nil {
			return err
		}
		if declared != "" && project != nil && declared != *project {
			return errors.New("参数项目与对象所属项目不一致")
		}
	case "parent":
		typeKey, idKey := policy.ParentTypeArgument, policy.ParentIDArgument
		if typeKey == "" {
			typeKey = "entity_type"
		}
		if idKey == "" {
			idKey = "entity_id"
		}
		entityType, _ := args[typeKey].(string)
		object, ok := polymorphicParents[entityType]
		if !ok {
			return fmt.Errorf("未知的实体类型 %s", entityType)
		}
		id := uuidValue(args[idKey])
		if id == "" {
			return fmt.Errorf("缺少父对象参数 %s", idKey)
		}
		project, err = s.objectProject(ctx, object, id, nil)
		if errors.Is(err, pgx.ErrNoRows) {
			return errors.New("父对象不存在")
		}
		if err != nil {
			return err
		}
		if project == nil {
			return errors.New("父对象不属于任何项目")
		}
		if declared != "" && declared != *project {
			return errors.New("参数项目与父对象所属项目不一致")
		}
	default:
		return errors.New("无效的工具项目策略")
	}
	if project == nil {
		if policy.Resource == "projects" && action != "view" && (!identity.Principal.IsAdmin || len(identity.Projects) > 0) {
			return errors.New("全局项目设置仅允许无项目 scope 限制的系统管理员修改")
		}
		if policy.Object == "work_items" && !identity.Principal.IsAdmin {
			var reporter *string
			err := s.db.QueryRow(ctx, "SELECT reporter_id::text FROM work_items WHERE id=$1", uuidValue(args[policy.ObjectIDArgument])).Scan(&reporter)
			if err != nil {
				return err
			}
			if reporter == nil || *reporter != identity.Principal.UserID {
				return errors.New("无权访问该事项")
			}
		}
		return nil
	}
	if len(identity.Projects) > 0 && !slices.Contains(identity.Projects, *project) {
		return errors.New("凭据 scope 不包含该项目")
	}
	return authz.EnsureProjectPermission(ctx, s.db, identity.Principal, project, policy.Resource, action)
}

func (s *Server) objectProject(ctx context.Context, object, id string, via []string) (*string, error) {
	var query string
	switch object {
	case "work_items", "sprints", "wiki_spaces", "saved_filters", "test_cases", "test_runs", "releases", "custom_fields", "dashboards", "integrations", "outbound_webhooks", "notification_preferences":
		query = "SELECT project_id::text FROM " + object + " WHERE id=$1"
	case "portfolios", "teams":
		query = "SELECT NULL::text FROM " + object + " WHERE id=$1"
	case "wiki_pages":
		if !slices.Equal(via, []string{"space"}) {
			return nil, errors.New("无效的 Wiki 项目关系")
		}
		query = `SELECT s.project_id::text FROM wiki_pages p LEFT JOIN wiki_spaces s ON s.id=p.space_id WHERE p.id=$1`
	case "comments":
		query = `SELECT w.project_id::text FROM comments c JOIN work_items w ON w.id=c.entity_id AND c.entity_type IN ('work_item','requirement','issue') WHERE c.id=$1`
	default:
		return nil, errors.New("无效的工具对象策略")
	}
	var project *string
	err := s.db.QueryRow(ctx, query, id).Scan(&project)
	return project, err
}
