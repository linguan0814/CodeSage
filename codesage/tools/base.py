"""Base class for all tools."""

from abc import ABC, abstractmethod


class Tool(ABC):
    """Minimal tool interface. Subclass this to add new capabilities."""

    name: str
    description: str
    parameters: dict  # JSON Schema for the function args
    read_only: bool = False
    concurrency_safe: bool = False
    requires_permission: bool = False
    max_result_chars: int = 15_000

    @abstractmethod
    def execute(self, **kwargs) -> str:
        """Run the tool and return a text result."""
        ...

    def schema(self) -> dict:
        """OpenAI function-calling schema."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }

    def summary(self, input_args: dict, output: str) -> str:
        """Compact summary used by runtime tracing and context compression."""
        text = output.replace("\n", " ")
        if len(text) > 200:
            text = text[:197] + "..."
        return f"{self.name}({input_args}) -> {text}"
