package api

import "encoding/json"

func workflowTemplate(entity string) []map[string]any {
	var templates map[string][]map[string]any
	if err := json.Unmarshal([]byte(workflowTemplatesJSON), &templates); err != nil {
		panic(err)
	}
	return templates[entity]
}

const workflowTemplatesJSON = `{
 "requirement": [
  {
   "name": "提交评审",
   "from_status": "draft",
   "to_status": "under_review",
   "role_required": "member",
   "guard_description": "需求描述和验收标准已填写"
  },
  {
   "name": "批准需求",
   "from_status": "under_review",
   "to_status": "approved",
   "role_required": "admin",
   "guard_description": "评审意见已处理"
  },
  {
   "name": "验证完成",
   "from_status": "implemented",
   "to_status": "verified",
   "role_required": "tester",
   "guard_description": "关联测试通过"
  }
 ],
 "issue": [
  {
   "name": "完成分诊",
   "from_status": "open",
   "to_status": "triaged",
   "role_required": "member",
   "guard_description": "优先级、负责人和影响范围已确认"
  },
  {
   "name": "开始处理",
   "from_status": "triaged",
   "to_status": "in_progress",
   "role_required": "member"
  },
  {
   "name": "解决问题",
   "from_status": "in_review",
   "to_status": "resolved",
   "role_required": "tester",
   "guard_description": "修复验证通过"
  }
 ],
 "work_item": [
  {
   "name": "完成评审",
   "from_status": "needs_triage",
   "to_status": "needs_review",
   "role_required": "member",
   "guard_description": "事项描述与分类已确认"
  },
  {
   "name": "进入规划",
   "from_status": "needs_review",
   "to_status": "ready_for_planning",
   "role_required": "member",
   "guard_description": "评审通过"
  },
  {
   "name": "退回分诊",
   "from_status": "needs_review",
   "to_status": "needs_triage",
   "role_required": "admin"
  },
  {
   "name": "开始开发",
   "from_status": "ready_for_planning",
   "to_status": "in_progress",
   "role_required": "member"
  },
  {
   "name": "提交验证",
   "from_status": "in_progress",
   "to_status": "needs_validation",
   "role_required": "member",
   "guard_description": "自测通过"
  },
  {
   "name": "验证通过",
   "from_status": "needs_validation",
   "to_status": "done",
   "role_required": "tester",
   "guard_description": "验证通过",
   "is_terminal": true
  },
  {
   "name": "返工",
   "from_status": "needs_validation",
   "to_status": "in_progress",
   "role_required": "member"
  },
  {
   "name": "关闭",
   "from_status": "done",
   "to_status": "closed",
   "role_required": "admin",
   "guard_description": "终态确认",
   "is_terminal": true
  }
 ],
 "test_run": [
  {
   "name": "开始执行",
   "from_status": "planned",
   "to_status": "in_progress",
   "role_required": "tester"
  },
  {
   "name": "完成执行",
   "from_status": "in_progress",
   "to_status": "completed",
   "role_required": "tester",
   "guard_description": "无阻塞结果，失败项已建 Issue",
   "is_terminal": true
  }
 ],
 "release": [
  {
   "name": "进入发布准备",
   "from_status": "in_progress",
   "to_status": "ready",
   "role_required": "admin",
   "guard_description": "测试运行和审批门禁通过"
  },
  {
   "name": "完成发布",
   "from_status": "ready",
   "to_status": "released",
   "role_required": "owner",
   "guard_description": "发布窗口确认，回滚方案齐备",
   "is_terminal": true
  }
 ],
 "approval": [
  {
   "name": "审批通过",
   "from_status": "pending",
   "to_status": "approved",
   "role_required": "admin",
   "is_terminal": true
  },
  {
   "name": "审批拒绝",
   "from_status": "pending",
   "to_status": "rejected",
   "role_required": "admin",
   "is_terminal": true
  }
 ]
}`
