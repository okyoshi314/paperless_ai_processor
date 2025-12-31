from __future__ import annotations

import json
import logging
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urljoin
from urllib.request import urlopen

from .config import AppConfig
from .paperless import Document, PaperlessClient
from .providers import PROVIDERS, BaseProvider
from .providers.local_llama import ProviderUnavailableError
from .tagging import extract_directives


def _init_providers(config: AppConfig) -> dict[str, BaseProvider]:
    providers: dict[str, BaseProvider] = {}
    for name, cls in PROVIDERS.items():
        provider_config = config.providers.get(name, {})
        providers[name] = cls(provider_config)
    return providers


def _tag_maps(
    tags: list[dict[str, object]],
) -> tuple[dict[int, str], dict[str, str], dict[str, int], dict[str, int]]:
    # Build tag ID/name/slug/count maps from a single API response.
    tag_map: dict[int, str] = {}
    tag_slug_map: dict[str, str] = {}
    tag_id_map: dict[str, int] = {}
    tag_count_map: dict[str, int] = {}
    for tag in tags:
        tag_id = int(tag["id"])
        name = str(tag["name"])
        slug = str(tag["slug"])
        tag_map[tag_id] = name
        tag_slug_map[name] = slug
        tag_id_map[name] = tag_id
        tag_count_map[name] = int(tag.get("document_count", 0) or 0)
    return tag_map, tag_slug_map, tag_id_map, tag_count_map


def _template_from_document(
    document: Document,
    field_map: dict[int, str],
    model_field: str,
    mapping_field: str,
    options_fields: list[str],
) -> TemplateSpec | None:
    model = _custom_field_value(document, model_field, field_map)
    prompt = document.content or ""
    mapping = _custom_field_value(document, mapping_field, field_map)
    options: dict[str, object] = {}
    for options_field in options_fields:
        if not options_field:
            continue
        options_raw = _custom_field_value(document, options_field, field_map)
        if not options_raw:
            continue
        try:
            parsed = json.loads(options_raw)
        except json.JSONDecodeError:
            print(
                f"Template {document.id} has invalid JSON in '{options_field}'."
            )
            continue
        if isinstance(parsed, dict):
            options.update(parsed)

    if not prompt:
        print(f"Template {document.id} has empty content for prompt.")
        return None

    return TemplateSpec(
        model=model,
        prompt=prompt,
        mapping=mapping,
        options=options,
        template_document_id=document.id,
    )


def _custom_field_map(client: PaperlessClient) -> dict[int, str]:
    # Resolve custom field IDs to their names.
    return {field["id"]: field["name"] for field in client.list_custom_fields()}


def _document_type_map(client: PaperlessClient) -> dict[int, str]:
    return {
        doc_type["id"]: doc_type["name"]
        for doc_type in client.list_document_types()
    }

def _template_document_type_id(
    document_type_map: dict[int, str], template_name: str, logger: logging.Logger
) -> int | None:
    for doc_type_id, name in document_type_map.items():
        if name == template_name:
            return doc_type_id
    logger.warning(
        "Document type '%s' not found or not visible to this user.", template_name
    )
    return None


def _doc_tags(document: Document, tag_map: dict[int, str]) -> list[str]:
    # Convert tag IDs on a document into human-readable tag names.
    tags: list[str] = []
    for tag_id in document.tag_ids:
        name = tag_map.get(tag_id)
        if name:
            tags.append(name)
    return tags


def _custom_field_value(
    document: Document, field_name: str, field_map: dict[int, str]
) -> str:
    # Pull a single custom field value by name from a document.
    for entry in document.custom_fields:
        field_id = entry.get("field")
        if field_map.get(field_id) == field_name:
            value = entry.get("value")
            if value is None:
                return ""
            if isinstance(value, str):
                return value
            return str(value)
    return ""


def _custom_field_value_by_id(document: Document, field_id: int) -> str:
    for entry in document.custom_fields:
        if entry.get("field") == field_id:
            value = entry.get("value")
            if value is None:
                return ""
            if isinstance(value, str):
                return value
            return str(value)
    return ""


@dataclass(frozen=True)
class TemplateSpec:
    model: str
    prompt: str
    mapping: str
    options: dict[str, object]
    template_document_id: int


@dataclass(frozen=True)
class LocalLifecycleConfig:
    compose_file: str
    service: str
    idle_shutdown_minutes: int
    state_file: str
    startup_wait_seconds: int
    health_path: str


class LocalLifecycleManager:
    def __init__(
        self, config: LocalLifecycleConfig, endpoint: str, logger: logging.Logger
    ) -> None:
        self.config = config
        self.endpoint = endpoint.rstrip("/")
        self.logger = logger

    def _compose_cmd(self, *args: str) -> list[str]:
        return ["docker", "compose", "-f", self.config.compose_file, *args]

    def _service_running(self) -> bool:
        result = subprocess.run(
            self._compose_cmd("ps", "--status", "running", "--quiet", self.config.service),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self.logger.warning(
                "Failed to check llama.cpp service status: %s",
                result.stderr.strip() or "unknown error",
            )
            return False
        return bool(result.stdout.strip())

    def _wait_for_health(self) -> bool:
        if not self.endpoint:
            return True
        health_path = self.config.health_path
        url = (
            health_path
            if health_path.startswith("http")
            else urljoin(self.endpoint + "/", health_path.lstrip("/"))
        )
        deadline = time.time() + max(self.config.startup_wait_seconds, 1)
        while time.time() < deadline:
            try:
                with urlopen(url, timeout=5) as response:
                    if response.status == 200:
                        return True
            except OSError:
                time.sleep(2)
        self.logger.warning("llama.cpp did not become healthy in time.")
        return False

    def ensure_running(self) -> bool:
        if self._service_running():
            return True
        self.logger.info("Starting llama.cpp service for local provider.")
        result = subprocess.run(
            self._compose_cmd("up", "-d", self.config.service),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self.logger.error(
                "Failed to start llama.cpp service: %s",
                result.stderr.strip() or "unknown error",
            )
            return False
        return self._wait_for_health()

    def _stop_service(self) -> None:
        result = subprocess.run(
            self._compose_cmd("stop", self.config.service),
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            self.logger.warning(
                "Failed to stop llama.cpp service: %s",
                result.stderr.strip() or "unknown error",
            )

    def _state_path(self) -> Path:
        return Path(self.config.state_file)

    def mark_activity(self) -> None:
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"last_active_epoch": int(time.time())}
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _last_activity_epoch(self) -> int | None:
        path = self._state_path()
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return None
        value = data.get("last_active_epoch")
        if isinstance(value, int):
            return value
        return None

    def maybe_stop_if_idle(self) -> None:
        if self.config.idle_shutdown_minutes <= 0:
            return
        last_active = self._last_activity_epoch()
        if last_active is None:
            return
        idle_seconds = time.time() - last_active
        if idle_seconds < self.config.idle_shutdown_minutes * 60:
            return
        if not self._service_running():
            return
        self.logger.info(
            "No local AI activity for %s minutes; stopping llama.cpp.",
            self.config.idle_shutdown_minutes,
        )
        self._stop_service()


def _init_local_lifecycle(
    config: AppConfig, logger: logging.Logger
) -> LocalLifecycleManager | None:
    local_config = config.providers.get("local", {})
    compose_file = str(local_config.get("docker_compose_file", "")).strip()
    service = str(local_config.get("docker_service", "")).strip()
    idle_minutes = int(local_config.get("idle_shutdown_minutes", 0) or 0)
    if not compose_file or not service or idle_minutes <= 0:
        return None
    state_file = str(local_config.get("lifecycle_state_file", "logs/llama-idle.json"))
    startup_wait = int(local_config.get("startup_wait_seconds", 60) or 60)
    health_path = str(local_config.get("health_path", "/health"))
    return LocalLifecycleManager(
        LocalLifecycleConfig(
            compose_file=compose_file,
            service=service,
            idle_shutdown_minutes=idle_minutes,
            state_file=state_file,
            startup_wait_seconds=startup_wait,
            health_path=health_path,
        ),
        endpoint=str(local_config.get("endpoint", "")),
        logger=logger,
    )


def _load_templates(
    client: PaperlessClient,
    tag_map: dict[int, str],
    field_map: dict[int, str],
    namespace: str,
    template_document_type_id: int,
    desired_tags: set[str],
    tag_slug_map: dict[str, str],
    tag_id_map: dict[str, int],
    model_field: str,
    mapping_field: str,
    options_field: str,
) -> dict[str, TemplateSpec]:
    # Template documents define prompts/models for each ai-task tag.
    templates: dict[str, TemplateSpec] = {}
    for tag_name in sorted(desired_tags):
        template_docs = client.list_documents_for_tag(
            tag_name,
            tag_slug=tag_slug_map.get(tag_name, ""),
            tag_id=tag_id_map.get(tag_name),
        )
        logger = logging.getLogger("paperless_ai_processor")
        logger.debug(
            "Template candidates for %s: %s",
            tag_name,
            [(doc.id, doc.document_type_id) for doc in template_docs],
        )
        for document in template_docs:
            if document.document_type_id != template_document_type_id:
                continue
            doc_tags = _doc_tags(document, tag_map)
            directives = extract_directives(doc_tags, namespace)
            if not directives:
                continue

            template = _template_from_document(
                document,
                field_map,
                model_field,
                mapping_field,
                options_field,
            )
            if not template:
                continue

            for directive in directives:
                templates[directive.raw] = template
    return templates


def _apply_clip(text: str, options: dict[str, object]) -> str:
    clip = options.get("clip")
    if not isinstance(clip, dict):
        return text
    head = int(clip.get("head", 0) or 0)
    tail = int(clip.get("tail", 0) or 0)
    if head <= 0 and tail <= 0:
        return text
    if head > 0 and tail > 0:
        return text[:head] + "\n...\n" + text[-tail:]
    if head > 0:
        return text[:head]
    return text[-tail:]


def _option_int(options: dict[str, object], key: str, default: int) -> int:
    value = options.get(key, default)
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _parse_json_output(output: str) -> dict[str, object] | None:
    try:
        data = json.loads(output)
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        pass

    start = output.find("{")
    end = output.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        data = json.loads(output[start : end + 1])
        if isinstance(data, dict):
            return data
    except json.JSONDecodeError:
        return None
    return None


def _parse_mapping(mapping: str) -> dict[str, str]:
    if not mapping:
        return {}
    try:
        data = json.loads(mapping)
    except json.JSONDecodeError:
        return {}
    fields = data.get("fields")
    if isinstance(fields, dict):
        return {str(k): str(v) for k, v in fields.items()}
    return {}


def _should_overwrite(options: dict[str, object], target_field: str) -> bool:
    overwrite = options.get("overwrite")
    if isinstance(overwrite, bool):
        return overwrite
    fields = options.get("overwrite_fields")
    if isinstance(fields, dict):
        value = fields.get(target_field)
        if isinstance(value, bool):
            return value
    return False


def _remove_tag_from_document(
    client: PaperlessClient,
    logger: logging.Logger,
    tag_id_map: dict[str, int],
    tag_name: str,
    document: Document,
) -> None:
    tag_id = tag_id_map.get(tag_name)
    if tag_id is None:
        logger.warning(
            "Tag id not found for %s; cannot remove tag from %s (%s).",
            tag_name,
            document.id,
            document.title,
        )
        return

    new_tags = [tid for tid in document.tag_ids if tid != tag_id]
    if len(new_tags) == len(document.tag_ids):
        logger.info(
            "Tag %s not present on document %s (%s); nothing to remove.",
            tag_name,
            document.id,
            document.title,
        )
        return

    result_payload = client.update_document(document.id, {"tags": new_tags})
    if result_payload:
        logger.info(
            "Removed tag %s from document %s (%s).",
            tag_name,
            document.id,
            document.title,
        )
    else:
        logger.warning(
            "Failed to remove tag %s from document %s (%s).",
            tag_name,
            document.id,
            document.title,
        )


def run_processor(config: AppConfig, quiet_idle: bool = False) -> None:
    logger = logging.getLogger("paperless_ai_processor")
    local_lifecycle = _init_local_lifecycle(config, logger)
    client = PaperlessClient(
        base_url=config.paperless.base_url,
        api_token=config.paperless.api_token,
        page_size=config.paperless.page_size,
        ssl_verify=config.paperless.ssl_verify,
        ca_bundle=config.paperless.ca_bundle,
    )

    tags = client.list_tags()
    tag_map, tag_slug_map, tag_id_map, tag_count_map = _tag_maps(tags)
    logger.debug("All tags from Paperless: %s", sorted(tag_map.values()))
    logger.debug("Tag slug map: %s", tag_slug_map)
    logger.debug("Tag id map: %s", tag_id_map)
    logger.debug("Tag document counts: %s", tag_count_map)
    field_map = _custom_field_map(client)
    field_name_to_id = {name: field_id for field_id, name in field_map.items()}
    document_type_map = _document_type_map(client)
    logger.debug("Document types from Paperless: %s", document_type_map)
    namespace = config.tagging.namespace
    template_document_type = config.templates.template_document_type
    if not quiet_idle:
        logger.info("Looking for tags with namespace prefix: '%s/'", namespace)
    # Find all ai-task tags in Paperless, then map them to templates.
    ai_tag_names = [
        name
        for name in tag_map.values()
        if name.startswith(f"{namespace}/") and tag_count_map.get(name, 0) > 1
    ]
    if not quiet_idle:
        logger.info("Tags found with namespace '%s': %s", namespace, ai_tag_names)
    if not ai_tag_names:
        if quiet_idle:
            logger.debug("No tags found with namespace '%s'.", namespace)
        else:
            logger.warning("No tags found with namespace '%s'.", namespace)
        if local_lifecycle:
            local_lifecycle.maybe_stop_if_idle()
        return

    template_document_type_id = _template_document_type_id(
        document_type_map, template_document_type, logger
    )
    if template_document_type_id is None:
        return
    logger.info(
        "Template document type '%s' resolved to id %s",
        template_document_type,
        template_document_type_id,
    )

    providers = _init_providers(config)
    processed: set[tuple[int, str]] = set()
    remaining = config.runtime.max_documents

    logger.info("Starting processing run")
    processed_any = False
    for tag_name in ai_tag_names:
        max_count = remaining if remaining > 0 else 0
        # Fetch documents that carry the current ai-task tag.
        documents = client.list_documents_for_tag(
            tag_name,
            tag_slug=tag_slug_map.get(tag_name, ""),
            tag_id=tag_id_map.get(tag_name),
            max_count=max_count,
        )
        template_doc = next(
            (
                doc
                for doc in documents
                if doc.document_type_id == template_document_type_id
            ),
            None,
        )
        if not template_doc:
            if not quiet_idle:
                logger.warning(
                    "No template document found for tag '%s' with type '%s'.",
                    tag_name,
                    template_document_type,
                )
            continue

        template = _template_from_document(
            template_doc,
            field_map,
            config.templates.model_field,
            config.templates.mapping_field,
            [config.templates.options_field, config.templates.options_field_2],
        )
        if not template:
            continue

        for document in documents:
            if document.id == template.template_document_id:
                continue
            doc_tags = _doc_tags(document, tag_map)
            directives = [
                directive
                for directive in extract_directives(doc_tags, namespace)
                if directive.raw == tag_name
            ]
            if not directives and quiet_idle:
                continue
            for directive in directives:
                key = (document.id, directive.raw)
                if key in processed:
                    continue
                processed.add(key)

                provider = providers.get(directive.provider)
                if not provider:
                    logger.warning(
                        "No provider configured for '%s' on tag '%s'.",
                        directive.provider,
                        directive.raw,
                    )
                    continue

                if directive.provider == "local" and local_lifecycle:
                    if not local_lifecycle.ensure_running():
                        logger.error(
                            "Failed to start llama.cpp service; skipping remaining documents."
                        )
                        return

                mapping = _parse_mapping(template.mapping)
                if mapping:
                    all_targets_set = True
                    for _, target_field in mapping.items():
                        if _should_overwrite(template.options, target_field):
                            all_targets_set = False
                            break
                        if target_field == "created_date":
                            current_date = document.created_date
                            if not current_date:
                                all_targets_set = False
                                break
                            continue
                        field_id = field_name_to_id.get(target_field)
                        if not field_id:
                            logger.warning(
                                "Mapping target field '%s' not found; cannot precheck.",
                                target_field,
                            )
                            all_targets_set = False
                            break
                        if not _custom_field_value_by_id(document, field_id):
                            all_targets_set = False
                            break
                    if all_targets_set:
                        logger.info(
                            "Skipping AI for %s (%s); all target fields already set.",
                            document.id,
                            document.title,
                        )
                        _remove_tag_from_document(
                            client, logger, tag_id_map, tag_name, document
                        )
                        processed_any = True
                        continue

                if not document.content:
                    logger.info(
                        "Document %s has no content; skipping %s.",
                        document.id,
                        directive.raw,
                    )
                    continue

                # Build the final prompt from the template plus (optionally clipped) content.
                clipped = _apply_clip(document.content, template.options)
                prompt = f"{template.prompt}\n\n{clipped}"
                logger.info(
                    "Processing document %s (%s) with tag %s via %s",
                    document.id,
                    document.title,
                    directive.raw,
                    directive.provider,
                )
                try:
                    result = provider.process(
                        directive.task,
                        prompt,
                        metadata={
                            "document_id": document.id,
                            "title": document.title,
                            "tag": directive.raw,
                            "template_document_id": template.template_document_id,
                            "model": template.model,
                            "mapping": template.mapping,
                            "n_predict": _option_int(template.options, "n_predict", 0)
                            or None,
                        },
                    )
                except ProviderUnavailableError:
                    logger.error(
                        "Provider '%s' unavailable; skipping remaining documents.",
                        directive.provider,
                    )
                    return
                except Exception:
                    logger.exception(
                        "AI processing failed for document %s (%s) tag %s.",
                        document.id,
                        document.title,
                        directive.raw,
                    )
                    continue
                logger.info(
                    "Processed %s",
                    {
                        "document_id": document.id,
                        "title": document.title,
                        "tag": directive.raw,
                        "result": asdict(result),
                    },
                )
                processed_any = True
                if directive.provider == "local" and local_lifecycle:
                    local_lifecycle.mark_activity()

                remove_tag = True
                if not mapping:
                    logger.debug("No mapping defined for tag %s.", directive.raw)
                else:
                    output_data = _parse_json_output(result.output)
                    if output_data is None:
                        logger.warning(
                            "Failed to parse JSON output for document %s (%s).",
                            document.id,
                            document.title,
                        )
                        remove_tag = False
                    else:
                        update_payload: dict[str, object] = {}
                        custom_fields_update: list[dict[str, object]] = []

                        for output_key, target_field in mapping.items():
                            value = output_data.get(output_key)
                            if value in (None, ""):
                                continue

                            if target_field == "created_date":
                                current_date = document.created_date
                                if current_date and not _should_overwrite(
                                    template.options, target_field
                                ):
                                    logger.info(
                                        "Skipping %s update for %s (%s); already set.",
                                        target_field,
                                        document.id,
                                        document.title,
                                    )
                                    continue
                                update_payload[target_field] = value
                                continue

                            field_id = field_name_to_id.get(target_field)
                            if not field_id:
                                logger.warning(
                                    "Mapping target field '%s' not found; skipping.",
                                    target_field,
                                )
                                continue
                            if _custom_field_value_by_id(
                                document, field_id
                            ) and not _should_overwrite(template.options, target_field):
                                logger.info(
                                    "Skipping custom field '%s' for %s (%s); already set.",
                                    target_field,
                                    document.id,
                                    document.title,
                                )
                                continue
                            custom_fields_update.append(
                                {"field": field_id, "value": value}
                            )

                        if custom_fields_update:
                            update_payload["custom_fields"] = custom_fields_update

                        if update_payload:
                            result_payload = client.update_document(
                                document.id, update_payload
                            )
                            if result_payload:
                                logger.info(
                                    "Updated document %s (%s) with %s",
                                    document.id,
                                    document.title,
                                    update_payload,
                                )
                                for field_name, expected_value in update_payload.items():
                                    if field_name == "custom_fields":
                                        continue
                                    returned_value = result_payload.get(field_name)
                                    if returned_value != expected_value:
                                        logger.warning(
                                            "Document %s (%s) %s update did not persist (expected %s, got %s).",
                                            document.id,
                                            document.title,
                                            field_name,
                                            expected_value,
                                            returned_value,
                                        )
                            else:
                                logger.warning(
                                    "Update failed for document %s (%s).",
                                    document.id,
                                    document.title,
                                )
                                remove_tag = False
                        else:
                            logger.info(
                                "No updates needed for document %s (%s).",
                                document.id,
                                document.title,
                            )

                if not remove_tag:
                    continue

                _remove_tag_from_document(
                    client, logger, tag_id_map, tag_name, document
                )
                processed_any = True

            if remaining > 0:
                remaining -= 1
                if remaining <= 0:
                    logger.info("Reached max_documents limit")
                    return

    if quiet_idle and not processed_any:
        logger.debug("No matching documents to process.")

    if local_lifecycle:
        local_lifecycle.maybe_stop_if_idle()
