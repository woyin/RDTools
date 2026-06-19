"""AI service: requirement clarification, splitting, brainstorming, test generation."""

import json

from app.ai.providers.base import AIProvider
from app.ai.providers.google_provider import GoogleAIProvider
from app.ai.providers.openai_provider import OpenAIProvider
from app.core.observability.logging import get_logger
from app.core.observability.metrics import metrics_collector

logger = get_logger("app.ai.service")
from app.core.config import get_settings


def _get_provider() -> AIProvider:
    """Resolve the configured AI provider.

    Supports: openai, anthropic, google, local.
    The provider instance is reused across requests.
    """
    settings = get_settings()
    provider_name = settings.ai.default_provider
    if provider_name == "openai":
        return OpenAIProvider()
    elif provider_name == "anthropic":
        from app.ai.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider()
    elif provider_name == "google":
        return GoogleAIProvider()
    elif provider_name == "local":
        from app.ai.providers.local_provider import LocalProvider
        return LocalProvider()
    else:
        raise ValueError(f"Unknown AI provider: {provider_name}")


class AIService:
    def __init__(self, provider: AIProvider | None = None, feature: str | None = None) -> None:
        self.provider = provider or _get_provider()
        self.feature = feature

    # ------------------------------------------------------------------
    # Helper
    # ------------------------------------------------------------------

    def _parse_json(self, response: str) -> dict:
        """Try to parse JSON, fall back to raw_response wrapper."""
        try:
            return json.loads(response)
        except (json.JSONDecodeError, TypeError):
            logger.debug("AI response was not valid JSON, wrapping as raw_response")
            return {"raw_response": response}

    # ------------------------------------------------------------------
    # Original methods (preserved)
    # ------------------------------------------------------------------

    async def clarify_requirement(self, requirement_text: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的需求分析师。你的任务是分析给定的需求描述，"
                    "找出其中模糊、不完整或可能产生歧义的部分，并提出澄清建议。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "issues": 发现的问题列表，每个问题包含 "description" 和 "suggestion"\n'
                    '- "improved_description": 改进后的需求描述\n'
                    '- "questions": 需要向需求提出者确认的问题列表'
                ),
            },
            {
                "role": "user",
                "content": f"请分析以下需求并提出澄清建议：\n\n{requirement_text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def split_requirement(
        self, requirement_text: str, requirement_type: str
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的需求分析师。你的任务是将一个大的需求拆分为更小的、"
                    "可管理的子需求。每个子需求应该是独立可交付的。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "sub_requirements": 子需求列表，每个包含 "title", "description", '
                    '"type", "priority", "acceptance_criteria"\n'
                    '- "rationale": 拆分的理由和说明'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请将以下{requirement_type}类型的需求拆分为子需求：\n\n"
                    f"{requirement_text}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def brainstorm_requirement(
        self, requirement_text: str, context: str = ""
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个经验丰富的产品经理和技术架构师。你的任务是围绕给定的需求进行头脑风暴，"
                    "提供多角度的思考和建议。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "perspectives": 从不同角度的分析列表，每个包含 "angle" 和 "insights"\n'
                    '- "risks": 潜在风险列表\n'
                    '- "opportunities": 可能的机会和改进点\n'
                    '- "technical_considerations": 技术实现方面的考虑\n'
                    '- "user_impact": 对用户的影响分析'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请围绕以下需求进行头脑风暴：\n\n{requirement_text}"
                    + (f"\n\n背景信息：{context}" if context else "")
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_test_cases(
        self, requirement_text: str, test_type: str = "functional"
    ) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的测试工程师。你的任务是根据给定的需求生成测试用例。\n"
                    "请以JSON格式返回，包含以下字段：\n"
                    '- "test_cases": 测试用例列表，每个包含 "title", "description", '
                    '"preconditions", "steps"(步骤列表), "expected_result", "priority"\n'
                    '- "coverage_notes": 测试覆盖说明'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请为以下需求生成{test_type}类型的测试用例：\n\n"
                    f"{requirement_text}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def clarify_work_item(self, raw_text: str) -> dict:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 RDTools 的研发事项整理助手。请把原始输入整理成一个结构化研发事项。"
                    "只返回 JSON，字段包括 title, description, type, priority, "
                    "acceptance_criteria, risk, split_suggestions, routing_suggestions。"
                    "type 只能是 requirement, bug, change, task, idea, decision_follow_up, technical_debt。"
                    "priority 只能是 critical, high, medium, low。"
                ),
            },
            {"role": "user", "content": raw_text},
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def draft_release_notes(self, release_context: str) -> str:
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 RDTools 的发布经理助手。请基于发布上下文生成中文发布说明，"
                    "包含发布摘要、已完成事项、验证状态、已知风险和回滚/跟进建议。"
                ),
            },
            {"role": "user", "content": release_context},
        ]
        return await self.provider.chat_completion(messages)

    async def chat(self, messages: list[dict[str, str]]) -> str:
        system_message = {
            "role": "system",
            "content": (
                "你是RDTools研发管理工具的AI助手。你可以帮助用户进行需求分析、"
                "测试用例设计、项目规划等研发相关的工作。请用中文回答。"
            ),
        }
        full_messages = [system_message] + messages
        return await self.provider.chat_completion(full_messages)

    # ------------------------------------------------------------------
    # SP2 new methods
    # ------------------------------------------------------------------

    async def parse_requirements(
        self, raw_text: str, project_id: str | None = None, source: str | None = None
    ) -> dict:
        """Parse raw text into structured requirements."""
        context_info = ""
        if project_id:
            context_info += f"\n项目ID: {project_id}"
        if source:
            context_info += f"\n来源: {source}"

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个专业的需求分析助手。请将原始文本解析为结构化的需求列表。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "requirements": 需求列表，每个包含 "title", "description", "type", '
                    '"priority", "acceptance_criteria", "tags"\n'
                    '- "summary": 原始文本的整体摘要\n'
                    '- "ambiguities": 发现的模糊点列表'
                ),
            },
            {
                "role": "user",
                "content": f"请解析以下原始文本为结构化需求：\n\n{raw_text}{context_info}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def analyze_requirement(
        self, text: str, analysis_types: list[str] | None = None
    ) -> dict:
        """Analyze a requirement from multiple dimensions."""
        types_str = ", ".join(analysis_types) if analysis_types else "completeness, consistency, feasibility, testability"

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个资深的软件质量工程师。请从以下维度分析需求："
                    f"{types_str}\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "analysis": 分析结果列表，每个包含 "dimension", "score"(1-10), '
                    '"findings"(发现列表), "recommendations"(建议列表)\n'
                    '- "overall_score": 综合评分\n'
                    '- "critical_issues": 需要立即处理的关键问题'
                ),
            },
            {
                "role": "user",
                "content": f"请分析以下需求：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def decompose_requirement(
        self, text: str, strategy: str = "horizontal"
    ) -> dict:
        """Decompose a requirement into smaller deliverables."""
        strategy_desc = {
            "horizontal": "按功能模块水平拆分",
            "vertical": "按端到端用户场景垂直拆分",
            "incremental": "按增量交付拆分（先核心后扩展）",
        }.get(strategy, strategy)

        messages = [
            {
                "role": "system",
                "content": (
                    f"你是一个专业的需求工程师。请将需求按照「{strategy_desc}」策略进行分解。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "items": 分解后的工作项列表，每个包含 "title", "description", '
                    '"type", "priority", "estimated_effort", "dependencies"(依赖的其他项ID)\n'
                    '- "strategy": 使用的分解策略\n'
                    '- "total_items": 分解出的总项数\n'
                    '- "critical_path": 关键路径上的项ID列表'
                ),
            },
            {
                "role": "user",
                "content": f"请分解以下需求：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_stories(self, text: str) -> dict:
        """Generate user stories from requirement text."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个敏捷开发教练。请将需求转化为用户故事。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "stories": 用户故事列表，每个包含 "title", "as_a"(作为...), '
                    '"i_want"(我想要...), "so_that"(以便...), '
                    '"acceptance_criteria"(验收标准列表), "story_points"(估算点数), '
                    '"priority"\n'
                    '- "epics": 如果需要，归类到Epic中\n'
                    '- "total_points": 所有故事点总数'
                ),
            },
            {
                "role": "user",
                "content": f"请将以下需求转化为用户故事：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_test_plan(self, text: str) -> dict:
        """Generate a comprehensive test plan from requirement text."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个测试架构师。请根据需求生成完整的测试计划。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "test_strategy": 测试策略描述\n'
                    '- "test_levels": 测试级别列表（单元、集成、系统、验收），每个包含 '
                    '"level", "scope", "approach", "exit_criteria"\n'
                    '- "test_scenarios": 测试场景列表，每个包含 '
                    '"name", "description", "priority", "test_type"\n'
                    '- "resource_needs": 资源需求\n'
                    '- "risks": 测试风险及应对措施\n'
                    '- "timeline": 建议的时间安排'
                ),
            },
            {
                "role": "user",
                "content": f"请为以下需求生成测试计划：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def analyze_test_coverage(self, text: str) -> dict:
        """Analyze test coverage for a requirement."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个测试覆盖率分析专家。请分析需求的测试覆盖情况。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "coverage_percentage": 估算覆盖率百分比\n'
                    '- "covered_areas": 已覆盖的区域列表\n'
                    '- "uncovered_areas": 未覆盖的区域列表\n'
                    '- "risk_areas": 高风险未覆盖区域\n'
                    '- "recommendations": 改进建议\n'
                    '- "priority_gaps": 优先需要补充的测试'
                ),
            },
            {
                "role": "user",
                "content": f"请分析以下需求的测试覆盖情况：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_acceptance_checklist(self, text: str) -> dict:
        """Generate an acceptance checklist for a work item."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个质量保证专家。请为工作项生成验收检查清单。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "checklist": 检查项列表，每个包含 "category", "item", '
                    '"is_required"(boolean), "verification_method"\n'
                    '- "categories": 类别列表\n'
                    '- "total_items": 总检查项数\n'
                    '- "critical_items": 关键检查项数量'
                ),
            },
            {
                "role": "user",
                "content": f"请为以下工作项生成验收检查清单：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def verify_acceptance(self, text: str, criteria: list[str] | None = None) -> dict:
        """Verify if a work item meets acceptance criteria."""
        criteria_text = "\n".join(f"- {c}" for c in criteria) if criteria else "请根据内容自行推导验收标准"

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个验收测试专家。请验证工作项是否满足验收标准。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "verification_results": 验证结果列表，每个包含 '
                    '"criterion", "status"(pass/fail/partial), "evidence", "notes"\n'
                    '- "overall_status": 总体状态 (pass/fail/partial)\n'
                    '- "pass_rate": 通过率百分比\n'
                    '- "blockers": 阻塞项列表\n'
                    '- "recommendations": 改进建议'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请验证以下内容是否满足验收标准：\n\n"
                    f"工作项内容：\n{text}\n\n"
                    f"验收标准：\n{criteria_text}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_acceptance_report(self, text: str) -> dict:
        """Generate an acceptance report for a work item."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目验收专家。请生成验收报告。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "executive_summary": 执行摘要\n'
                    '- "scope_verification": 范围验证结果\n'
                    '- "quality_metrics": 质量指标\n'
                    '- "test_results_summary": 测试结果摘要\n'
                    '- "open_issues": 遗留问题列表\n'
                    '- "risk_assessment": 风险评估\n'
                    '- "recommendation": 验收建议 (accept/conditional_accept/reject)\n'
                    '- "sign_off_checklist": 签收检查项\n'
                ),
            },
            {
                "role": "user",
                "content": f"请为以下工作项生成验收报告：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def suggest_schedule(
        self, work_items_json: str, project_context_json: str | None = None
    ) -> dict:
        """Suggest a project schedule based on work items."""
        context_block = f"\n项目上下文：\n{project_context_json}" if project_context_json else ""

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目计划专家。请根据工作项列表建议项目排期。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "phases": 阶段列表，每个包含 "name", "start_week", "end_week", '
                    '"work_items"(分配到此阶段的工作项ID), "milestones"\n'
                    '- "dependencies": 依赖关系列表\n'
                    '- "critical_path": 关键路径\n'
                    '- "estimated_duration_weeks": 预估总工期(周)\n'
                    '- "resource_recommendations": 资源建议\n'
                    '- "risk_factors": 排期风险因素'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请为以下工作项建议排期：\n\n{work_items_json}"
                    f"{context_block}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def detect_risks(self, project_context_json: str) -> dict:
        """Detect risks from project context data."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目风险管理专家。请分析项目上下文数据，识别潜在风险。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "risks": 风险列表，每个包含 "title", "description", '
                    '"type"(schedule/quality/scope/resource/dependency), '
                    '"severity"(low/medium/high/critical), '
                    '"probability"(low/medium/high), '
                    '"evidence"(证据), "suggested_action"(建议措施)\n'
                    '- "risk_heatmap": 风险热力图概要\n'
                    '- "top_risks": 最需要关注的Top风险\n'
                    '- "mitigation_plan": 整体缓解计划'
                ),
            },
            {
                "role": "user",
                "content": f"请分析以下项目上下文，识别潜在风险：\n\n{project_context_json}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def predict_completion(self, text: str) -> dict:
        """Predict completion probability and timeline."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目进度预测专家。请根据提供的数据预测完成情况。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "predicted_completion_date": 预测完成日期\n'
                    '- "confidence_level": 置信度 (low/medium/high)\n'
                    '- "on_track_probability": 按时完成概率(百分比)\n'
                    '- "factors_analysis": 影响因素分析列表\n'
                    '- "bottlenecks": 瓶颈识别\n'
                    '- "recommendations": 加速建议\n'
                ),
            },
            {
                "role": "user",
                "content": f"请根据以下数据预测完成情况：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def retrospective(self, text: str) -> dict:
        """Generate a sprint retrospective analysis."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个敏捷教练。请根据Sprint数据生成回顾分析。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "what_went_well": 做得好的方面列表\n'
                    '- "what_could_improve": 可以改进的方面列表\n'
                    '- "action_items": 行动项列表，每个包含 "action", "owner", "priority"\n'
                    '- "velocity_analysis": 速率分析\n'
                    '- "team_health": 团队健康度评估\n'
                    '- "metrics_summary": 指标摘要（完成率、缺陷率等）\n'
                ),
            },
            {
                "role": "user",
                "content": f"请对以下Sprint数据进行回顾分析：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_daily_report(self, text: str) -> dict:
        """Generate a daily standup/report."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目管理助手。请根据项目数据生成每日站会报告。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "date": 报告日期\n'
                    '- "completed_yesterday": 昨日完成事项列表\n'
                    '- "planned_today": 今日计划事项列表\n'
                    '- "blockers": 阻塞问题列表\n'
                    '- "highlights": 重要亮点\n'
                    '- "overall_status": 整体状态 (on_track/at_risk/off_track)'
                ),
            },
            {
                "role": "user",
                "content": f"请根据以下数据生成每日报告：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def generate_weekly_report(self, text: str) -> dict:
        """Generate a weekly progress report."""
        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目管理助手。请根据项目数据生成本周进度报告。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "week_summary": 本周摘要\n'
                    '- "completed_items": 已完成事项列表\n'
                    '- "in_progress_items": 进行中事项列表\n'
                    '- "upcoming_items": 下周计划事项\n'
                    '- "metrics": 关键指标（完成率、燃尽图概要等）\n'
                    '- "risks_and_issues": 风险和问题\n'
                    '- "decisions_needed": 需要决策的事项'
                ),
            },
            {
                "role": "user",
                "content": f"请根据以下数据生成本周报告：\n\n{text}",
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def analyze_dependencies(
        self, items_json: str, links_json: str | None = None
    ) -> dict:
        """Analyze dependencies between work items."""
        links_block = f"\n\n关联关系数据：\n{links_json}" if links_json else ""

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个项目依赖分析专家。请分析工作项之间的依赖关系。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "dependency_graph": 依赖图，包含 "nodes"(节点列表) 和 '
                    '"edges"(边列表，每条边包含 source, target, type, strength)\n'
                    '- "critical_path": 关键路径\n'
                    '- "circular_dependencies": 循环依赖列表\n'
                    '- "high_risk_items": 高风险项（依赖多的项）\n'
                    '- "parallel_work_opportunities": 可并行的工作机会\n'
                    '- "recommendations": 优化建议'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请分析以下工作项的依赖关系：\n\n{items_json}"
                    f"{links_block}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)

    async def estimate_effort(
        self, text: str, context_json: str | None = None
    ) -> dict:
        """Estimate effort for a work item."""
        context_block = f"\n\n上下文信息：\n{context_json}" if context_json else ""

        messages = [
            {
                "role": "system",
                "content": (
                    "你是一个研发工作量估算专家。请对工作项进行工作量估算。\n"
                    "以JSON格式返回，包含以下字段：\n"
                    '- "estimate_hours": 预估工时（小时）\n'
                    '- "estimate_range": 估算范围，包含 "optimistic", "most_likely", "pessimistic"\n'
                    '- "story_points": 故事点数(如果适用)\n'
                    '- "complexity": 复杂度 (low/medium/high)\n'
                    '- "breakdown": 工时分解，如设计、开发、测试、文档等\n'
                    '- "assumptions": 估算假设\n'
                    '- "risks": 影响估算的风险因素'
                ),
            },
            {
                "role": "user",
                "content": (
                    f"请估算以下工作项的工作量：\n\n{text}"
                    f"{context_block}"
                ),
            },
        ]
        response = await self.provider.chat_completion(messages)
        return self._parse_json(response)


def get_ai_service() -> AIService:
    return AIService()
