from __future__ import annotations

import json
import socket
from urllib.parse import urljoin
from urllib.request import Request, urlopen

from .base import BaseProvider, ProviderResult


class ProviderUnavailableError(RuntimeError):
    pass


class LocalLlamaProvider(BaseProvider):
    name = "local"

    def process(self, task: str, text: str, metadata: dict[str, object]) -> ProviderResult:
        endpoint = str(self.config.get("endpoint", "")).rstrip("/")
        if not endpoint:
            raise ValueError("providers.local.endpoint is required")

        model = metadata.get("model") or self.config.get("model", "")
        n_predict = metadata.get("n_predict")
        if n_predict is None:
            n_predict = self.config.get("n_predict", 256)
        mode = str(self.config.get("mode", "chat")).lower()
        if mode == "chat":
            api_path = str(self.config.get("api_path", "/v1/chat/completions"))
            url = (
                api_path
                if api_path.startswith("http")
                else urljoin(endpoint + "/", api_path.lstrip("/"))
            )
            payload = {
                "messages": [{"role": "user", "content": text}],
                "max_tokens": int(n_predict),
                "temperature": float(self.config.get("temperature", 0.2)),
                "top_p": float(self.config.get("top_p", 0.9)),
                "stream": False,
            }
        else:
            api_path = str(self.config.get("api_path", "/completion"))
            url = (
                api_path
                if api_path.startswith("http")
                else urljoin(endpoint + "/", api_path.lstrip("/"))
            )
            payload = {
                "prompt": text,
                "n_predict": int(n_predict),
                "temperature": float(self.config.get("temperature", 0.2)),
                "top_p": float(self.config.get("top_p", 0.9)),
                "stream": False,
            }
        stop = self.config.get("stop")
        if stop:
            payload["stop"] = stop
        if model:
            payload["model"] = model
        if self.config.get("response_format_json"):
            payload["response_format"] = {"type": "json_object"}

        request = Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        timeout = int(self.config.get("timeout", 60))
        try:
            with urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except OSError as exc:
            if isinstance(exc, socket.error) or "Connection refused" in str(exc):
                raise ProviderUnavailableError(str(exc)) from exc
            raise

        output = ""
        if isinstance(data, dict):
            if "content" in data:
                output = str(data["content"])
            elif "choices" in data and data["choices"]:
                choice = data["choices"][0]
                if "message" in choice and "content" in choice["message"]:
                    output = str(choice["message"]["content"])
                elif "text" in choice:
                    output = str(choice["text"])

        if not output:
            raise RuntimeError(f"Unexpected llama.cpp response: {data}")

        return ProviderResult(provider=self.name, task=task, output=output)
