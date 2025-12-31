from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ProviderResult:
    provider: str
    task: str
    output: str


class ProviderError(RuntimeError):
    pass


class BaseProvider:
    name = "base"

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config

    def process(self, task: str, text: str, metadata: dict[str, Any]) -> ProviderResult:
        raise NotImplementedError
