"""
tests.test_prompt_builder
=========================
``extractor.prompt_builder`` 单元测试。

测试覆盖：
* messages 列表结构：system → few-shot (user/assistant pairs) → final user
* {{DOCUMENT}} 占位符替换 + 缺失占位符 fallback
* use_few_shot=False 关闭 few-shot
* few_shot_names 过滤指定示例
* render_document_for_llm：FOCUS / FULL DOCUMENT 段落
* 文档截断 max_document_chars
* 资源缓存（同一文件不会重复读盘）
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from extractor.md_parser import ParsedDocument, parse_markdown_text  # noqa: E402
from extractor.prompt_builder import (  # noqa: E402
    PromptBuilder,
    PromptBuilderConfig,
    clear_prompt_cache,
    render_document_for_llm,
)


HEADINGS = ["层间依赖规则", "包隔离规则"]


# ============================================================
# 共用 fixture：临时 prompts 目录
# ============================================================
@pytest.fixture
def prompts_dir(tmp_path: Path) -> Path:
    d = tmp_path / "prompts"
    d.mkdir()
    (d / "system_prompt.txt").write_text(
        "SYSTEM PROMPT\nReturn JSON only.", encoding="utf-8",
    )
    (d / "task_instruction.txt").write_text(
        "TASK\nDOCUMENT:\n{{DOCUMENT}}\nEND", encoding="utf-8",
    )
    (d / "few_shot_examples.json").write_text(json.dumps({
        "examples": [
            {
                "name": "ex1",
                "input": "## 层间依赖规则\n- a 可以 b\n",
                "output": '{"schema_version":"0.1","rules":[]}',
            },
            {
                "name": "ex2",
                "input": "## 包隔离规则\n- com.a 不能 com.b\n",
                "output": '{"schema_version":"0.1","rules":[]}',
            },
        ],
    }), encoding="utf-8")
    yield d
    # 测试结束清缓存，避免影响下一个测试
    clear_prompt_cache()


@pytest.fixture
def cfg(prompts_dir: Path) -> PromptBuilderConfig:
    return PromptBuilderConfig(prompts_dir=prompts_dir)


@pytest.fixture
def sample_doc() -> ParsedDocument:
    text = (
        "# demo\n\n"
        "## 层间依赖规则\n\n"
        "- controller 可以 service\n"
    )
    return parse_markdown_text(text, rule_headings=HEADINGS)


# ============================================================
# 1. 消息结构
# ============================================================
class TestMessagesStructure:
    def test_message_order(self, cfg, sample_doc):
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        # 期望：[system, user(ex1), assistant(ex1), user(ex2), assistant(ex2), user(task)]
        assert msgs[0]["role"] == "system"
        assert msgs[-1]["role"] == "user"

        # 中间一定是若干个 user/assistant 交替（few-shot）
        roles = [m["role"] for m in msgs[1:-1]]
        for i in range(0, len(roles), 2):
            assert roles[i] == "user"
            assert roles[i + 1] == "assistant"

    def test_system_prompt_content(self, cfg, sample_doc):
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        assert "SYSTEM PROMPT" in msgs[0]["content"]
        assert "Return JSON only" in msgs[0]["content"]

    def test_count_with_few_shot(self, cfg, sample_doc):
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        # 1 system + 2 few-shot × 2 + 1 final user = 6
        assert len(msgs) == 6


# ============================================================
# 2. 占位符替换
# ============================================================
class TestPlaceholderHandling:
    def test_placeholder_substituted(self, cfg, sample_doc):
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        final = msgs[-1]["content"]
        # 渲染后的文档（应包含原始 bullet 内容）
        assert "controller 可以 service" in final
        # 占位符应被消除
        assert "{{DOCUMENT}}" not in final

    def test_missing_placeholder_fallback(
        self, prompts_dir: Path, sample_doc: ParsedDocument,
    ):
        # 移除占位符
        (prompts_dir / "task_instruction.txt").write_text(
            "TASK without placeholder", encoding="utf-8",
        )
        clear_prompt_cache()
        cfg = PromptBuilderConfig(prompts_dir=prompts_dir)
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        final = msgs[-1]["content"]
        # fallback：在末尾追加文档
        assert "TASK without placeholder" in final
        assert "controller 可以 service" in final


# ============================================================
# 3. few-shot 开关与过滤
# ============================================================
class TestFewShot:
    def test_disable_few_shot(self, prompts_dir: Path, sample_doc):
        cfg = PromptBuilderConfig(prompts_dir=prompts_dir, use_few_shot=False)
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        # 关闭后只剩 system + user
        assert len(msgs) == 2
        assert msgs[0]["role"] == "system"
        assert msgs[1]["role"] == "user"

    def test_few_shot_names_filter(self, prompts_dir, sample_doc):
        cfg = PromptBuilderConfig(
            prompts_dir=prompts_dir, few_shot_names=["ex2"],
        )
        msgs = PromptBuilder(cfg).build_messages(sample_doc)
        # 仅 1 个示例 → 1 system + 2 few-shot + 1 final = 4
        assert len(msgs) == 4
        # 注入的 example 应来自 ex2
        assert "com.a 不能 com.b" in msgs[1]["content"]

    def test_few_shot_names_missing_logged(
        self, prompts_dir, sample_doc, caplog,
    ):
        cfg = PromptBuilderConfig(
            prompts_dir=prompts_dir, few_shot_names=["does_not_exist"],
        )
        with caplog.at_level("WARNING"):
            msgs = PromptBuilder(cfg).build_messages(sample_doc)
        # 没有任何 example 入注
        assert len(msgs) == 2
        assert any("not found" in r.message for r in caplog.records)


# ============================================================
# 4. render_document_for_llm
# ============================================================
class TestRenderDocument:
    def test_includes_focus_and_full(self, sample_doc):
        rendered = render_document_for_llm(
            sample_doc,
            include_focus_sections=True,
            include_full_markdown=True,
        )
        assert "FOCUS SECTIONS" in rendered
        assert "FULL DOCUMENT" in rendered
        assert "controller 可以 service" in rendered

    def test_only_focus(self, sample_doc):
        rendered = render_document_for_llm(
            sample_doc,
            include_focus_sections=True,
            include_full_markdown=False,
        )
        assert "FOCUS SECTIONS" in rendered
        assert "FULL DOCUMENT" not in rendered

    def test_only_full(self, sample_doc):
        rendered = render_document_for_llm(
            sample_doc,
            include_focus_sections=False,
            include_full_markdown=True,
        )
        assert "FOCUS SECTIONS" not in rendered
        assert "FULL DOCUMENT" in rendered

    def test_truncation(self, sample_doc):
        rendered = render_document_for_llm(
            sample_doc, max_chars=80,
        )
        # 截断标记必须出现
        assert "[truncated]" in rendered
        # 长度受限（允许 [truncated] 字面追加，留 5 字节宽限）
        assert len(rendered) <= 80 + 5


# ============================================================
# 5. 资源缓存
# ============================================================
class TestResourceCache:
    def test_same_file_read_once(self, cfg, sample_doc, monkeypatch):
        # 首次构造会读取 system / task / few-shot 三份文件
        PromptBuilder(cfg).build_messages(sample_doc)

        # 之后给 Path.read_text 打桩；若再读则抛错
        original = Path.read_text

        def panic(self, *a, **k):  # noqa: ANN001
            raise AssertionError(
                f"unexpected disk read: {self}"
            )

        monkeypatch.setattr(Path, "read_text", panic)
        # 再次构造不该再触发读盘（命中缓存）
        try:
            PromptBuilder(cfg).build_messages(sample_doc)
        finally:
            monkeypatch.setattr(Path, "read_text", original)


# ============================================================
# 6. PromptBuilder.preview 不抛错
# ============================================================
def test_preview_renders(cfg, sample_doc):
    out = PromptBuilder(cfg).preview(sample_doc, max_chars_per_msg=80)
    assert "messages count" in out
    assert "system" in out