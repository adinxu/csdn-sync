"""Lossy HTML -> Markdown converter tuned for old CSDN rich-text articles."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP_TAGS = {"script", "style", "head", "noscript", "iframe"}
GENERIC_LANG_TOKENS = {"hljs", "prettyprint", "prettyprinted", "code", "sourcecode", "line-numbers", "linenums", "language"}


@dataclass
class Node:
    tag: str | None = None  # None => text
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["Node"] = field(default_factory=list)
    text: str = ""

    @property
    def classes(self) -> list[str]:
        return (self.attrs.get("class") or "").split()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node(tag="root")
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag=tag.lower(), attrs={k.lower(): (v or "") for k, v in attrs})
        self.stack[-1].children.append(node)
        if node.tag not in VOID_TAGS:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag=tag.lower(), attrs={k.lower(): (v or "") for k, v in attrs})
        self.stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        if data:
            self.stack[-1].children.append(Node(tag=None, text=data))


def _raw_text(node: Node) -> str:
    if node.tag is None:
        return node.text
    if node.tag == "br":
        return "\n"
    if node.tag in SKIP_TAGS:
        return ""
    return "".join(_raw_text(c) for c in node.children)


def _detect_lang(node: Node) -> str:
    cand = []
    for token in node.classes:
        t = token.lower()
        if not t or t in GENERIC_LANG_TOKENS:
            continue
        if t.startswith("language-"):
            t = t[len("language-"):]
        if t in GENERIC_LANG_TOKENS or not re.fullmatch(r"[a-z0-9#+_.-]{1,20}", t):
            continue
        cand.append(t)
    if cand:
        return cand[0]
    name = (node.attrs.get("name") or "").strip().lower()
    if name == "code":
        return ""
    if re.fullmatch(r"[a-z0-9#+_.-]{1,20}", name):
        return name
    return ""


def _render_children(node: Node, ctx: dict[str, Any]) -> str:
    return "".join(_render(c, ctx) for c in node.children)


def _render_table(node: Node) -> str:
    rows: list[list[str]] = []

    def walk(n: Node) -> None:
        if n.tag == "tr":
            cells: list[str] = []
            for c in n.children:
                if c.tag in ("td", "th"):
                    txt = _render_children(c, {"in_pre": False, "list_depth": 0})
                    txt = re.sub(r"\s+", " ", txt).strip().replace("|", "\\|")
                    cells.append(txt)
            if cells:
                rows.append(cells)
            return
        for c in n.children:
            walk(c)

    walk(node)
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for r in rows[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n\n" + "\n".join(lines) + "\n\n"


def _render(node: Node, ctx: dict[str, Any]) -> str:
    if node.tag is None:
        text = node.text.replace("\xa0", " ")
        if ctx.get("in_pre"):
            return text
        text = re.sub(r"\s+", " ", text)
        return text

    tag = node.tag
    if tag in SKIP_TAGS:
        return ""
    if tag == "div" and "toc" in [c.lower() for c in node.classes]:
        return ""
    if tag == "br":
        return "  \n"
    if tag == "hr":
        return "\n\n---\n\n"
    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        inner = _render_children(node, ctx).strip()
        if not inner:
            return ""
        return "\n\n" + "#" * int(tag[1]) + " " + inner + "\n\n"
    if tag == "p":
        inner = _render_children(node, ctx).strip()
        return "\n\n" + inner + "\n\n" if inner else ""
    if tag in ("div", "section", "article", "header", "footer", "figure", "figcaption", "center"):
        inner = _render_children(node, ctx)
        if tag in ("div", "section", "article") and "\n" not in inner:
            return "\n\n" + inner.strip() + "\n\n"
        return inner
    if tag in ("strong", "b"):
        inner = _render_children(node, ctx)
        return f"**{inner}**" if inner.strip() else inner
    if tag in ("em", "i"):
        inner = _render_children(node, ctx)
        return f"*{inner}*" if inner.strip() else inner
    if tag in ("del", "s", "strike"):
        inner = _render_children(node, ctx)
        return f"~~{inner}~~" if inner.strip() else inner
    if tag == "code":
        if ctx.get("in_pre"):
            return _render_children(node, ctx)
        txt = _raw_text(node)
        if "`" in txt:
            return "`` " + txt + " ``"
        return "`" + txt + "`"
    if tag == "pre":
        code = _raw_text(node)
        code = code.replace("\xa0", " ").replace("\r\n", "\n").replace("\r", "\n")
        code = code.strip("\n")
        lang = _detect_lang(node)
        fence = "```"
        while fence in code:
            fence += "`"
        return f"\n\n{fence}{lang}\n{code}\n{fence}\n\n"
    if tag == "a":
        inner = _render_children(node, ctx).strip()
        href = node.attrs.get("href", "").strip()
        if not href or href.startswith("javascript:"):
            return inner
        if not inner:
            return ""
        return f"[{inner}]({href})"
    if tag == "img":
        src = node.attrs.get("src", "").strip()
        alt = node.attrs.get("alt", "").strip().replace("]", "\\]")
        if not src:
            return ""
        return f"![{alt}]({src})"
    if tag in ("ul", "ol"):
        depth = ctx.get("list_depth", 0)
        lines: list[str] = []
        idx = 0
        for child in node.children:
            if child.tag != "li":
                # tolerate stray content
                txt = _render(child, {**ctx, "list_depth": depth + 1}).strip()
                if txt:
                    lines.append("  " * depth + txt)
                continue
            idx += 1
            marker = f"{idx}. " if tag == "ol" else "- "
            # separate nested lists from inline content
            inline_parts: list[str] = []
            nested: list[str] = []
            for c in child.children:
                if c.tag in ("ul", "ol"):
                    nested.append(_render(c, {**ctx, "list_depth": depth + 1}))
                else:
                    inline_parts.append(_render(c, ctx))
            inline = "".join(inline_parts).strip()
            # remove hard-break artifacts
            inline = inline.replace("  \n", " ").strip()
            lines.append("  " * depth + marker + inline)
            for n in nested:
                lines.append(n.strip("\n"))
        return "\n\n" + "\n".join(l for l in lines if l.strip()) + "\n\n"
    if tag == "blockquote":
        inner = _render_children(node, ctx).strip()
        if not inner:
            return ""
        quoted = "\n".join("> " + line if line.strip() else ">" for line in inner.split("\n"))
        return "\n\n" + quoted + "\n\n"
    if tag == "table":
        return _render_table(node)
    if tag in ("thead", "tbody", "tfoot", "tr", "td", "th"):
        # outside table context; just render children
        return _render_children(node, ctx)
    # default: inline container
    return _render_children(node, ctx)


def html_to_markdown(html_text: str) -> str:
    if not html_text:
        return ""
    builder = _TreeBuilder()
    builder.feed(html_text)
    builder.close()
    md = _render(builder.root, {"in_pre": False, "list_depth": 0})
    md = md.replace("\xa0", " ")
    # keep hard breaks (two trailing spaces) but trim others
    lines = []
    for line in md.split("\n"):
        if not line.strip():
            lines.append("")
        elif line.endswith("  "):
            lines.append(line)
        else:
            lines.append(line.rstrip())
    md = "\n".join(lines)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip("\n") + ("\n" if md.strip() else "")
