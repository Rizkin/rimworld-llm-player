"""Knowledge text sanitizer — strip unsafe / non-reference content (Phase 1 Agent C).

Never evaluates, executes, or fetches anything. Pure string transforms only.
"""

from __future__ import annotations

import re
from typing import Any

SUMMARY_MAX_CHARS = 1200
ACTION_WARNING_MAX_CHARS = 200

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```|~~~[\s\S]*?~~~")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_MARKDOWN_LINK_RE = re.compile(r"\[([^\]]*)\]\((https?://[^)]+|www\.[^)]+)\)", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


class KnowledgeTextSanitizer:
    """Sanitize free-text fields from knowledge cards before prompt injection."""

    def passes_shape_check(self, value: Any) -> bool:
        """Drop non-string or empty-after-strip values."""
        return isinstance(value, str) and bool(value.strip())

    def sanitize(self, text: str, *, max_chars: int | None = None) -> str:
        """Strip controls/HTML/fenced code/URLs, collapse whitespace, optionally cap length."""
        if not isinstance(text, str):
            return ""
        cleaned = self._strip_controls_and_binary(text)
        cleaned = _FENCED_CODE_RE.sub(" ", cleaned)
        cleaned = _HTML_TAG_RE.sub(" ", cleaned)
        cleaned = _MARKDOWN_LINK_RE.sub(r"\1", cleaned)
        cleaned = _URL_RE.sub(" ", cleaned)
        cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
        if max_chars is not None and max_chars >= 0 and len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars].rstrip()
        return cleaned

    def sanitize_summary(self, text: str) -> str:
        return self.sanitize(text, max_chars=SUMMARY_MAX_CHARS)

    def sanitize_action_or_warning(self, text: str) -> str:
        return self.sanitize(text, max_chars=ACTION_WARNING_MAX_CHARS)

    @staticmethod
    def _strip_controls_and_binary(text: str) -> str:
        out: list[str] = []
        for ch in text:
            code = ord(ch)
            if ch in "\t\n\r":
                out.append(" ")
                continue
            if code < 32 or code == 0x7F:
                continue
            if 0xD800 <= code <= 0xDFFF:
                continue
            if code >= 0xFFFE:
                continue
            out.append(ch)
        return "".join(out)
