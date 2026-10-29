"""Agent Runtime — a provider-agnostic ReAct loop.

Design goals
------------
* Turn the existing "single-shot" AI helpers into an autonomous multi-step
  agent without modifying any provider.
* Work on *every* configured provider (OpenAI / Anthropic / Google / local
  Ollama). Because not all of them expose native function-calling, we use a
  **text-based ReAct protocol**: the model emits one JSON action per turn and
  we parse it.
* Persist every run + step to the database (``agent_runs`` / ``agent_run_steps``)
  and write audit-log entries for full traceability.
* Support human-in-the-loop: tools flagged ``requires_approval`` pause the run
  by raising :class:`ApprovalRequired`, which the caller surfaces as a pending
  ``ApprovalRequest``.

Protocol (model -> runtime), one JSON object per turn::

    {"thought": "...", "action": {"tool": "clarify_requirement",
                                  "arguments": {"requirement_text": "..."}},
     "final": false}

    # or, when done:
    {"thought": "已完成", "action": null, "final": true, "answer": "...总结..."}
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from typing import Any


from app.ai.agents.tools import (
    AGENT_TOOLS,
    AgentTool,
    call_tool,
    get_tool,
)
from app.ai.providers.base import AIProvider
from app.ai.service import AIService
from app.core.observability.logging import get_logger

logger = get_logger("app.ai.agents.runtime")

MAX_STEPS_DEFAULT = 8


class AgentRunStatus(str, Enum):
    running = "running"
    completed = "completed"
    failed = "failed"
    awaiting_approval = "awaiting_approval"
    cancelled = "cancelled"


@dataclass
class AgentStep:
    """One step in the agent transcript (also the persisted shape)."""

    index: int
    thought: str
    tool: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    observation: str | None = None
    error: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


AgentEvent = dict[str, Any]


class ApprovalRequired(Exception):
    """Raised when a tool needs human approval before it can run.

    ``extra_payload`` carries structured data the caller should attach to the
    ApprovalRequest payload — e.g. the Findings list produced by the injected
    review_diff pass (ADR-0001 Branch F, Q3a decision p2).
    """

    def __init__(
        self,
        tool: AgentTool,
        arguments: dict[str, Any],
        step: AgentStep,
        *,
        extra_payload: dict[str, Any] | None = None,
    ):
        self.tool = tool
        self.arguments = arguments
        self.step = step
        self.extra_payload = extra_payload or {}
        super().__init__(f"Tool '{tool.name}' requires approval")


class AgentRuntime:
    """Runs a ReAct loop over the registered tools.

    The runtime is intentionally provider-agnostic: it only needs an
    :class:`AIProvider` that implements ``chat_completion``.
    """

    intent_recorder: Any | None = None

    SYSTEM_PROMPT = (
        "你是 RDTools 的自主研发助理 Agent。你可以通过调用工具来完成多步任务。\n"
        "每一轮你必须严格输出 **一个 JSON 对象**（不要输出 markdown 代码块，"
        "不要输出多余文字），格式如下：\n"
        '{"thought": "你的推理（简短）", '
        '"action": {"tool": "工具名", "arguments": {...}}, "final": false}\n'
        "当你已经得到足够信息可以回答用户时，输出：\n"
        '{"thought": "已完成", "action": null, "final": true, '
        '"answer": "给用户的最终总结（中文）"}\n'
        "规则：\n"
        "1. 每轮只调用一个工具。\n"
        "2. 必须基于工具返回的 observation 继续推理。\n"
        "3. 不要编造工具名或参数；参数必须符合 schema。\n"
        "4. 一般 3-6 步内完成；完成后立即设置 final=true 并给出 answer。\n"
    )

    def __init__(
        self,
        provider: AIProvider,
        service: AIService | None = None,
        *,
        max_steps: int = MAX_STEPS_DEFAULT,
    ) -> None:
        self.provider = provider
        self.service = service or AIService(provider=provider)
        self.max_steps = max_steps
        # R10: optional async (index, tool_name, arguments) hook persisting
        # the tool intent BEFORE execution; the service binds a DB-backed one.
        self.intent_recorder = None
        # Application orchestration supplies a durable tool-effect boundary.
        self.tool_executor: Any | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run(
        self,
        goal: str,
        *,
        context: str | None = None,
        on_step: Callable[..., Any] | None = None,
    ) -> AgentRunResult:
        """Execute the agent loop to completion (or until approval needed).

        Thin consumer over :meth:`run_events`. ``on_step`` is invoked with
        each finalized :class:`AgentStep`; the router uses it to persist steps.
        """
        steps: list[AgentStep] = []
        final_answer = ""
        final_status = AgentRunStatus.failed
        async for event in self.run_events(goal, context=context, on_step=on_step):
            etype = event.get("type")
            step = event.get("step")
            if etype == "step" and isinstance(step, AgentStep):
                steps.append(step)
                if event.get("final"):
                    final_answer = step.observation or ""
                    final_status = AgentRunStatus.completed
            elif etype == "step_budget_exhausted":
                final_status = AgentRunStatus.failed
                final_answer = "达到最大步数仍未完成。"
        return AgentRunResult(status=final_status, steps=steps, answer=final_answer)

    async def _record_step(
        self, steps: list[AgentStep], on_step: Callable[..., Any] | None, step: AgentStep
    ) -> None:
        """Persist a step in the transcript and notify the caller."""
        steps.append(step)
        if on_step:
            await _maybe_await(on_step, step)

    def _resume_transcript(
        self, messages: list[dict[str, str]], resume_steps: Sequence[AgentStep]
    ) -> int:
        """Replay saved steps into the transcript; return the next step index."""
        for saved in resume_steps:
            if saved.tool:
                messages.append({"role": "assistant", "content": json.dumps({
                    "thought": "", "action": {"tool": saved.tool, "arguments": saved.arguments},
                    "final": False,
                }, ensure_ascii=False)})
            messages.append({"role": "user", "content": (
                f"已记录步骤 {saved.index} 的结果：\n{self._observation_text(saved)}"
            )})
        return max((saved.index for saved in resume_steps), default=-1) + 1

    @staticmethod
    def _no_action_hint(raw: str) -> list[dict[str, str]]:
        """Assistant echo plus the nudge to conclude without a tool call."""
        return [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": (
                "你既没有调用工具也没有给出 final 答案。"
                "请基于已有信息直接给出 final=true 的最终答案。"
            )},
        ]

    @staticmethod
    def _unknown_tool_hint(raw: str, tool_name: str | None) -> list[dict[str, str]]:
        """Assistant echo plus the list of tools the model may choose from."""
        return [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": (
                f"工具 '{tool_name}' 不存在。"
                f"请从可用工具中选择：{[t.name for t in AGENT_TOOLS]}"
            )},
        ]

    def _tool_feedback_messages(
        self, raw: str, step: AgentStep
    ) -> list[dict[str, str]]:
        """Assistant echo plus the observation fed back into the transcript."""
        return [
            {"role": "assistant", "content": raw},
            {"role": "user", "content": (
                "工具调用结果 (observation):\n" + self._observation_text(step)
            )},
        ]

    async def _review_payload_for(self, tool: AgentTool, step: AgentStep) -> dict[str, Any]:
        """ADR-0001 Branch F (Q3a, p2): for open_pr, auto-run an independent
        review_diff pass BEFORE raising ApprovalRequired, so the approval
        always carries structured Findings. Review is part of the gate, not a
        tool the agent schedules. Findings feed the payload + the release
        condition (any non-no-op -> human approval required)."""
        if tool.name != "open_pr" or self.service is None:
            return {}
        try:
            from app.ai.agents.review_diff import (
                ReviewOutcome,
                run_independent_review,
            )
            review = await run_independent_review(
                self.service,
                project_id=str(step.arguments.get("project_id", "")),
                title=str(step.arguments.get("title", "")),
                body=str(step.arguments.get("body", "")),
            )
            if not isinstance(review, ReviewOutcome):
                raise TypeError("review result is missing snapshot coverage metadata")
            return review.to_payload()
        except Exception as review_exc:  # noqa: BLE001
            logger.warning("review_diff injection failed (%s)", type(review_exc).__name__)
            return {
                "review_status": "incomplete",
                "coverage_status": "partial",
                "snapshot_id": None,
                "covered_files": [],
                "omitted_files": [{
                    "path": "*", "reason": "review_step_failed",
                }],
                "findings": [{
                    "severity": "info",
                    "file": "",
                    "line": 0,
                    "description": "review 步骤失败，请人工复核 diff。",
                    "action": "ask-user",
                    "source": "agent",
                }],
                "blocking": False,
                "auto_approvable": False,
            }

    async def _execute_tool(self, index: int, tool: AgentTool, step: AgentStep) -> None:
        """Persist the tool intent (R10), then run the tool and record its result."""
        if self.intent_recorder is not None:
            await self.intent_recorder(index, tool.name, step.arguments)
        try:
            if self.tool_executor is not None:
                observation = await self.tool_executor(index, tool, step.arguments)
            else:
                observation = await call_tool(tool, self.service, step.arguments)
            step.observation = observation
        except Exception as exc:  # noqa: BLE001
            from app.execution.jobs import JobLeaseError
            from app.execution.checkpoints import CheckpointError
            if isinstance(exc, (JobLeaseError, CheckpointError)):
                raise
            from app.execution.redaction import redact_execution_text
            step.error = redact_execution_text(str(exc))
            logger.warning("agent tool %s failed (%s)", step.tool, type(exc).__name__)

    async def run_events(
        self,
        goal: str,
        *,
        context: str | None = None,
        on_step: Callable[..., Any] | None = None,
        resume_steps: Sequence[AgentStep] = (),
    ) -> AsyncIterator[AgentEvent]:
        """Async generator yielding per-step events (ADR-0001, Branch B).

        Event types:
        - ``{"type": "step", "step": AgentStep, "final"?: bool, "error"?: str}``
        - ``{"type": "approval_required", "step": AgentStep, "tool": str, "arguments": dict}``
        - ``{"type": "step_budget_exhausted"}``

        Raises :class:`ApprovalRequired` after yielding the approval event so
        the caller (service layer) can create the ApprovalRequest and pause.
        """
        messages: list[dict[str, str]] = self._seed_messages(goal, context)
        steps: list[AgentStep] = list(resume_steps)
        start_index = self._resume_transcript(messages, resume_steps)

        for index in range(start_index, self.max_steps):
            raw = await self.provider.chat_completion(
                messages, temperature=0.2, max_tokens=1024
            )
            parsed = self._parse_action(raw)

            step = self._step_from_parsed(parsed, index)

            # Final answer?
            if parsed.get("final"):
                step.observation = parsed.get("answer", "")
                await self._record_step(steps, on_step, step)
                yield {"type": "step", "step": step, "final": True}
                return

            # No tool chosen but not final -> nudge the model to conclude.
            if not step.tool:
                messages.extend(self._no_action_hint(raw))
                await self._record_step(steps, on_step, step)
                yield {"type": "step", "step": step}
                continue

            tool = get_tool(step.tool)
            if tool is None:
                step.error = f"未知工具: {step.tool}"
                await self._record_step(steps, on_step, step)
                yield {"type": "step", "step": step, "error": step.error}
                messages.extend(self._unknown_tool_hint(raw, step.tool))
                continue

            # Human-in-the-loop gate for mutating/approval tools.
            if tool.requires_approval:
                extra_payload = await self._review_payload_for(tool, step)
                step.error = "awaiting_approval"
                await self._record_step(steps, on_step, step)
                yield {
                    "type": "approval_required",
                    "step": step,
                    "tool": tool.name,
                    "arguments": step.arguments,
                    "findings": extra_payload.get("findings", []),
                }
                raise ApprovalRequired(
                    tool, step.arguments, step, extra_payload=extra_payload,
                )

            # Execute tool. Persist the normalized intent first (R10) so a
            # crash is resumable and never mistaken for an executed step.
            await self._execute_tool(index, tool, step)

            await self._record_step(steps, on_step, step)
            yield {"type": "step", "step": step}

            # Feed the observation back into the transcript.
            messages.extend(self._tool_feedback_messages(raw, step))

        # Exhausted step budget.
        yield {"type": "step_budget_exhausted"}

    @staticmethod
    def _step_from_parsed(parsed: dict[str, Any], index: int) -> AgentStep:
        action = parsed.get("action") or {}
        return AgentStep(
            index=index,
            thought=parsed.get("thought", ""),
            tool=action.get("tool"),
            arguments=action.get("arguments") or {},
        )

    @staticmethod
    def _observation_text(step: AgentStep) -> str:
        return step.observation or step.error or ""

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _seed_messages(
        self, goal: str, context: str | None
    ) -> list[dict[str, str]]:
        tool_docs = "\n".join(
            f"- {t.name}: {t.description} | 参数schema: {json.dumps(t.parameters, ensure_ascii=False)}"
            for t in AGENT_TOOLS
        )
        system = (
            f"{self.SYSTEM_PROMPT}\n\n可用工具列表：\n{tool_docs}\n\n额外约束："
        ).strip()
        user = f"目标：{goal}"
        if context:
            user += f"\n\n背景上下文：\n{context}"
        return [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def _parse_action(raw: str) -> dict[str, Any]:
        """Robustly extract the JSON action object from the model output."""
        if not raw:
            return {}
        # Strip markdown fences if present.
        cleaned = raw.strip()
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass
        # Fall back: grab the first {...} block.
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError:
                logger.debug("could not parse agent action")
        return {}


@dataclass
class AgentRunResult:
    status: AgentRunStatus
    steps: list[AgentStep]
    answer: str = ""



async def _maybe_await(callback: Callable[..., Any], step: AgentStep) -> None:
    """Invoke a step callback that may be sync or async."""
    result = callback(step)
    if hasattr(result, "__await__"):
        await result  # type: ignore[func-returns-value]
