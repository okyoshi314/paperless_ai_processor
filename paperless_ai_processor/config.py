from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - fallback for Python 3.10
    import tomli as tomllib


@dataclass(frozen=True)
class PaperlessConfig:
    base_url: str
    api_token: str
    page_size: int = 100
    ssl_verify: bool = True
    ca_bundle: str = ""


@dataclass(frozen=True)
class TaggingConfig:
    namespace: str = "ai-task"


@dataclass(frozen=True)
class RuntimeConfig:
    max_documents: int = 0


@dataclass(frozen=True)
class TemplateConfig:
    template_document_type: str = "ai-template"
    model_field: str = "ai_model"
    mapping_field: str = "ai_mapping"
    options_field: str = "ai_options_1"
    options_field_2: str = ""


@dataclass(frozen=True)
class AppConfig:
    paperless: PaperlessConfig
    tagging: TaggingConfig
    templates: TemplateConfig
    providers: dict[str, dict[str, Any]]
    runtime: RuntimeConfig


class ConfigError(RuntimeError):
    pass


def _require(value: Any, name: str) -> Any:
    if value in (None, ""):
        raise ConfigError(f"Missing required config value: {name}")
    return value


def load_config(path: str | Path) -> AppConfig:
    path = Path(path)
    data = tomllib.loads(path.read_text(encoding="utf-8"))

    paperless_section = data.get("paperless", {})
    paperless = PaperlessConfig(
        base_url=_require(paperless_section.get("base_url"), "paperless.base_url"),
        api_token=_require(paperless_section.get("api_token"), "paperless.api_token"),
        page_size=int(paperless_section.get("page_size", 100)),
        ssl_verify=bool(paperless_section.get("ssl_verify", True)),
        ca_bundle=str(paperless_section.get("ca_bundle", "")),
    )

    tagging_section = data.get("tagging", {})
    tagging = TaggingConfig(namespace=tagging_section.get("namespace", "ai-task"))

    template_section = data.get("templates", {})
    templates = TemplateConfig(
        template_document_type=template_section.get(
            "template_document_type", "ai-template"
        ),
        model_field=template_section.get("model_field", "ai_model"),
        mapping_field=template_section.get("mapping_field", "ai_mapping"),
        options_field=template_section.get("options_field", "ai_options_1"),
        options_field_2=template_section.get("options_field_2", ""),
    )

    runtime_section = data.get("runtime", {})
    runtime = RuntimeConfig(max_documents=int(runtime_section.get("max_documents", 0)))

    providers = data.get("providers", {})

    return AppConfig(
        paperless=paperless,
        tagging=tagging,
        templates=templates,
        providers=providers,
        runtime=runtime,
    )
