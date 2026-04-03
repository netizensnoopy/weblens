from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from threading import Lock
from typing import Mapping


def _header_value(headers: Mapping[str, str], name: str) -> str | None:
    target = name.lower()
    for key, value in headers.items():
        if str(key).lower() == target:
            return str(value)
    return None


@dataclass(frozen=True)
class CachedPage:
    markdown: str
    etag: str | None = None
    last_modified: str | None = None


class PageCache:
    """Small in-memory cache for conditional GET validators and markdown bodies."""

    def __init__(self, max_entries: int = 128) -> None:
        if int(max_entries) <= 0:
            raise ValueError("max_entries must be greater than zero")
        self._max_entries = int(max_entries)
        self._entries: OrderedDict[str, CachedPage] = OrderedDict()
        self._lock = Lock()

    def conditional_headers(self, url: str) -> dict[str, str]:
        with self._lock:
            entry = self._entries.get(url)
            if entry is None:
                return {}
            self._entries.move_to_end(url)

        headers: dict[str, str] = {}
        if entry.etag:
            headers["If-None-Match"] = entry.etag
        if entry.last_modified:
            headers["If-Modified-Since"] = entry.last_modified
        return headers

    def get_markdown(self, url: str) -> str | None:
        with self._lock:
            entry = self._entries.get(url)
            if entry is None:
                return None
            self._entries.move_to_end(url)
            return entry.markdown

    def store(self, url: str, response_headers: Mapping[str, str], markdown: str) -> None:
        etag = _header_value(response_headers, "etag")
        last_modified = _header_value(response_headers, "last-modified")
        if not etag and not last_modified:
            return

        entry = CachedPage(markdown=markdown, etag=etag, last_modified=last_modified)
        with self._lock:
            self._entries[url] = entry
            self._entries.move_to_end(url)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)
