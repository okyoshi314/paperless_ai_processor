from __future__ import annotations

from .base import BaseProvider, ProviderResult


class OpenAIProvider(BaseProvider):
    name = "openai"

    def process(self, task: str, text: str, metadata: dict[str, object]) -> ProviderResult:
        model = metadata.get("model") or self.config.get("model", "")
        output = (
            "[openai stub] task={task} model={model} input_chars={chars}"
        ).format(task=task, model=model, chars=len(text))
        return ProviderResult(provider=self.name, task=task, output=output)
