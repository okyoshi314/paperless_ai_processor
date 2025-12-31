from __future__ import annotations

from .base import BaseProvider, ProviderResult


class InfomaniakProvider(BaseProvider):
    name = "infomaniak"

    def process(self, task: str, text: str, metadata: dict[str, object]) -> ProviderResult:
        endpoint = self.config.get("endpoint", "")
        model = metadata.get("model") or self.config.get("model", "")
        output = (
            "[infomaniak stub] task={task} model={model} endpoint={endpoint} input_chars={chars}"
        ).format(task=task, model=model, endpoint=endpoint, chars=len(text))
        return ProviderResult(provider=self.name, task=task, output=output)
