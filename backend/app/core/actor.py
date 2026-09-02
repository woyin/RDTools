"""Actor typing shared by governance events (card moves, audit, decisions)."""
import enum


class ActorType(str, enum.Enum):
    """Who executed a governance-relevant action."""

    human = "human"
    agent = "agent"
    system = "system"
