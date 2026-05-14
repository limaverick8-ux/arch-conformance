"""
extractor.prompt_builder
========================
把 ParsedDocument + prompts/ 资源 → DeepSeek/OpenAI 兼容的 messages 列表。

输出形态::

    [
      {"role": "system",    "content": <system_prompt>},
      # 可选 few-shot：
      {"role": "user",      "content": <example_input_1>},
      {"role": "assistant", "content": <example_output_1>},
      ...
      # 正式问题：
      {"role": "user",      "content": <task_instruction with {{DOCUMENT}} filled>},
    ]

本模块**不**发起 HTTP 请求，仅做消息编排；HTTP 由 llm_client 负责。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from .md_parser import ParsedDocument, RuleSection

logger = logging.getLogger(__name__)

# ============================================================
# 资源加载（带轻量缓存）
# ============================================================
_DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"

# 缓存键：(resolved_path,) → 读取后的内容
_TEXT_CACHE: Dict[Path, str] = {}
_JSON_CACHE: Dict[Path, Any] = {}


def _read_text(path: Path, *, encoding: str = "utf-8") -> str:
    rp = path.resolve()
    if rp in _TEXT_CACHE:
        return _TEXT_CACHE[rp]
    text = rp.read_text(encoding=encoding)
    _TEXT_CACHE[rp] = text
    return text


def _read_json(path: Path, *, encoding: str = "utf-8") -> Any:
    rp = path.resolve()
    if rp in _JSON_CACHE:
        return _JSON_CACHE[rp]
    data = json.loads(rp.read_text(encoding=encoding))
    _JSON_CACHE[rp] = data
    return data


def clear_prompt_cache() -> None:
    """清空资源缓存（测试 / 热更新场景使用）。"""
    _TEXT_CACHE.clear()
    _JSON_CACHE.clear()


# ============================================================
# 配置容器：所有可调项收敛在此
# ============================================================
@dataclass
class PromptBuilderConfig:
    """
    PromptBuilder 的配置容器。

    字段对应 ``config/deepseek_config.yaml`` 中 ``prompts.*`` 节点，
    上游（extractor.py）从 YAML 反序列化后传入即可。
    """

    prompts_dir: Path = field(default_factory=lambda: _DEFAULT_PROMPTS_DIR)
    system_prompt_file: str = "system_prompt.txt"
    task_instruction_file: str = "task_instruction.txt"
    few_shot_file: str = "few_shot_examples.json"
    document_placeholder: str = "{{DOCUMENT}}"

    # 行为开关
    use_few_shot: bool = True
    # 当指定 names 时，仅注入这些示例；None 表示全部
    few_shot_names: Optional[Sequence[str]] = None
    # 在 user 消息中，是否同时附带"聚焦段落"摘要
    include_focus_sections: bool = True
    # 是否附带完整 markdown 原文（设为 False 可节省 token）
    include_full_markdown: bool = True
    # 文档拼装时的最大字符数（粗略防御超长输入；0 表示不截断）
    max_document_chars: int = 0

    # ---- 便捷工厂 ----
    @classmethod
    def from_yaml_config(
        cls,
        deepseek_cfg: Dict[str, Any],
        *,
        prompts_dir: Optional[Union[str, Path]] = None,
        use_few_shot: bool = True,
        max_document_chars: int = 0,
    ) -> "PromptBuilderConfig":
        """从 deepseek_config.yaml 的 ``prompts`` 节点构造。"""
        p_cfg = (deepseek_cfg or {}).get("prompts", {}) or {}
        base_dir = Path(prompts_dir) if prompts_dir else _DEFAULT_PROMPTS_DIR
        return cls(
            prompts_dir=base_dir,
            system_prompt_file=p_cfg.get("system_prompt_file", "system_prompt.txt"),
            task_instruction_file=p_cfg.get("task_instruction_file", "task_instruction.txt"),
            few_shot_file=p_cfg.get("few_shot_file", "few_shot_examples.json"),
            document_placeholder=p_cfg.get("document_placeholder", "{{DOCUMENT}}"),
            use_few_shot=use_few_shot,
            max_document_chars=max_document_chars,
        )


# ============================================================
# 文档拼装：把 ParsedDocument 序列化为给 LLM 看的文本
# ============================================================
def _format_section(section: RuleSection) -> str:
    """把单个 RuleSection 转回可读 Markdown 形式。"""
    head = "#" * max(1, min(section.level, 6))
    lines = [f"{head} {section.heading}".rstrip()]
    if section.raw_text.strip():
        lines.append("")
        lines.append(section.raw_text.strip())
    for b in section.bullets:
        lines.append(f"- {b}")
    return "\n".join(lines)


def render_document_for_llm(
    doc: ParsedDocument,
    *,
    include_focus_sections: bool = True,
    include_full_markdown: bool = True,
    max_chars: int = 0,
) -> str:
    """
    把 ParsedDocument 拼装为给 LLM 的 ``{{DOCUMENT}}`` 实际内容。

    布局策略：
      1. 顶部展示 "FOCUS SECTIONS"——已被 md_parser 命中的规则段落原文；
      2. 接着展示 "FULL DOCUMENT"——完整 Markdown 原文（用于上下文校验）。
    若两者都禁用，则退回到完整原文。
    """
    parts: List[str] = []

    if include_focus_sections and doc.sections:
        parts.append("FOCUS SECTIONS")
        parts.append("-" * 16)
        for s in doc.sections:
            parts.append(_format_section(s))
            parts.append("")  # 空行分隔

    if include_full_markdown and doc.raw_markdown.strip():
        parts.append("FULL DOCUMENT")
        parts.append("-" * 16)
        parts.append(doc.raw_markdown.rstrip())

    if not parts:
        # 兜底：至少把原文塞进去
        parts.append(doc.raw_markdown or "")

    rendered = "\n".join(parts).strip()

    if max_chars and len(rendered) > max_chars:
        # 截断时保留头部，附加省略提示
        rendered = rendered[: max_chars - 32].rstrip() + "\n\n...[truncated]"
        logger.warning(
            "Document truncated to %d chars before sending to LLM", max_chars
        )

    return rendered


# ============================================================
# few-shot 过滤
# ============================================================
def _select_few_shots(
    raw: Dict[str, Any], names: Optional[Sequence[str]] = None
) -> List[Dict[str, str]]:
    """
    从 few_shot_examples.json 中挑选样例。
    若 names 为 None，则返回全部。
    返回的每项形如 ``{"name": ..., "input": ..., "output": ...}``。
    """
    examples = (raw or {}).get("examples", []) or []
    if names is None:
        return list(examples)
    wanted = set(names)
    picked = [e for e in examples if e.get("name") in wanted]
    missing = wanted - {e.get("name") for e in picked}
    if missing:
        logger.warning("Few-shot example(s) not found: %s", sorted(missing))
    return picked


# ============================================================
# PromptBuilder 主体
# ============================================================
class PromptBuilder:
    """根据 ParsedDocument 构造 OpenAI/DeepSeek 兼容的 messages 列表。"""

    def __init__(self, config: Optional[PromptBuilderConfig] = None):
        self.cfg = config or PromptBuilderConfig()

    # ---- 资源访问 ----
    @property
    def _system_prompt_path(self) -> Path:
        return self.cfg.prompts_dir / self.cfg.system_prompt_file

    @property
    def _task_instruction_path(self) -> Path:
        return self.cfg.prompts_dir / self.cfg.task_instruction_file

    @property
    def _few_shot_path(self) -> Path:
        return self.cfg.prompts_dir / self.cfg.few_shot_file

    def get_system_prompt(self) -> str:
        return _read_text(self._system_prompt_path)

    def get_task_template(self) -> str:
        return _read_text(self._task_instruction_path)

    def get_few_shots(self) -> List[Dict[str, str]]:
        if not self.cfg.use_few_shot:
            return []
        try:
            raw = _read_json(self._few_shot_path)
        except FileNotFoundError:
            logger.warning("Few-shot file not found: %s", self._few_shot_path)
            return []
        return _select_few_shots(raw, self.cfg.few_shot_names)

    # ---- 文档渲染 ----
    def render_document(self, doc: ParsedDocument) -> str:
        return render_document_for_llm(
            doc,
            include_focus_sections=self.cfg.include_focus_sections,
            include_full_markdown=self.cfg.include_full_markdown,
            max_chars=self.cfg.max_document_chars,
        )

    # ---- 主入口 ----
    def build_messages(self, doc: ParsedDocument) -> List[Dict[str, str]]:
        """
        组装 messages 列表。

        步骤：
          1. 系统消息：加载 system_prompt.txt 原样作为 content。
          2. few-shot：把每个示例拆为 (user, assistant) 两条消息。
          3. 正式问题：把渲染后的文档替换 ``{{DOCUMENT}}`` 占位符。
        """
        messages: List[Dict[str, str]] = []

        # 1. system
        messages.append({"role": "system", "content": self.get_system_prompt()})

        # 2. few-shot
        for ex in self.get_few_shots():
            user_msg = ex.get("input", "")
            asst_msg = ex.get("output", "")
            if not user_msg or not asst_msg:
                logger.warning("Skipping incomplete few-shot example: %s", ex.get("name"))
                continue
            messages.append({"role": "user", "content": user_msg})
            messages.append({"role": "assistant", "content": asst_msg})

        # 3. 正式问题
        template = self.get_task_template()
        rendered_doc = self.render_document(doc)
        placeholder = self.cfg.document_placeholder
        if placeholder not in template:
            logger.warning(
                "Placeholder %r not found in task template; appending document at the end.",
                placeholder,
            )
            user_content = template.rstrip() + "\n\nDOCUMENT\n" + rendered_doc
        else:
            user_content = template.replace(placeholder, rendered_doc)

        messages.append({"role": "user", "content": user_content})
        return messages

    # ---- 调试辅助 ----
    def preview(self, doc: ParsedDocument, *, max_chars_per_msg: int = 400) -> str:
        """生成简短预览，便于日志或人工排查 prompt 设计问题。"""
        msgs = self.build_messages(doc)
        lines: List[str] = [f"messages count = {len(msgs)}"]
        for idx, m in enumerate(msgs):
            content = m["content"]
            if len(content) > max_chars_per_msg:
                content = content[:max_chars_per_msg] + "...[+%d chars]" % (
                    len(content) - max_chars_per_msg
                )
            lines.append(f"--- [{idx}] {m['role']} ---")
            lines.append(content)
        return "\n".join(lines)


__all__ = [
    "PromptBuilderConfig",
    "PromptBuilder",
    "render_document_for_llm",
    "clear_prompt_cache",
]


# ============================================================
# CLI 自检
#   python -m extractor.prompt_builder path/to/doc.md
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import sys

    from .md_parser import parse_markdown_file, parse_markdown_text

    rule_headings = ["层间依赖规则", "包隔离规则", "依赖约束"]
    if len(sys.argv) >= 2:
        doc = parse_markdown_file(sys.argv[1], rule_headings=rule_headings)
    else:
        sample = (
            "# spring-petclinic 架构设计\n\n"
            "## 层间依赖规则\n\n"
            "- controller 层可以调用 service 层。\n"
            "- controller 层禁止直接调用 repository 层。\n"
        )
        doc = parse_markdown_text(sample, rule_headings=rule_headings)

    builder = PromptBuilder()
    print(builder.preview(doc))