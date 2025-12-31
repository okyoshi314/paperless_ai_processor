from __future__ import annotations

import json
import logging
import ssl
from urllib.error import HTTPError
from urllib.parse import urlparse
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    content: str
    tag_ids: list[int]
    custom_fields: list[dict[str, Any]]
    document_type_id: int | None
    created_date: str | None


class PaperlessClient:
    def __init__(
        self,
        base_url: str,
        api_token: str,
        page_size: int = 100,
        ssl_verify: bool = True,
        ca_bundle: str = "",
    ) -> None:
        self.base_url = base_url.rstrip("/") + "/"
        self.api_token = api_token
        self.page_size = page_size
        self._logger = logging.getLogger(self.__class__.__name__)
        self._ssl_context = self._build_ssl_context(ssl_verify, ca_bundle)

    def _build_ssl_context(self, ssl_verify: bool, ca_bundle: str) -> ssl.SSLContext | None:
        if not ssl_verify:
            self._logger.warning("SSL verification disabled for Paperless client")
            return ssl._create_unverified_context()
        if ca_bundle:
            return ssl.create_default_context(cafile=ca_bundle)
        try:
            import certifi

            return ssl.create_default_context(cafile=certifi.where())
        except ModuleNotFoundError:
            return ssl.create_default_context()

    def _normalize_url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            base = urlparse(self.base_url)
            target = urlparse(path)
            if (target.scheme, target.netloc) != (base.scheme, base.netloc):
                return target._replace(scheme=base.scheme, netloc=base.netloc).geturl()
            return path
        return urljoin(self.base_url, path)

    def _request_json(
        self,
        path: str,
        query: dict[str, Any] | None = None,
        method: str = "GET",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if query:
            path = f"{path}?{urlencode(query)}"
        url = self._normalize_url(path)
        self._logger.debug("%s %s", method, url)
        data = None
        headers = {"Authorization": f"Token {self.api_token}"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = Request(url, headers=headers, method=method, data=data)
        with urlopen(request, timeout=30, context=self._ssl_context) as response:
            return json.loads(response.read().decode("utf-8"))

    def list_tags(self) -> list[dict[str, Any]]:
        self._logger.info("Fetching tags")
        tags: list[dict[str, Any]] = []
        path = "api/tags/"
        query = {"page_size": self.page_size}
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Tags payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            tags.extend(payload.get("results", []))
            path = payload.get("next")
            query = None
        return tags

    def list_custom_fields(self) -> list[dict[str, Any]]:
        self._logger.info("Fetching custom fields")
        fields: list[dict[str, Any]] = []
        path = "api/custom_fields/"
        query = {"page_size": self.page_size}
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Custom fields payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            fields.extend(payload.get("results", []))
            path = payload.get("next")
            query = None
        return fields

    def list_document_types(self) -> list[dict[str, Any]]:
        self._logger.info("Fetching document types")
        types: list[dict[str, Any]] = []
        path = "api/document_types/"
        query = {"page_size": self.page_size}
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Document types payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            types.extend(payload.get("results", []))
            path = payload.get("next")
            query = None
        return types

    def list_documents_for_tag(
        self,
        tag_name: str,
        tag_slug: str = "",
        tag_id: int | None = None,
        max_count: int = 0,
    ) -> list[Document]:
        self._logger.info("Fetching documents for tag '%s'", tag_name)
        documents: list[Document] = []
        path = "api/documents/"
        query: dict[str, Any] | None = {
            "page_size": self.page_size,
            "tags__id": tag_id,
            "tags__slug": tag_slug or None,
            "tags__name": None if (tag_slug or tag_id is not None) else tag_name,
        }
        query = {key: value for key, value in query.items() if value is not None}
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Documents-by-tag payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            for item in payload.get("results", []):
                documents.append(
                    Document(
                        id=item["id"],
                        title=item.get("title", ""),
                        content=item.get("content", ""),
                        tag_ids=item.get("tags", []),
                        custom_fields=item.get("custom_fields", []),
                        document_type_id=item.get("document_type"),
                        created_date=item.get("created_date"),
                    )
                )
                if max_count and len(documents) >= max_count:
                    return documents
            path = payload.get("next")
            query = None
        return documents

    def list_documents_for_document_type(
        self, document_type: str, max_count: int = 0
    ) -> list[Document]:
        self._logger.info("Fetching documents for document type '%s'", document_type)
        documents: list[Document] = []
        path = "api/documents/"
        query: dict[str, Any] | None = {
            "page_size": self.page_size,
            "document_type__name": document_type,
        }
        while path:
            payload = self._request_json(path, query=query)
            for item in payload.get("results", []):
                documents.append(
                    Document(
                        id=item["id"],
                        title=item.get("title", ""),
                        content=item.get("content", ""),
                        tag_ids=item.get("tags", []),
                        custom_fields=item.get("custom_fields", []),
                        document_type_id=item.get("document_type"),
                        created_date=item.get("created_date"),
                    )
                )
                if max_count and len(documents) >= max_count:
                    return documents
            path = payload.get("next")
            query = None
        return documents

    def list_documents_for_document_type_id(
        self, document_type_id: int, max_count: int = 0
    ) -> list[Document]:
        self._logger.info(
            "Fetching documents for document type id '%s'", document_type_id
        )
        documents: list[Document] = []
        path = "api/documents/"
        query: dict[str, Any] | None = {
            "page_size": self.page_size,
            "document_type": document_type_id,
        }
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Documents-by-type payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            for item in payload.get("results", []):
                documents.append(
                    Document(
                        id=item["id"],
                        title=item.get("title", ""),
                        content=item.get("content", ""),
                        tag_ids=item.get("tags", []),
                        custom_fields=item.get("custom_fields", []),
                        document_type_id=item.get("document_type"),
                        created_date=item.get("created_date"),
                    )
                )
                if max_count and len(documents) >= max_count:
                    return documents
            path = payload.get("next")
            query = None
        return documents

    def list_documents_for_tag_and_document_type_id(
        self,
        tag_name: str,
        document_type_id: int,
        tag_slug: str = "",
        tag_id: int | None = None,
        max_count: int = 0,
    ) -> list[Document]:
        self._logger.info(
            "Fetching documents for tag '%s' and document type id '%s'",
            tag_name,
            document_type_id,
        )
        documents: list[Document] = []
        path = "api/documents/"
        query: dict[str, Any] | None = {
            "page_size": self.page_size,
            "tags__id": tag_id,
            "tags__slug": tag_slug or None,
            "tags__name": None if (tag_slug or tag_id is not None) else tag_name,
            "document_type__id": document_type_id,
        }
        query = {key: value for key, value in query.items() if value is not None}
        while path:
            payload = self._request_json(path, query=query)
            self._logger.debug(
                "Documents-by-tag-type payload: count=%s results=%s",
                payload.get("count"),
                len(payload.get("results", [])),
            )
            for item in payload.get("results", []):
                documents.append(
                    Document(
                        id=item["id"],
                        title=item.get("title", ""),
                        content=item.get("content", ""),
                        tag_ids=item.get("tags", []),
                        custom_fields=item.get("custom_fields", []),
                        document_type_id=item.get("document_type"),
                        created_date=item.get("created_date"),
                    )
                )
                if max_count and len(documents) >= max_count:
                    return documents
            path = payload.get("next")
            query = None
        return documents

    def update_document(self, document_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return self._request_json(
                f"api/documents/{document_id}/",
                method="PATCH",
                payload=payload,
            )
        except HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="ignore")
            self._logger.error(
                "Failed to update document %s: %s %s",
                document_id,
                exc.code,
                detail,
            )
            return {}
