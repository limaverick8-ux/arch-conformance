"""
extractor.md_parser
===================
解析架构设计 Markdown 文档，抽取与"架构规约"相关的段落。

设计思路
--------
1. 使用 markdown-it-py 把 Markdown 解析为 token 流；
2. 按标题（heading_open / heading_close）切分文档为若干 *Section*；
3. 收集每个 Section 下属的 *list items*（``bullet_list / ordered_list``）
   及其文本内容；
4. 根据配置 ``extractor.rule_section_headings`` 过滤出感兴趣的段落。

输出结构（ParsedDocument）将作为 prompt_builder 的输入：
LLM 既能看到全文（保留上下文），又能拿到聚焦的规则段落原文。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Union

from markdown_it import MarkdownIt
from markdown_it.token import Token


# ============================================================
# 数据结构
# ============================================================
@dataclass
class RuleSection:
    """文档中一个规则相关的小节。"""

    heading: str                     # 标题原文（已去除首尾空白）
    level: int                       # 标题层级（1~6）
    bullets: List[str] = field(default_factory=list)   # 该节下属的所有列表项文本
    raw_text: str = ""               # 该节正文的纯文本拼接（含段落、引用等）

    def is_empty(self) -> bool:
        return not self.bullets and not self.raw_text.strip()


@dataclass
class ParsedDocument:
    """整篇 Markdown 解析后的结果。"""

    source_path: Optional[str] = None
    project_name: Optional[str] = None              # 由 H1 推断
    raw_markdown: str = ""
    sections: List[RuleSection] = field(default_factory=list)  # 仅含命中关键词的 section

    def has_rules(self) -> bool:
        return any(not s.is_empty() for s in self.sections)


# ============================================================
# 标题归一化
# ============================================================
_PUNCT_RE = re.compile(r"[\s\u3000\.\:\：\，\,\;\；\(\)\（\）\[\]\【\】\-_/]+")


def _normalize_heading(text: str) -> str:
    """
    标题归一化：
      * Unicode NFKC 规范化（全角→半角）
      * 去掉空白与常见分隔/标点
      * 转小写
    用于"包含式"匹配，容忍写法差异（如 "层间依赖规则" vs "1. 层间依赖规则:"）。
    """
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).strip().lower()
    s = _PUNCT_RE.sub("", s)
    return s


def _heading_matches(heading: str, keywords: Sequence[str]) -> bool:
    """判断标题是否命中任一关键字（双向包含）。"""
    h = _normalize_heading(heading)
    if not h:
        return False
    for kw in keywords:
        nk = _normalize_heading(kw)
        if not nk:
            continue
        if nk in h or h in nk:
            return True
    return False


# ============================================================
# Markdown 解析核心
# ============================================================
def _md_engine() -> MarkdownIt:
    """构造 MarkdownIt 解析器，启用 CommonMark + 表格 + 列表。"""
    return MarkdownIt("commonmark").enable("table")


def _collect_inline_text(token: Token) -> str:
    """从 inline token 抽取纯文本（递归合并 children）。"""
    if token is None:
        return ""
    if token.type == "inline" and token.children:
        return "".join(_collect_inline_text(c) for c in token.children)
    if token.type in ("text", "code_inline"):
        return token.content or ""
    if token.type == "softbreak":
        return " "
    if token.type == "hardbreak":
        return "\n"
    # 其它行内节点（强调、链接等）：直接取其 content / children
    if token.children:
        return "".join(_collect_inline_text(c) for c in token.children)
    return token.content or ""


def _split_into_sections(tokens: List[Token]) -> List[RuleSection]:
    """
    把 token 流切成若干 RuleSection。
    每遇到 heading_open，就开启新 section；后续内容追加进该 section
    直到下一个 *同级或更高级* 的标题出现。
    """
    sections: List[RuleSection] = []
    current: Optional[RuleSection] = None

    # 用于在 list_item_open / list_item_close 之间累计 bullet 文本
    in_list_item = False
    list_item_buffer: List[str] = []

    i = 0
    n = len(tokens)
    while i < n:
        tk = tokens[i]

        # ---- 标题开启：开启新 section ----
        if tk.type == "heading_open":
            # 关闭旧 section（不需要显式动作，直接重建即可）
            level = int(tk.tag[1])  # h1 -> 1
            # 下一个 token 是 inline，包含标题文本
            heading_text = ""
            if i + 1 < n and tokens[i + 1].type == "inline":
                heading_text = _collect_inline_text(tokens[i + 1]).strip()
            current = RuleSection(heading=heading_text, level=level)
            sections.append(current)
            # 跳过 inline + heading_close
            i += 1
            while i < n and tokens[i].type != "heading_close":
                i += 1
            i += 1  # 跳过 heading_close
            continue

        # ---- 列表项：累计 bullet ----
        if tk.type == "list_item_open":
            in_list_item = True
            list_item_buffer = []
            i += 1
            continue
        if tk.type == "list_item_close":
            text = "".join(list_item_buffer).strip()
            if text and current is not None:
                current.bullets.append(text)
            in_list_item = False
            list_item_buffer = []
            i += 1
            continue

        # ---- 在 list_item 内：收集 inline 文本 ----
        if in_list_item and tk.type == "inline":
            list_item_buffer.append(_collect_inline_text(tk))
            i += 1
            continue

        # ---- 段落 / 引用 等：累加到 raw_text ----
        if tk.type == "inline" and current is not None and not in_list_item:
            current.raw_text += _collect_inline_text(tk) + "\n"

        i += 1

    return sections


# ============================================================
# 文档级解析入口
# ============================================================
def parse_markdown_text(
    text: str,
    *,
    rule_headings: Iterable[str],
    keep_all_sections: bool = False,
    source_path: Optional[str] = None,
) -> ParsedDocument:
    """
    解析 Markdown 文本，返回 ParsedDocument。

    参数
    ----
    text : str
        Markdown 原文。
    rule_headings : Iterable[str]
        关注的规则段落标题关键字（来自 settings.yaml）。
    keep_all_sections : bool
        若为 True，则保留所有 section（即便未命中关键字），便于调试。
    source_path : Optional[str]
        原始文件路径（仅记录到结果中，不参与解析）。
    """
    md = _md_engine()
    tokens = md.parse(text or "")
    all_sections = _split_into_sections(tokens)

    # 推断项目名：取第一个 H1
    project_name: Optional[str] = None
    for s in all_sections:
        if s.level == 1 and s.heading:
            project_name = s.heading
            break

    keywords = list(rule_headings)
    if keep_all_sections:
        picked = all_sections
    else:
        picked = [s for s in all_sections if _heading_matches(s.heading, keywords)]

    # 过滤掉完全空的 section
    picked = [s for s in picked if not s.is_empty()]

    return ParsedDocument(
        source_path=source_path,
        project_name=project_name,
        raw_markdown=text or "",
        sections=picked,
    )


def parse_markdown_file(
    path: Union[str, Path],
    *,
    rule_headings: Iterable[str],
    keep_all_sections: bool = False,
    encoding: str = "utf-8",
) -> ParsedDocument:
    """读取本地 Markdown 文件并解析。"""
    p = Path(path)
    text = p.read_text(encoding=encoding)
    return parse_markdown_text(
        text,
        rule_headings=rule_headings,
        keep_all_sections=keep_all_sections,
        source_path=str(p),
    )


# ============================================================
# 调试 / 检视辅助
# ============================================================
def sections_summary(doc: ParsedDocument) -> str:
    """生成一段可读的概览，便于日志输出 / 排错。"""
    lines: List[str] = []
    lines.append(f"# Parsed: {doc.source_path or '<inline>'}")
    if doc.project_name:
        lines.append(f"Project: {doc.project_name}")
    lines.append(f"Sections matched: {len(doc.sections)}")
    for idx, s in enumerate(doc.sections, 1):
        lines.append(f"  [{idx}] H{s.level} {s.heading!r}  bullets={len(s.bullets)}")
        for b in s.bullets:
            lines.append(f"        - {b}")
        if s.raw_text.strip():
            preview = s.raw_text.strip().splitlines()[0][:80]
            lines.append(f"        (paragraph) {preview}")
    return "\n".join(lines)


__all__ = [
    "RuleSection",
    "ParsedDocument",
    "parse_markdown_text",
    "parse_markdown_file",
    "sections_summary",
]


# ============================================================
# CLI 自检：直接执行此文件以快速验证解析效果
#   python -m extractor.md_parser path/to/doc.md
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import sys

    if len(sys.argv) < 2:
        # 内置自检样例
        sample = (
            "# spring-petclinic 架构设计\n"
            "\n"
            "本系统采用经典三层架构。\n"
            "\n"
            "## 层间依赖规则\n"
            "\n"
            "- controller 层可以调用 service 层。\n"
            "- service 层可以调用 repository 层。\n"
            "- controller 层禁止直接调用 repository 层。\n"
            "\n"
            "## 包隔离规则\n"
            "\n"
            "- com.example.web 包禁止访问 com.example.dao 包。\n"
            "\n"
            "## 其它说明\n"
            "\n"
            "这部分不应被抽取。\n"
        )
        doc = parse_markdown_text(
            sample,
            rule_headings=["层间依赖规则", "包隔离规则"],
        )
        print(sections_summary(doc))
    else:
        doc = parse_markdown_file(
            sys.argv[1],
            rule_headings=["层间依赖规则", "包隔离规则", "依赖约束"],
        )
        print(sections_summary(doc))