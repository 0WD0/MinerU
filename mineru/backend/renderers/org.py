# Copyright (c) Opendatalab. All rights reserved.
"""Org-mode renderer for MinerU content_list_v2.

The renderer intentionally consumes the backend-neutral ``content_list_v2``
shape instead of Markdown.  This keeps Org output independent from Markdown
syntax quirks and lets PDF/VLM/Office backends share the same rendering logic.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from html import unescape
from typing import Any, Iterable

from bs4 import BeautifulSoup

from mineru.utils.enum_class import ContentTypeV2


PAGE_DECORATION_TYPES = {
    ContentTypeV2.PAGE_HEADER,
    ContentTypeV2.PAGE_FOOTER,
    ContentTypeV2.PAGE_NUMBER,
    ContentTypeV2.PAGE_ASIDE_TEXT,
}


@dataclass(slots=True)
class OrgRenderOptions:
    """Options controlling Org rendering.

    Attributes:
        title: Optional Org document title.  If omitted, no ``#+title`` line is
            emitted unless another metadata field is present.
        author: Optional ``#+author`` value.
        date: Optional ``#+date`` value.
        description: Optional ``#+description`` value.
        startup: Optional ``#+startup`` value.
        org_options: Optional ``#+options`` value.
        language: Optional ``#+language`` value.
        include_header: Emit Org metadata header lines.
        infer_heading_levels: Apply conservative textbook-style heading level
            inference when MinerU reports all title levels as 1.
        skip_page_decorations: Skip page headers/footers/numbers in body.
        preserve_visual_capture: Preserve OCR/VLM textual capture for visual
            blocks in ``:CAPTURE:`` drawers.
        preserve_complex_table_image: For complex tables, keep the original
            table image in ``:CAPTURE:`` when available.
    """

    title: str | None = None
    author: str | None = None
    date: str | None = None
    description: str | None = None
    startup: str | None = "overview entitiespretty"
    org_options: str | None = "num:nil"
    language: str | None = None
    include_header: bool = True
    infer_heading_levels: bool = True
    skip_page_decorations: bool = True
    preserve_visual_capture: bool = True
    preserve_complex_table_image: bool = True


class OrgRenderer:
    def __init__(self, options: OrgRenderOptions | None = None):
        self.options = options or OrgRenderOptions()
        self._used_ids: dict[str, int] = {}
        self._current_heading_level = 1
        self._page_number: int = 0

    def render(self, content_list_v2: list[Any]) -> str:
        blocks_by_page = normalize_content_list_v2_pages(content_list_v2)
        out: list[str] = []
        if self.options.include_header:
            out.extend(self._render_header())

        for page_blocks in blocks_by_page:
            self._page_number += 1
            for block in page_blocks:
                rendered = self._render_block(block)
                if not rendered:
                    continue
                append_block(out, rendered)

        return "\n".join(out).rstrip() + "\n"

    def _render_header(self) -> list[str]:
        lines: list[str] = []
        if self.options.title:
            lines.append(f"#+title: {org_keyword_value(self.options.title)}")
        if self.options.author:
            lines.append(f"#+author: {org_keyword_value(self.options.author)}")
        if self.options.date:
            lines.append(f"#+date: {org_keyword_value(self.options.date)}")
        if self.options.description:
            lines.append(f"#+description: {org_keyword_value(self.options.description)}")
        if self.options.startup:
            lines.append(f"#+startup: {self.options.startup}")
        if self.options.org_options:
            lines.append(f"#+options: {self.options.org_options}")
        if self.options.language:
            lines.append(f"#+language: {self.options.language}")
        if lines:
            lines.append("")
        return lines

    def _render_block(self, block: dict[str, Any]) -> list[str]:
        block_type = block.get("type")
        content = block.get("content", {}) or {}

        if self.options.skip_page_decorations and block_type in PAGE_DECORATION_TYPES:
            return []

        if block_type == ContentTypeV2.TITLE:
            title = inline_tokens_to_org(content.get("title_content", []), compact=True)
            if not title:
                return []
            mineru_level = content.get("level", 1)
            level = self._resolve_heading_level(title, mineru_level)
            self._current_heading_level = level
            custom_id = self._heading_custom_id(title, block.get("anchor"))
            lines = [f"{'*' * level} {escape_heading_text(title)}"]
            if custom_id:
                lines.extend([":properties:", f":custom_id: {custom_id}", ":end:"])
            return lines

        if block_type == ContentTypeV2.PARAGRAPH:
            text = inline_tokens_to_org(content.get("paragraph_content", []))
            return org_text_lines(text)

        if block_type == ContentTypeV2.LIST:
            return self._render_list(content)

        if block_type == ContentTypeV2.INDEX:
            return self._render_list(content)

        if block_type == ContentTypeV2.EQUATION_INTERLINE:
            return self._render_equation(content)

        if block_type == ContentTypeV2.IMAGE:
            return self._render_visual_block(
                caption_tokens=content.get("image_caption", []),
                footnote_tokens=content.get("image_footnote", []),
                image_path=get_image_source_path(content),
                capture=content.get("content", "") or "",
                name_prefix="fig",
            )

        if block_type == ContentTypeV2.SEAL:
            caption_tokens = content.get("seal_content", [])
            return self._render_visual_block(
                caption_tokens=caption_tokens,
                footnote_tokens=[],
                image_path=get_image_source_path(content),
                capture="",
                name_prefix="fig",
            )

        if block_type == ContentTypeV2.CHART:
            return self._render_visual_block(
                caption_tokens=content.get("chart_caption", []),
                footnote_tokens=content.get("chart_footnote", []),
                image_path=get_image_source_path(content),
                capture=content.get("content", "") or "",
                name_prefix="fig",
            )

        if block_type == ContentTypeV2.TABLE:
            return self._render_table(content)

        if block_type == ContentTypeV2.CODE:
            return self._render_code(
                caption_tokens=content.get("code_caption", []),
                footnote_tokens=content.get("code_footnote", []),
                body_tokens=content.get("code_content", []),
                language=content.get("code_language", "text") or "text",
            )

        if block_type == ContentTypeV2.ALGORITHM:
            return self._render_code(
                caption_tokens=content.get("algorithm_caption", []),
                footnote_tokens=content.get("algorithm_footnote", []),
                body_tokens=content.get("algorithm_content", []),
                language="text",
            )

        if block_type == ContentTypeV2.PAGE_FOOTNOTE:
            text = inline_tokens_to_org(content.get("page_footnote_content", []))
            if not text:
                return []
            # Extract page-local number: "1 Footnote text" -> local_num=1, body="Footnote text"
            local_num = "0"
            body = text.strip()
            prefix_match = re.match(r'^(\d+)\s+', body)
            if prefix_match:
                local_num = prefix_match.group(1)
                body = body[prefix_match.end():].strip()
            fn_id = f"{self._page_number}-{local_num}"
            return [f"[fn:{fn_id}] {body}"]

        return []

    def _resolve_heading_level(self, title: str, mineru_level: Any) -> int:
        level = 1
        try:
            level = int(mineru_level)
        except (TypeError, ValueError):
            level = 1
        level = max(1, min(level, 6))
        if not self.options.infer_heading_levels:
            return level

        inferred = infer_common_heading_level(title)
        if inferred is None:
            return level
        # Trust explicit nested levels from backends, but repair the common case
        # where every title is exported as level 1.
        if level == 1 or inferred < level:
            return inferred
        return level

    def _heading_custom_id(self, title: str, anchor: Any = None) -> str | None:
        if isinstance(anchor, str) and anchor.strip():
            return self._unique_id(slugify(anchor.strip(), fallback_prefix="anchor"))
        base = semantic_heading_id_base(title)
        if not base:
            base = slugify(title, fallback_prefix="heading")
        return self._unique_id(base)

    def _unique_id(self, base: str) -> str:
        base = re.sub(r"-+", "-", base.strip("-")) or "id"
        count = self._used_ids.get(base, 0) + 1
        self._used_ids[base] = count
        return base if count == 1 else f"{base}-{count}"

    def _name_from_caption(self, caption: str, prefix: str) -> str | None:
        base = semantic_caption_name_base(caption, prefix)
        if not base:
            if not caption.strip():
                return None
            base = slugify(caption, fallback_prefix=prefix)
        return self._unique_id(base)

    def _render_list(self, content: dict[str, Any]) -> list[str]:
        attribute = str(content.get("attribute", "unordered")).lower()
        marker = "1." if attribute == "ordered" else "-"
        out: list[str] = []
        for item in content.get("list_items", []) or []:
            item_text = inline_tokens_to_org(item.get("item_content", []))
            if item_text:
                item_lines = org_text_lines(item_text)
                out.append(f"{marker} {item_lines[0]}")
                out.extend(f"  {line}" for line in item_lines[1:])
        return out

    def _render_equation(self, content: dict[str, Any]) -> list[str]:
        math = str(content.get("math_content", "") or "").strip()
        if math:
            return ["\\[", math, "\\]"]
        image_path = get_image_source_path(content)
        if image_path:
            return [org_file_link(image_path)]
        return []

    def _render_visual_block(
        self,
        *,
        caption_tokens: list[dict[str, Any]],
        footnote_tokens: list[dict[str, Any]],
        image_path: str,
        capture: str,
        name_prefix: str,
    ) -> list[str]:
        caption = inline_tokens_to_org(caption_tokens, compact=True)
        footnote = inline_tokens_to_org(footnote_tokens, compact=True)
        out: list[str] = []
        if caption:
            out.append(f"#+caption: {caption}")
        name = self._name_from_caption(caption, name_prefix)
        if name:
            out.append(f"#+name: {name}")
        if image_path:
            out.append(org_file_link(image_path))
        if footnote:
            out.extend(["#+begin_quote", *org_text_lines(f"图注：{footnote}"), "#+end_quote"])
        if self.options.preserve_visual_capture:
            out.extend(render_capture_drawer(capture))
        return out

    def _render_table(self, content: dict[str, Any]) -> list[str]:
        caption = inline_tokens_to_org(content.get("table_caption", []), compact=True)
        footnote = inline_tokens_to_org(content.get("table_footnote", []), compact=True)
        rows = html_table_to_rows(content.get("html", "") or "")
        out: list[str] = []
        if caption:
            out.append(f"#+caption: {caption}")
        name = self._name_from_caption(caption, "table")
        if name:
            out.append(f"#+name: {name}")
        if rows:
            out.extend(render_org_table(rows))
        image_path = get_image_source_path(content)
        is_complex = content.get("table_type") == ContentTypeV2.TABLE_COMPLEX
        if self.options.preserve_complex_table_image and image_path and is_complex:
            out.extend(render_capture_drawer(org_file_link(image_path), capture_format="org"))
        if footnote:
            out.extend(["#+begin_quote", *org_text_lines(f"表注：{footnote}"), "#+end_quote"])
        return out

    def _render_code(
        self,
        *,
        caption_tokens: list[dict[str, Any]],
        footnote_tokens: list[dict[str, Any]],
        body_tokens: list[dict[str, Any]],
        language: str,
    ) -> list[str]:
        caption = inline_tokens_to_org(caption_tokens, compact=True)
        footnote = inline_tokens_to_org(footnote_tokens, compact=True)
        body = inline_tokens_to_org(body_tokens)
        if not body:
            return []
        lang = normalize_src_language(language)
        out: list[str] = []
        if caption:
            out.append(f"#+caption: {caption}")
            name = self._name_from_caption(caption, "code")
            if name:
                out.append(f"#+name: {name}")
        out.append(f"#+begin_src {lang}".rstrip())
        out.extend(body.rstrip("\n").splitlines())
        out.append("#+end_src")
        if footnote:
            out.extend(["#+begin_quote", *org_text_lines(f"代码注：{footnote}"), "#+end_quote"])
        return out


# ---------------------------------------------------------------------------
# Public API


def render_content_list_v2_to_org(
    content_list_v2: list[Any],
    *,
    title: str | None = None,
    author: str | None = None,
    date: str | None = None,
    description: str | None = None,
    include_header: bool = True,
    infer_heading_levels: bool = True,
) -> str:
    """Render MinerU ``content_list_v2`` to Org-mode text."""

    renderer = OrgRenderer(
        OrgRenderOptions(
            title=title,
            author=author,
            date=date,
            description=description,
            include_header=include_header,
            infer_heading_levels=infer_heading_levels,
        )
    )
    return renderer.render(content_list_v2)


# ---------------------------------------------------------------------------
# Helpers


def normalize_content_list_v2_pages(content_list_v2: list[Any]) -> list[list[dict[str, Any]]]:
    if not content_list_v2:
        return []
    if all(isinstance(item, dict) for item in content_list_v2):
        return [content_list_v2]  # flat content list fallback
    pages: list[list[dict[str, Any]]] = []
    for page in content_list_v2:
        if isinstance(page, list):
            pages.append([block for block in page if isinstance(block, dict)])
        elif isinstance(page, dict):
            pages.append([page])
    return pages


def append_block(out: list[str], lines: list[str]) -> None:
    if out and out[-1] != "":
        out.append("")
    out.extend(lines)
    out.append("")


def org_keyword_value(value: str) -> str:
    return " ".join(str(value).split())


def escape_heading_text(text: str) -> str:
    return " ".join(text.split())


def org_text_lines(text: str) -> list[str]:
    lines = str(text or "").splitlines() or [""]
    return [escape_org_line_start(line.rstrip()) for line in lines]


def escape_org_line_start(line: str) -> str:
    stripped = line.lstrip()
    indent = line[: len(line) - len(stripped)]
    if stripped.startswith(("*", "#+", ",*", ",#+")):
        return f"{indent},{stripped}"
    if stripped.startswith("#") and not stripped.startswith("#+"):
        return f"{indent},{stripped}"
    return line


def inline_tokens_to_org(tokens: Iterable[dict[str, Any]] | None, *, compact: bool = False) -> str:
    parts: list[str] = []
    for token in tokens or []:
        if not isinstance(token, dict):
            continue
        token_type = token.get("type")
        content = unescape(str(token.get("content", "") or ""))
        if token_type == ContentTypeV2.SPAN_EQUATION_INLINE or token_type == "equation_inline":
            if content.strip():
                parts.append(r"\(" + content.strip() + r"\)")
        elif token_type == ContentTypeV2.SPAN_CODE_INLINE or token_type == "code_inline":
            if content:
                parts.append("~" + content.replace("~", r"\~") + "~")
        elif token_type == ContentTypeV2.SPAN_PHONETIC or token_type == "phonetic":
            parts.append(content)
        elif token_type == ContentTypeV2.SPAN_MD or token_type == "md":
            parts.append(markdown_inline_to_org(content))
        elif token_type == "hyperlink":
            text = content or str(token.get("text", "") or "")
            url = str(token.get("url", "") or token.get("href", "") or "")
            parts.append(org_link(url, text) if url else text)
        else:
            parts.append(content)
    text = "".join(parts)
    if compact:
        text = re.sub(r"\s+", " ", text).strip()
    else:
        text = re.sub(r"[ \t]+", " ", text).strip()
    return text


def markdown_inline_to_org(text: str) -> str:
    # Office content may already contain small Markdown fragments.  Keep this
    # intentionally conservative; complex Markdown should be preserved as text.
    text = re.sub(r"!\[([^\]\n]*)\]\(([^)\n]+)\)", lambda m: org_file_link(m.group(2), m.group(1)), text)
    text = re.sub(r"(?<!!)\[([^\]\n]+)\]\(([^)\n]+)\)", lambda m: org_link(m.group(2), m.group(1)), text)
    text = re.sub(r"`([^`\n]+)`", r"~\1~", text)
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"*\1*", text)
    return text


def org_link(target: str, label: str = "") -> str:
    target = str(target or "").strip()
    label = str(label or "").strip()
    if not target:
        return label
    return f"[[{target}][{label}]]" if label else f"[[{target}]]"


def org_file_link(path: str, label: str = "") -> str:
    path = str(path or "").strip()
    if not path or path.endswith("/"):
        return ""
    if path.startswith("file:"):
        target = path
    else:
        target = f"file:{path}"
    return f"[[{target}][{label}]]" if label else f"[[{target}]]"


def get_image_source_path(content: dict[str, Any]) -> str:
    image_source = content.get("image_source") or {}
    if isinstance(image_source, dict):
        return str(image_source.get("path", "") or "").strip()
    return ""


def infer_common_heading_level(title: str) -> int | None:
    text = title.strip()
    if not text:
        return None
    if re.match(r"^第\s*\d+\s*章\b", text):
        return 1
    if re.match(r"^(chapter|part)\s+\d+\b", text, flags=re.I):
        return 1
    if re.match(r"^appendix\b", text, flags=re.I):
        return 1
    match = re.match(r"^(\d+(?:\.\d+)+)\b", text)
    if match:
        return min(match.group(1).count(".") + 1, 6)
    if re.match(r"^\d+\s+\S", text):
        return 1
    if re.match(r"^习题\s*\d+\b", text):
        return 2
    if re.match(r"^\[?例\s*\d+\s*[-.]\s*\d+\]?", text):
        return 4
    if re.match(r"^(example|theorem|definition|lemma|corollary)\s+\d", text, flags=re.I):
        return 4
    if re.match(r"^(定理|定义|引理|推论)\s*\d", text):
        return 4
    return None


def semantic_heading_id_base(title: str) -> str | None:
    text = title.strip()
    match = re.match(r"^第\s*(\d+)\s*章\b", text)
    if match:
        return f"chapter-{match.group(1)}"
    match = re.match(r"^(\d+(?:\.\d+)*)\b", text)
    if match:
        number = match.group(1)
        return f"section-{number}" if "." in number else f"chapter-{number}"
    match = re.match(r"^习题\s*(\d+)\b", text)
    if match:
        return f"exercises-{match.group(1)}"
    match = re.match(r"^\[?例\s*(\d+)\s*[-.]\s*(\d+)\]?", text)
    if match:
        return f"example-{match.group(1)}-{match.group(2)}"
    match = re.match(r"^(定理|定义|引理|推论)\s*(\d+)\s*[-.]\s*(\d+)", text)
    if match:
        label = {
            "定理": "theorem",
            "定义": "definition",
            "引理": "lemma",
            "推论": "corollary",
        }.get(match.group(1), "statement")
        return f"{label}-{match.group(2)}-{match.group(3)}"
    return None


def semantic_caption_name_base(caption: str, prefix: str) -> str | None:
    text = caption.strip()
    if not text:
        return None
    match = re.search(r"图\s*(\d+)\s*[-－.]\s*(\d+)", text)
    if match:
        return f"fig-{match.group(1)}-{match.group(2)}"
    match = re.search(r"表\s*(\d+)\s*[-－.]\s*(\d+)", text)
    if match:
        return f"table-{match.group(1)}-{match.group(2)}"
    match = re.search(r"(?:figure|fig\.)\s*(\d+(?:\.\d+)*)", text, flags=re.I)
    if match:
        return "fig-" + match.group(1).replace(".", "-")
    match = re.search(r"table\s*(\d+(?:\.\d+)*)", text, flags=re.I)
    if match:
        return "table-" + match.group(1).replace(".", "-")
    return None


def slugify(text: str, fallback_prefix: str) -> str:
    text = re.sub(r"\s+", "-", text.strip().lower())
    text = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff._-]+", "-", text)
    text = re.sub(r"-+", "-", text).strip("-._")
    if text:
        return text[:80]
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:10]
    return f"{fallback_prefix}-{digest}"


def normalize_src_language(language: str) -> str:
    lang = str(language or "").strip().lower()
    return {"txt": "text", "plain": "text", "plaintext": "text"}.get(lang, lang)


def html_table_to_rows(raw_html: str) -> list[list[str]]:
    if not raw_html or not raw_html.strip():
        return []
    soup = BeautifulSoup(raw_html, "html.parser")
    table = soup.find("table")
    if table is None:
        return []

    rows: list[list[str]] = []
    pending: dict[tuple[int, int], str] = {}
    for row_idx, tr in enumerate(table.find_all("tr")):
        row: list[str] = []
        col_idx = 0
        for cell in tr.find_all(["th", "td"], recursive=False):
            while (row_idx, col_idx) in pending:
                row.append(pending.pop((row_idx, col_idx)))
                col_idx += 1

            text = html_cell_to_org_text(cell)
            rowspan = safe_positive_int(cell.get("rowspan"), default=1)
            colspan = safe_positive_int(cell.get("colspan"), default=1)
            for delta_col in range(colspan):
                row.append(text if delta_col == 0 else "")
                for delta_row in range(1, rowspan):
                    pending[(row_idx + delta_row, col_idx + delta_col)] = ""
            col_idx += colspan

        while (row_idx, col_idx) in pending:
            row.append(pending.pop((row_idx, col_idx)))
            col_idx += 1
        if row:
            rows.append(row)

    if not rows:
        return []
    width = max(len(row) for row in rows)
    return [row + [""] * (width - len(row)) for row in rows]


def html_cell_to_org_text(cell: Any) -> str:
    for img in cell.find_all("img"):
        src = img.get("src", "")
        img.replace_with(org_file_link(src) if src else "")
    for br in cell.find_all("br"):
        br.replace_with(" / ")
    text = cell.get_text(" ", strip=True)
    text = unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("|", r"\vert{}")


def safe_positive_int(value: Any, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


def render_org_table(rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    width = max(len(row) for row in rows)
    normalized = [row + [""] * (width - len(row)) for row in rows]

    def row_line(row: list[str]) -> str:
        return "| " + " | ".join(row) + " |"

    out = [row_line(normalized[0])]
    if len(normalized) > 1:
        out.append("|" + "+".join(["------"] * width) + "|")
        out.extend(row_line(row) for row in normalized[1:])
    return out


def render_capture_drawer(capture: str, capture_format: str | None = None) -> list[str]:
    capture = str(capture or "").strip()
    if not capture:
        return []
    kind, body = detect_capture_format(capture) if capture_format is None else (capture_format, capture)
    out = [":CAPTURE:"]
    if kind.startswith("src:"):
        lang = kind.split(":", 1)[1] or "text"
        out.append(f"#+begin_src {lang}".rstrip())
        out.extend(body.rstrip("\n").splitlines())
        out.append("#+end_src")
    elif kind == "org":
        out.extend(body.rstrip("\n").splitlines())
    else:
        out.append("#+begin_example")
        out.extend(body.rstrip("\n").splitlines())
        out.append("#+end_example")
    out.append(":END:")
    return out


def detect_capture_format(capture: str) -> tuple[str, str]:
    text = capture.strip()
    fenced = re.fullmatch(r"```([^`\n]*)\n(.*)```", text, flags=re.S)
    if fenced:
        lang = normalize_src_language(fenced.group(1) or "text")
        return f"src:{lang}", fenced.group(2).strip("\n")
    if text.startswith("|"):
        return "org", markdown_table_to_org(text)
    if text.startswith("[[") and text.endswith("]]"):
        return "org", text
    return "example", text


def markdown_table_to_org(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = stripped.strip("|").split("|")
            if cells and all(re.fullmatch(r"\s*:?-{3,}:?\s*", cell) for cell in cells):
                lines.append("|" + "+".join(["------"] * len(cells)) + "|")
                continue
        lines.append(line)
    return "\n".join(lines)
