"""Common base class for the 3 Baladiya-Trust agent skills.

Follows the professor's starter-template convention: every skill has a
`skill_name` and an `execute(...)` method that returns a plain dict
(JSON-serialisable, so LangGraph can checkpoint it in PostgreSQL).
"""
from abc import ABC, abstractmethod


class BaseAgentSkill(ABC):
    skill_name: str = "BaseAgentSkill"

    @abstractmethod
    def execute(self, **kwargs) -> dict:
        """Run the skill and return a JSON-serialisable dict."""
        raise NotImplementedError