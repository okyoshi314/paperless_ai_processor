from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TagDirective:
    namespace: str
    provider: str
    task: str
    raw: str


def parse_ai_tag(tag: str, namespace: str) -> TagDirective | None:
    if not tag.startswith(f"{namespace}/"):
        return None

    parts = tag.split("/")
    if len(parts) < 3:
        return None

    ns = parts[0]
    provider = parts[1]
    task = "/".join(parts[2:])
    if not provider or not task:
        return None

    return TagDirective(namespace=ns, provider=provider, task=task, raw=tag)


def extract_directives(tags: list[str], namespace: str) -> list[TagDirective]:
    directives: list[TagDirective] = []
    for tag in tags:
        directive = parse_ai_tag(tag, namespace)
        if directive:
            directives.append(directive)
    return directives
