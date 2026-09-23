"""Base executor interface for coding attempts (R22).

Separates the process management of coding agent attempts into interchangeable adapters:
- LocalProcessExecutor (for explicit trusted local mode)
- ContainerExecutor (for containerized, sandboxed execution)
"""

from __future__ import annotations

import abc
import uuid


class BaseExecutor(abc.ABC):
    """Abstract interface managing the lifecycle of an isolated coding attempt."""

    @abc.abstractmethod
    async def start(
        self,
        *,
        run_id: uuid.UUID,
        attempt: int,
        workspace_path: str,
        command: str,
        args: list[str],
        env: dict[str, str],
    ) -> None:
        """Initialize and start the execution attempt environment."""
        raise NotImplementedError

    @abc.abstractmethod
    async def wait(self) -> int:
        """Wait for the attempt to finish and return exit code."""
        raise NotImplementedError

    @abc.abstractmethod
    async def stop(self) -> None:
        """Signal the attempt to terminate cleanly (SIGTERM)."""
        raise NotImplementedError

    @abc.abstractmethod
    async def kill(self) -> None:
        """Forcefully kill the execution attempt (SIGKILL)."""
        raise NotImplementedError

    @abc.abstractmethod
    async def cleanup(self) -> None:
        """Release temporary mounts, containers, and resources."""
        raise NotImplementedError
