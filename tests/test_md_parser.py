"""
tests.test_md_parser
====================
Markdown 解析层的单元测试。

测试覆盖：
* 项目名（H1）识别
* 段落按 ``rule_section_headings`` 过滤
* 标题归一化：容忍编号 / 中英文标点 / 全角字符
* bullets 与 paragraph 混合
* keep_all_sections 调试模式
* parse_markdown_file 文件入口
* 空文档 / 无规则文档边界
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 让 tests 包可在 `pytest` 默认配置下解析仓库根目录
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from extractor.md_parser import (  # noqa: E402
    ParsedDocument,
    RuleSection,
    parse_markdown_file,
    parse_markdown_text,
    sections_summary,
)


HEADINGS = ["层间依赖规则", "包隔离规则", "依赖约束"]


# ============================================================
# 1. 基础解析：H1 + 命中段落
# ============================================================
class TestBasicParsing:
    def test_h1_is_project_name(self):
        text = "# spring-petclinic\n\n## 层间依赖规则\n\n- a 可以 b\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert doc.project_name == "spring-petclinic"

    def test_only_matched_sections_kept(self):
        text = (
            "# demo\n\n"
            "## 部署说明\n\n- 用 docker 部署\n\n"
            "## 层间依赖规则\n\n- controller 可以 service\n"
        )
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        # 只有 "层间依赖规则" 段落被保留
        assert len(doc.sections) == 1
        assert doc.sections[0].heading == "层间依赖规则"
        assert doc.sections[0].bullets == ["controller 可以 service"]

    def test_multi_sections(self):
        text = (
            "# proj\n\n"
            "## 层间依赖规则\n\n- a 可以 b\n- a 禁止 c\n\n"
            "## 包隔离规则\n\n- com.x 不能访问 com.y\n"
        )
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert len(doc.sections) == 2
        layer, pkg = doc.sections[0], doc.sections[1]
        assert layer.heading == "层间依赖规则"
        assert layer.bullets == ["a 可以 b", "a 禁止 c"]
        assert pkg.bullets == ["com.x 不能访问 com.y"]

    def test_has_rules_flag(self):
        empty = parse_markdown_text("# only-h1\n", rule_headings=HEADINGS)
        assert empty.has_rules() is False

        full = parse_markdown_text(
            "## 层间依赖规则\n\n- a 可以 b\n", rule_headings=HEADINGS,
        )
        assert full.has_rules() is True


# ============================================================
# 2. 标题归一化
# ============================================================
class TestHeadingNormalization:
    @pytest.mark.parametrize(
        "heading",
        [
            "层间依赖规则",
            "1. 层间依赖规则",
            "层间依赖规则:",
            "层间依赖规则（v2）",
            "  层间依赖规则  ",
            "层间依赖 规则",          # 标点剥离后包含关键字
            "Layer-Dependency Rules", # 不命中：未在 HEADINGS 中
        ],
    )
    def test_heading_variants_matched(self, heading):
        text = f"## {heading}\n\n- controller 可以 service\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        if "Layer-Dependency" in heading:
            assert len(doc.sections) == 0
        else:
            assert len(doc.sections) == 1, f"failed for heading={heading!r}"
            assert doc.sections[0].bullets == ["controller 可以 service"]

    def test_unrelated_heading_dropped(self):
        text = "## 完全无关的小节\n\n- 不抓取\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert doc.sections == []


# ============================================================
# 3. bullets / paragraph 混合
# ============================================================
class TestContentExtraction:
    def test_paragraph_in_raw_text(self):
        text = (
            "## 层间依赖规则\n\n"
            "本节描述了允许的层间调用。\n\n"
            "- a 可以 b\n"
        )
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        sec = doc.sections[0]
        assert "本节描述" in sec.raw_text
        assert sec.bullets == ["a 可以 b"]

    def test_ordered_list_bullets(self):
        text = (
            "## 层间依赖规则\n\n"
            "1. a 可以 b\n"
            "2. a 禁止 c\n"
        )
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        sec = doc.sections[0]
        assert sec.bullets == ["a 可以 b", "a 禁止 c"]

    def test_inline_emphasis_preserved_as_plain_text(self):
        text = "## 层间依赖规则\n\n- **a** 可以 *b*\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert doc.sections[0].bullets == ["a 可以 b"]


# ============================================================
# 4. keep_all_sections 调试模式
# ============================================================
class TestKeepAllSections:
    def test_keeps_unmatched_sections(self):
        text = (
            "## 层间依赖规则\n\n- a 可以 b\n\n"
            "## 其他说明\n\n- 与架构无关\n"
        )
        doc = parse_markdown_text(
            text, rule_headings=HEADINGS, keep_all_sections=True,
        )
        # 两个 section 都被保留
        headings = [s.heading for s in doc.sections]
        assert "层间依赖规则" in headings
        assert "其他说明" in headings


# ============================================================
# 5. 文件入口
# ============================================================
class TestFileEntry:
    def test_parse_markdown_file(self, tmp_path: Path):
        md = tmp_path / "demo.md"
        md.write_text(
            "# proj\n\n## 层间依赖规则\n\n- a 可以 b\n",
            encoding="utf-8",
        )
        doc = parse_markdown_file(md, rule_headings=HEADINGS)
        assert isinstance(doc, ParsedDocument)
        assert doc.source_path == str(md)
        assert doc.project_name == "proj"
        assert len(doc.sections) == 1


# ============================================================
# 6. 边界情形
# ============================================================
class TestEdgeCases:
    def test_empty_input(self):
        doc = parse_markdown_text("", rule_headings=HEADINGS)
        assert isinstance(doc, ParsedDocument)
        assert doc.project_name is None
        assert doc.sections == []
        assert doc.has_rules() is False

    def test_no_h1_falls_back(self):
        text = "## 层间依赖规则\n\n- a 可以 b\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert doc.project_name is None  # 无 H1
        assert len(doc.sections) == 1

    def test_section_with_empty_bullets_filtered_out(self):
        # 标题命中但完全没有内容 → is_empty → 被过滤
        text = "## 层间依赖规则\n\n"
        doc = parse_markdown_text(text, rule_headings=HEADINGS)
        assert doc.sections == []


# ============================================================
# 7. sections_summary 不抛错
# ============================================================
def test_sections_summary_renders():
    text = "## 层间依赖规则\n\n- a 可以 b\n"
    doc = parse_markdown_text(
        text, rule_headings=HEADINGS, source_path="<demo>",
    )
    out = sections_summary(doc)
    assert "Sections matched: 1" in out
    assert "层间依赖规则" in out
    assert "a 可以 b" in out