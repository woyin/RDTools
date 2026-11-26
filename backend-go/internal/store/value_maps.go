package store

import (
	"context"
	"math"
	"slices"
	"strings"
	"time"
)

type valueMapStage struct {
	Key         string `json:"key"`
	Label       string `json:"label"`
	Description string `json:"description"`
}

var valueMapStages = []valueMapStage{
	{"discover", "识别价值", "待整理、评审中的想法和问题"},
	{"plan", "规划方案", "已准备进入计划或排期的事项"},
	{"build", "交付中", "正在实施的需求、任务和缺陷"},
	{"validate", "验证价值", "等待验收、测试或业务验证的事项"},
	{"realized", "已实现", "已完成或关闭，可沉淀价值证据"},
}

type valueMapNode struct {
	ID              string         `json:"id"`
	Type            string         `json:"type"`
	Title           string         `json:"title"`
	Outcome         string         `json:"outcome"`
	Stage           string         `json:"stage"`
	Status          *string        `json:"status"`
	Priority        *string        `json:"priority"`
	WorkItemType    *string        `json:"work_item_type"`
	Progress        float64        `json:"progress"`
	Risk            *string        `json:"risk"`
	Metrics         []string       `json:"metrics"`
	Personas        []string       `json:"personas"`
	DueDate         *string        `json:"due_date"`
	ItemCount       int            `json:"item_count"`
	RealizedCount   int            `json:"realized_count"`
	AtRiskCount     int            `json:"at_risk_count"`
	WeightedValue   float64        `json:"weighted_value"`
	RequirementID   *string        `json:"requirement_id"`
	RequirementType *string        `json:"requirement_type"`
	BATypeCounts    map[string]int `json:"ba_type_counts"`
}

type valueMapLink struct {
	ID     string `json:"id"`
	Source string `json:"source"`
	Target string `json:"target"`
	Label  string `json:"label"`
}

type valueMapSummary struct {
	Total           int     `json:"total_items"`
	Realized        int     `json:"realized_items"`
	Validation      int     `json:"validation_items"`
	AtRisk          int     `json:"at_risk_items"`
	AverageProgress float64 `json:"average_progress"`
	WeightedValue   float64 `json:"weighted_value"`
	RealizationRate float64 `json:"realization_rate"`
}

type valueMapResponse struct {
	ProjectID         string          `json:"project_id"`
	OutcomeFilter     *string         `json:"outcome_filter"`
	Stages            []valueMapStage `json:"stages"`
	Nodes             []valueMapNode  `json:"nodes"`
	Links             []valueMapLink  `json:"links"`
	Summary           valueMapSummary `json:"summary"`
	AvailableOutcomes []string        `json:"available_outcomes"`
}

func valueMapTags(raw string) map[string][]string {
	result := map[string][]string{}
	for _, part := range strings.FieldsFunc(raw, func(r rune) bool { return strings.ContainsRune(",;，；\n", r) }) {
		part = strings.TrimSpace(part)
		k, v, ok := strings.Cut(part, ":")
		if !ok {
			k, v = "tag", part
		}
		v = strings.TrimSpace(v)
		if v != "" {
			k = strings.ToLower(strings.TrimSpace(k))
			result[k] = append(result[k], v)
		}
	}
	return result
}

func appendValueMapUnique(dst []string, values ...string) []string {
	for _, v := range values {
		if !slices.Contains(dst, v) {
			dst = append(dst, v)
		}
	}
	return dst
}

func roundValueMap(value, scale float64) float64 { return math.RoundToEven(value*scale) / scale }

// ProjectValueMap builds the read-only value map of one project. It runs plain
// pool reads (no transaction, no locks). A missing project returns a 404 rule
// error. Work items group by value, outcome or goal tag; filter limits the
// result to one outcome while AvailableOutcomes still lists all of them.
func (s *Store) ProjectValueMap(ctx context.Context, project string, filter *string) (valueMapResponse, error) {
	response := valueMapResponse{ProjectID: project, OutcomeFilter: filter, Stages: valueMapStages, Nodes: []valueMapNode{}, Links: []valueMapLink{}, AvailableOutcomes: []string{}}
	var exists bool
	if err := s.pool.QueryRow(ctx, `SELECT EXISTS(SELECT 1 FROM projects WHERE id=$1::uuid)`, project).Scan(&exists); err != nil {
		return response, err
	}
	if !exists {
		return response, RuleError{Status: 404, Detail: "项目不存在"}
	}
	groups, err := s.valueMapLoadGroups(ctx, project, filter, &response)
	if err != nil {
		return response, err
	}
	valueMapAssemble(&response, groups)
	return response, nil
}

// valueMapLoadGroups reads the project's work items, records every outcome in
// response.AvailableOutcomes, and returns the nodes that pass filter grouped
// by outcome. It also counts items in the validate stage.
func (s *Store) valueMapLoadGroups(ctx context.Context, project string, filter *string, response *valueMapResponse) (map[string][]valueMapNode, error) {
	rows, err := s.pool.Query(ctx, `SELECT id::text,title,status,priority,type,coalesce(tags,''),coalesce(completion_percentage,0),risk,due_date::text,requirement_kind FROM work_items WHERE project_id=$1::uuid ORDER BY created_at,id`, project)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	groups := map[string][]valueMapNode{}
	today := time.Now().Format("2006-01-02")
	for rows.Next() {
		node := valueMapNode{Type: "work_item", ItemCount: 1, BATypeCounts: map[string]int{}}
		var id, rawTags string
		if err := rows.Scan(&id, &node.Title, &node.Status, &node.Priority, &node.WorkItemType, &rawTags, &node.Progress, &node.Risk, &node.DueDate, &node.RequirementType); err != nil {
			return nil, err
		}
		tags := valueMapTags(rawTags)
		node.Outcome = "未归类价值目标"
		for _, key := range []string{"value", "outcome", "goal"} {
			if len(tags[key]) > 0 {
				node.Outcome = tags[key][0]
				break
			}
		}
		response.AvailableOutcomes = appendValueMapUnique(response.AvailableOutcomes, node.Outcome)
		if filter != nil && *filter != "" && node.Outcome != *filter {
			continue
		}
		valueMapFillWorkItemNode(&node, id, tags, today)
		if node.Stage == "validate" {
			response.Summary.Validation++
		}
		groups[node.Outcome] = append(groups[node.Outcome], node)
	}
	return groups, rows.Err()
}

// valueMapFillWorkItemNode sets stage, risk flag, weighted value, metrics,
// personas and requirement fields on a work item node. today is a YYYY-MM-DD
// string used for the overdue check.
func valueMapFillWorkItemNode(node *valueMapNode, id string, tags map[string][]string, today string) {
	stages := map[string]string{"ready_for_planning": "plan", "in_progress": "build", "needs_validation": "validate", "done": "realized", "closed": "realized"}
	weights := map[string]float64{"critical": 5, "high": 3, "medium": 2, "low": 1}
	node.ID = "work-item:" + id
	node.Stage = "discover"
	if node.Status != nil && stages[*node.Status] != "" {
		node.Stage = stages[*node.Status]
	}
	if node.Stage == "realized" {
		node.RealizedCount = 1
	}
	if (node.Priority != nil && *node.Priority == "critical") || (node.Risk != nil && *node.Risk != "") || (node.DueDate != nil && *node.DueDate < today && node.RealizedCount == 0) {
		node.AtRiskCount = 1
	}
	weight := 2.0
	if node.Priority != nil && weights[*node.Priority] != 0 {
		weight = weights[*node.Priority]
	}
	node.WeightedValue = roundValueMap(weight*max(0, min(100, node.Progress))/100, 100)
	node.Metrics = appendValueMapUnique([]string{}, tags["metric"]...)
	node.Personas = appendValueMapUnique([]string{}, tags["persona"]...)
	if node.RequirementType != nil && *node.RequirementType != "" {
		node.RequirementID = &id
	} else {
		node.RequirementType = nil
		if len(tags["requirement_type"]) > 0 {
			node.RequirementType = &tags["requirement_type"][0]
		}
	}
}

// valueMapAssemble turns grouped work item nodes into outcome nodes, links,
// ordered nodes and the rounded summary on response.
func valueMapAssemble(response *valueMapResponse, groups map[string][]valueMapNode) {
	for _, outcome := range response.AvailableOutcomes {
		items := groups[outcome]
		if len(items) == 0 {
			continue
		}
		group := valueMapNode{ID: "outcome:" + outcome, Type: "outcome", Title: outcome, Outcome: outcome, Stage: "outcome", ItemCount: len(items), Metrics: []string{}, Personas: []string{}, BATypeCounts: map[string]int{}}
		for _, item := range items {
			group.Progress += item.Progress
			group.RealizedCount += item.RealizedCount
			group.AtRiskCount += item.AtRiskCount
			group.WeightedValue += item.WeightedValue
			group.Metrics = appendValueMapUnique(group.Metrics, item.Metrics...)
			group.Personas = appendValueMapUnique(group.Personas, item.Personas...)
			if item.RequirementType != nil {
				group.BATypeCounts[*item.RequirementType]++
			}
			response.Links = append(response.Links, valueMapLink{ID: group.ID + "->" + item.ID, Source: group.ID, Target: item.ID, Label: "支撑"})
		}
		response.Summary.Total += group.ItemCount
		response.Summary.Realized += group.RealizedCount
		response.Summary.AtRisk += group.AtRiskCount
		response.Summary.WeightedValue += group.WeightedValue
		response.Summary.AverageProgress += group.Progress
		group.Progress = roundValueMap(group.Progress/float64(group.ItemCount), 10)
		group.WeightedValue = roundValueMap(group.WeightedValue, 100)
		response.Nodes = append(response.Nodes, group)
		for _, item := range items {
			item.Progress = roundValueMap(item.Progress, 10)
			response.Nodes = append(response.Nodes, item)
		}
	}
	if total := float64(response.Summary.Total); total > 0 {
		response.Summary.AverageProgress = roundValueMap(response.Summary.AverageProgress/total, 10)
		response.Summary.RealizationRate = roundValueMap(float64(response.Summary.Realized)/total, 1000)
		response.Summary.WeightedValue = roundValueMap(response.Summary.WeightedValue, 100)
	}
}
