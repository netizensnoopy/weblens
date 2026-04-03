from __future__ import annotations

from functools import lru_cache
from html import unescape
from html.parser import HTMLParser
import re
from typing import Iterator

from .classify import looks_like_obvious_javascript_shell


_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_NOISE_BLOCK_RE = re.compile(
    r"<(script|style|noscript|svg|canvas|template)\b.*?>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)
_MULTILINE_BREAK_RE = re.compile(r"\n{3,}")
_TRAILING_SPACE_RE = re.compile(r"[ \t]+\n")
_BODY_RE = re.compile(r"<body\b.*?</body>", re.IGNORECASE | re.DOTALL)
_VISIBLE_TEXT_WHITESPACE_RE = re.compile(r"[ \t]+")
_SELECTOLAX_UNSET = object()
_SELECTOLAX_PARSER = _SELECTOLAX_UNSET
_IGNORED_TAGS = {"script", "style", "noscript", "nav", "aside", "form", "button", "select", "option"}
_BLOCK_TAGS = {"p", "article", "section", "div", "main", "header", "footer"}
_LIST_CONTAINER_TAGS = {"ul", "ol"}
_TABLE_CONTAINER_TAGS = {"table", "tbody", "thead", "tfoot"}
_CELL_TAGS = {"th", "td"}
_HEADING_LEVELS = {
    "h1": 1,
    "h2": 2,
    "h3": 3,
    "h4": 4,
    "h5": 5,
    "h6": 6,
}


@lru_cache(maxsize=1)
def _load_trafilatura():
    import trafilatura

    return trafilatura


def _load_selectolax():
    global _SELECTOLAX_PARSER

    if _SELECTOLAX_PARSER is _SELECTOLAX_UNSET:
        try:
            from selectolax.parser import HTMLParser as SelectolaxHTMLParser
        except ImportError:
            _SELECTOLAX_PARSER = None
        else:
            _SELECTOLAX_PARSER = SelectolaxHTMLParser

    if _SELECTOLAX_PARSER is None:
        raise ImportError("selectolax is not installed")

    return _SELECTOLAX_PARSER


class _FallbackMarkdownExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._parts: list[str] = []
        self._ignore_depth = 0
        self._heading_level: int | None = None
        self._in_cell = False
        self._current_row: list[str] = []
        self._row_count = 0
        self._text_chunks = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in _IGNORED_TAGS:
            self._ignore_depth += 1
            return
        if self._ignore_depth:
            return

        if tag in _HEADING_LEVELS:
            self._heading_level = _HEADING_LEVELS[tag]
            self._parts.append("\n")
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")
        elif tag in _LIST_CONTAINER_TAGS:
            self._parts.append("\n")
        elif tag == "li":
            self._parts.append("\n- ")
        elif tag == "br":
            self._parts.append("\n")
        elif tag == "tr":
            self._current_row = []
        elif tag in _CELL_TAGS:
            self._in_cell = True

    def handle_endtag(self, tag: str) -> None:
        if tag in _IGNORED_TAGS:
            self._ignore_depth = max(0, self._ignore_depth - 1)
            return
        if self._ignore_depth:
            return

        if tag in _HEADING_LEVELS:
            self._parts.append("\n")
            self._heading_level = None
        elif tag in _BLOCK_TAGS:
            self._parts.append("\n")
        elif tag in _LIST_CONTAINER_TAGS:
            self._parts.append("\n")
        elif tag in _CELL_TAGS:
            self._in_cell = False
        elif tag == "tr" and self._current_row:
            self._parts.append("\n| " + " | ".join(self._current_row) + " |\n")
            if self._row_count == 0:
                separators = " | ".join(["---"] * len(self._current_row))
                self._parts.append("| " + separators + " |\n")
            self._row_count += 1

    def handle_data(self, data: str) -> None:
        if self._ignore_depth:
            return

        text = unescape(data).strip()
        if not text:
            return
        self._text_chunks += 1

        if self._heading_level is not None:
            self._parts.append(f'{"#" * self._heading_level} {text}\n')
            return

        if self._in_cell:
            self._current_row.append(text)
            return

        self._parts.append(text + " ")

    def markdown(self) -> str:
        collapsed = "".join(self._parts)
        collapsed = _MULTILINE_BREAK_RE.sub("\n\n", collapsed)
        collapsed = _TRAILING_SPACE_RE.sub("\n", collapsed)
        return collapsed.strip()

    @property
    def text_chunks(self) -> int:
        return self._text_chunks


def _strip_html_noise(html: str) -> str:
    without_comments = _COMMENT_RE.sub("", html)
    return _NOISE_BLOCK_RE.sub("", without_comments)


def _node_html(node) -> str | None:
    html = getattr(node, "html", None)
    if callable(html):
        html = html()
    if isinstance(html, str) and html.strip():
        return html
    return None


def _extract_body_html(html: str) -> str:
    try:
        SelectolaxHTMLParser = _load_selectolax()
    except ImportError:
        SelectolaxHTMLParser = None

    if SelectolaxHTMLParser is not None:
        try:
            tree = SelectolaxHTMLParser(html)
        except Exception:
            tree = None
        if tree is not None:
            body = getattr(tree, "body", None)
            body_html = _node_html(body)
            if body_html:
                return body_html

    match = _BODY_RE.search(html)
    if match:
        fragment = match.group(0)
        if fragment.strip():
            return fragment
    return html


def _extract_fast_markdown_htmlparser(html: str) -> tuple[str, int]:
    parser = _FallbackMarkdownExtractor()
    parser.feed(html)
    parser.close()
    return parser.markdown(), parser.text_chunks


class _SelectolaxMarkdownBuilder:
    def __init__(self) -> None:
        self.parts: list[str] = []
        self.row_count = 0
        self.text_chunks = 0

    def add_text(self, text: str) -> None:
        stripped = unescape(text).strip()
        if not stripped:
            return
        self.parts.append(stripped + " ")
        self.text_chunks += 1

    def add_heading(self, level: int, text: str) -> None:
        stripped = unescape(text).strip()
        if not stripped:
            return
        self.parts.append("\n")
        self.parts.append(f'{"#" * level} {stripped}\n')
        self.text_chunks += 1

    def add_table_row(self, row: list[str]) -> None:
        if not row:
            return
        self.parts.append("\n| " + " | ".join(row) + " |\n")
        if self.row_count == 0:
            separators = " | ".join(["---"] * len(row))
            self.parts.append("| " + separators + " |\n")
        self.row_count += 1
        self.text_chunks += len(row)

    def markdown(self) -> str:
        collapsed = "".join(self.parts)
        collapsed = _MULTILINE_BREAK_RE.sub("\n\n", collapsed)
        collapsed = _TRAILING_SPACE_RE.sub("\n", collapsed)
        return collapsed.strip()


def _iter_selectolax_children(node) -> Iterator:
    child = getattr(node, "child", None)
    while child is not None:
        yield child
        child = getattr(child, "next", None)


def _node_text(node) -> str:
    text = node.text(separator=" ", strip=True)
    return unescape(text).strip()


def _walk_selectolax(node, builder: _SelectolaxMarkdownBuilder) -> None:
    tag = getattr(node, "tag", None)
    if not tag:
        return
    if tag in _IGNORED_TAGS:
        return
    if tag == "-text":
        builder.add_text(_node_text(node))
        return
    if tag in _HEADING_LEVELS:
        builder.add_heading(_HEADING_LEVELS[tag], _node_text(node))
        return
    if tag == "br":
        builder.parts.append("\n")
        return
    if tag == "li":
        builder.parts.append("\n- ")
        for child in _iter_selectolax_children(node):
            _walk_selectolax(child, builder)
        return
    if tag == "tr":
        row = []
        for child in _iter_selectolax_children(node):
            child_tag = getattr(child, "tag", None)
            if child_tag in _CELL_TAGS:
                text = _node_text(child)
                if text:
                    row.append(text)
        builder.add_table_row(row)
        return
    if tag in _BLOCK_TAGS or tag in _LIST_CONTAINER_TAGS:
        builder.parts.append("\n")
        for child in _iter_selectolax_children(node):
            _walk_selectolax(child, builder)
        builder.parts.append("\n")
        return
    if tag in _TABLE_CONTAINER_TAGS:
        for child in _iter_selectolax_children(node):
            _walk_selectolax(child, builder)
        return
    for child in _iter_selectolax_children(node):
        _walk_selectolax(child, builder)


def _extract_fast_markdown_selectolax(html: str) -> tuple[str, int]:
    SelectolaxHTMLParser = _load_selectolax()
    tree = SelectolaxHTMLParser(html)
    root = getattr(tree, "body", None) or tree
    builder = _SelectolaxMarkdownBuilder()
    _walk_selectolax(root, builder)
    return builder.markdown(), builder.text_chunks


def _extract_fast_markdown(html: str) -> tuple[str, int]:
    try:
        return _extract_fast_markdown_selectolax(html)
    except Exception:
        return _extract_fast_markdown_htmlparser(html)


def _extract_with_trafilatura(html: str) -> str:
    try:
        trafilatura = _load_trafilatura()
    except ImportError:
        return ""

    extracted = trafilatura.extract(
        html,
        output_format="markdown",
        include_formatting=True,
        include_links=True,
        include_tables=True,
        favor_precision=True,
    )
    return extracted.strip() if extracted else ""


def _normalize_visible_text(text: str) -> str:
    lines = []
    for raw_line in text.splitlines():
        collapsed = _VISIBLE_TEXT_WHITESPACE_RE.sub(" ", raw_line).strip()
        if collapsed:
            lines.append(collapsed)

    normalized = "\n".join(lines)
    normalized = _MULTILINE_BREAK_RE.sub("\n\n", normalized)
    return normalized.strip()


def _visible_text_is_sufficient(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    if len(stripped) >= 400:
        return True
    if len(stripped) >= 180:
        return True
    line_count = sum(1 for line in stripped.splitlines() if line.strip())
    return line_count >= 6 and len(stripped) >= 100


def _fast_path_is_sufficient(markdown: str, html: str, text_chunks: int) -> bool:
    stripped = markdown.strip()
    if not stripped:
        return False
    if "| --- |" in stripped:
        return True
    if len(stripped) >= 400:
        return True
    if len(stripped) >= 180 and ("\n- " in stripped or "#" in stripped):
        return True
    if len(html) <= 1500 and text_chunks >= 3 and len(stripped) >= 60:
        return True
    if text_chunks >= 8 and len(stripped) >= 120:
        return True
    return False


def extract_markdown(html: str) -> str:
    if not html or not html.strip():
        return ""

    if looks_like_obvious_javascript_shell(html):
        return ""

    body_html = _extract_body_html(html)
    cleaned_body_html = _strip_html_noise(body_html)
    fast_markdown, text_chunks = _extract_fast_markdown(cleaned_body_html)
    if _fast_path_is_sufficient(fast_markdown, cleaned_body_html, text_chunks):
        return fast_markdown

    extracted = _extract_with_trafilatura(html)
    if extracted:
        return extracted

    return fast_markdown


def extract_rendered_markdown(html: str, *, visible_text: str = "") -> str:
    if not html or not html.strip():
        return _normalize_visible_text(visible_text)

    body_html = _extract_body_html(html)
    cleaned_body_html = _strip_html_noise(body_html)
    fast_markdown, text_chunks = _extract_fast_markdown(cleaned_body_html)
    if _fast_path_is_sufficient(fast_markdown, cleaned_body_html, text_chunks):
        return fast_markdown

    extracted = _extract_with_trafilatura(html)
    if extracted:
        return extracted

    normalized_visible_text = _normalize_visible_text(visible_text)
    if _visible_text_is_sufficient(normalized_visible_text):
        return normalized_visible_text

    if fast_markdown.strip():
        return fast_markdown
    return normalized_visible_text
