"""AI Agent subsystem: autonomous multi-step task execution.

Bridges RDTools from "single-shot AI assistant" to "Agentic workflow" by
implementing a ReAct-style loop that can call the existing AI service
capabilities (requirement clarify/split, test generation, etc.) as tools,
persist every run, and emit audit-log entries for transparency.
"""

from app.ai.agents.runtime import AgentRuntime, AgentStep, ApprovalRequired
from app.ai.agents.service import AgentService
from app.ai.agents.tools import AGENT_TOOLS, get_tool

__all__ = [
    "AgentRuntime",
    "AgentService",
    "AgentStep",
    "ApprovalRequired",
    "AGENT_TOOLS",
    "get_tool",
]
