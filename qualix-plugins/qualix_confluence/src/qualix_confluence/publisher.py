"""Versioned, ownership-checked Confluence REST publishing."""

import base64
import hashlib
import json
import os
import re
import ssl
import time
import uuid
from html.entities import html5
from typing import Any, Dict
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from xml.etree import ElementTree

from .attachments import Attachment
from .config_models import ConfluencePublishConfig


def normalized_storage(body: str) -> tuple:
    def numeric_entity(match):
        name = match.group(1) + ";"
        if name not in html5:
            raise ValueError(f"Unknown entity in Confluence storage: {name}")
        return "".join(f"&#{ord(character)};" for character in html5[name])

    body = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;)([a-zA-Z][a-zA-Z0-9]+);", numeric_entity, body)
    root = ElementTree.fromstring('<root xmlns:ac="urn:ac" xmlns:ri="urn:ri">' + body + "</root>")

    def normalized(element):
        children = list(element)
        if element.tag == "{urn:ac}structured-macro":
            parameters = sorted(
                (child for child in children if child.tag == "{urn:ac}parameter"),
                key=lambda child: child.get("{urn:ac}name", ""),
            )
            others = [child for child in children if child.tag != "{urn:ac}parameter"]
            children = parameters + others
        attributes = tuple(
            sorted(
                (key, value)
                for key, value in element.attrib.items()
                if key not in ("{urn:ac}macro-id", "{urn:ri}version-at-save")
            )
        )
        return (
            element.tag,
            attributes,
            (element.text or "").strip(),
            (element.tail or "").strip(),
            tuple(normalized(child) for child in children),
        )

    return normalized(root)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Confluence redirected the request; check server_url")


class AttachmentRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Confluence attachment download redirected to an unsafe URL")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None:
            # Cloud downloads may redirect to signed media URLs, never forward credentials.
            redirected.remove_header("Authorization")
        return redirected


class ConfluenceClient:
    # Confluence did not process the request: any method may be repeated.
    TRANSIENT_HTTP = frozenset({429, 503})
    # A gateway failed, but the request may have been applied: only a GET may be repeated.
    TRANSIENT_GET_HTTP = frozenset({502, 504})
    MAX_BACKOFF = 60.0

    def __init__(self, config: ConfluencePublishConfig):
        self.config = config
        user = config.server_user or os.environ.get(config.user_env)
        token = (
            config.api_token.get_secret_value()
            if config.api_token is not None
            else os.environ.get(config.token_env)
        )
        if not user or not token:
            raise ValueError(f"Set {config.user_env} and {config.token_env} before publishing")
        self.authorization = "Basic " + base64.b64encode(f"{user}:{token}".encode()).decode()
        context = ssl.create_default_context(cafile=config.ca_bundle)
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=context))
        self.download_opener = build_opener(AttachmentRedirect(), HTTPSHandler(context=context))
        self.sleep = time.sleep

    def request(self, method: str, path: str, payload=None, *, headers=None, binary=False):
        if not path.startswith("/") or path.startswith("//") or urlsplit(path).netloc:
            raise ValueError("Confluence request path must be relative to server_url")
        request = Request(
            self.config.server_url + path,
            data=(
                payload
                if isinstance(payload, bytes)
                else json.dumps(payload).encode()
                if payload is not None
                else None
            ),
            headers={
                "Authorization": self.authorization,
                "Accept": "*/*" if binary else "application/json",
                "Content-Type": "application/json",
                **(headers or {}),
            },
            method=method,
        )
        opener = self.download_opener if binary else self.opener
        attempt = 0
        while True:
            attempt += 1
            try:
                with opener.open(request, timeout=self.config.timeout) as response:
                    return response.read() if binary else json.load(response)
            except HTTPError as error:
                retry_after = error.headers.get("Retry-After") if error.headers else None
                if error.code in self.TRANSIENT_HTTP or (
                    method == "GET" and error.code in self.TRANSIENT_GET_HTTP
                ):
                    if attempt <= self.config.retries:
                        self.backoff(attempt, retry_after)
                        continue
                raise RuntimeError(
                    f"Confluence {method} {path.split('?')[0]} returned HTTP {error.code}"
                    f"{self.attempts(attempt)}; check permissions, authentication and page version"
                ) from None
            except URLError as error:
                # Raised while connecting or sending: the request did not reach Confluence whole.
                if attempt <= self.config.retries:
                    self.backoff(attempt)
                    continue
                raise RuntimeError(
                    f"Cannot connect to Confluence ({method} {path.split('?')[0]}: "
                    f"{error.reason}){self.attempts(attempt)}; "
                    "check server_url, network and trusted CA bundle"
                ) from None
            except (TimeoutError, ConnectionError) as error:
                # Raised while awaiting the response: only a GET is known to be safe to repeat.
                if method == "GET" and attempt <= self.config.retries:
                    self.backoff(attempt)
                    continue
                raise RuntimeError(
                    f"Confluence {method} {path.split('?')[0]} failed awaiting the response "
                    f"({error or type(error).__name__}){self.attempts(attempt)}; "
                    "check network and timeout"
                ) from None

    @staticmethod
    def attempts(attempt: int) -> str:
        return f" after {attempt} attempts" if attempt > 1 else ""

    def backoff(self, attempt: int, retry_after=None) -> None:
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            delay = 2.0 ** (attempt - 1)
        self.sleep(min(max(delay, 0.0), self.MAX_BACKOFF))

    def attach(self, page_id: str, attachment: Attachment) -> dict:
        filename = attachment["filename"]
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+\.(xml|json|png)", filename):
            raise ValueError("Invalid attachment filename")
        digest = hashlib.sha256(attachment["content"]).hexdigest()
        if digest != attachment["sha256"]:
            raise ValueError(f"Raw report checksum mismatch: {filename}")
        endpoint = f"/rest/api/content/{page_id}/child/attachment"
        query = urlencode({"filename": filename, "expand": "extensions", "limit": 2})
        existing = self.request("GET", endpoint + "?" + query)["results"]
        if len(existing) > 1:
            raise ValueError(f"Multiple Confluence attachments named {filename!r}")
        operation = "unchanged"
        if not existing:
            boundary = "qualix-" + uuid.uuid4().hex
            media_type = {".json": "application/json", ".png": "image/png"}.get(
                filename[filename.rfind(".") :], "application/xml"
            )
            body = (
                (
                    f"--{boundary}\r\n"
                    'Content-Disposition: form-data; name="comment"\r\n\r\n'
                    f"Qualix SHA256: {digest}\r\n"
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                    f"Content-Type: {media_type}\r\n\r\n"
                ).encode()
                + attachment["content"]
                + f"\r\n--{boundary}--\r\n".encode()
            )
            self.request(
                "POST",
                endpoint,
                body,
                headers={
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                    "X-Atlassian-Token": "nocheck",
                },
            )
            operation = "created"
        saved = self.request("GET", endpoint + "?" + query)["results"]
        if len(saved) != 1 or saved[0]["title"] != filename:
            raise RuntimeError(f"Confluence attachment read-back failed for {filename!r}")
        download = saved[0]["_links"]["download"]
        if not download.startswith("/") or download.startswith("//"):
            raise ValueError("Confluence returned an unsafe attachment download URL")
        base_path = urlsplit(self.config.server_url).path.rstrip("/")
        if base_path and download.startswith(base_path + "/"):
            download = download[len(base_path) :]
        content = self.request("GET", download, binary=True)
        if hashlib.sha256(content).hexdigest() != digest:
            raise RuntimeError(
                f"Confluence attachment checksum verification failed for {filename!r}"
            )
        return {
            "id": saved[0]["id"],
            "filename": filename,
            "sha256": digest,
            "operation": operation,
        }

    def get_page(self, page_id: str):
        return self.request(
            "GET",
            f"/rest/api/content/{page_id}?expand=body.storage,version,ancestors,space,"
            "metadata.properties.content-appearance-draft,"
            "metadata.properties.content-appearance-published",
        )

    def check_parent(self):
        parent = self.get_page(self.config.parent_page_id)
        if parent["space"]["key"] != self.config.space_key or parent["status"] != "current":
            raise ValueError("Parent page is not current or belongs to a different space")

    def store(self, title: str, body: str, parent_id: str):
        if len(title) > 255:
            raise ValueError("Confluence page title exceeds 255 characters")
        owner = hashlib.sha256(f"{self.config.project}\n{title}\n{parent_id}".encode()).hexdigest()
        marker = f"<p><em>Generated by Qualix. Publisher ID: {owner}</em></p>"
        body = marker + body
        width = "full-width" if self.config.full_width else "fixed-width"
        appearance = {
            key: {"value": width}
            for key in ("content-appearance-draft", "content-appearance-published")
        }

        def matches_width(page):
            properties = page.get("metadata", {}).get("properties", {})
            return all(
                properties.get(key, {}).get("value") == width
                for key in ("content-appearance-draft", "content-appearance-published")
            )

        query = urlencode(
            {
                "spaceKey": self.config.space_key,
                "title": title,
                "type": "page",
                "expand": (
                    "body.storage,version,ancestors,"
                    "metadata.properties.content-appearance-draft,"
                    "metadata.properties.content-appearance-published"
                ),
                "limit": 2,
            }
        )
        existing = self.request("GET", "/rest/api/content?" + query)["results"]
        if len(existing) > 1:
            raise ValueError(f"Multiple Confluence pages have the title {title!r}")
        payload: Dict[str, Any] = {
            "type": "page",
            "title": title,
            "body": {"storage": {"value": body, "representation": "storage"}},
            "metadata": {"properties": appearance},
        }
        operation = "created"
        if existing:
            page = existing[0]
            old_body = page["body"]["storage"]["value"]
            ancestors = page.get("ancestors", [])
            if not ancestors or ancestors[-1]["id"] != parent_id or marker not in old_body:
                raise ValueError(f"Refusing to overwrite an unmanaged or relocated page: {title}")
            if normalized_storage(old_body) == normalized_storage(body) and matches_width(page):
                operation = "unchanged"
            else:
                payload["version"] = {
                    "number": page["version"]["number"] + 1,
                    "message": "Qualix test dashboard update",
                }
                page = self.request("PUT", f"/rest/api/content/{page['id']}", payload)
                operation = "updated"
        else:
            payload.update(
                {
                    "space": {"key": self.config.space_key},
                    "ancestors": [{"id": parent_id}],
                }
            )
            payload["metadata"]["properties"]["editor"] = {"value": "v2"}
            page = self.request("POST", "/rest/api/content", payload)
        saved = self.get_page(page["id"])
        if (
            marker not in saved["body"]["storage"]["value"]
            or saved["ancestors"][-1]["id"] != parent_id
            or normalized_storage(saved["body"]["storage"]["value"]) != normalized_storage(body)
            or not matches_width(saved)
        ):
            raise RuntimeError(f"Confluence read-back verification failed for {title!r}")
        return {
            "id": saved["id"],
            "title": title,
            "operation": operation,
            "version": saved["version"]["number"],
            "url": self.config.server_url + "/pages/viewpage.action?pageId=" + saved["id"],
        }
