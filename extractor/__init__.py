"""
extractor
=========
"架构规约提取"包。本 ``__init__`` 仅承担"重新导出（re-export）"职责：
向外提供稳定的公共接口，把内部子模块的拆分细节隐藏在包内。

典型用法
--------
end-to-end::

    from extractor import RuleExtractor

    with RuleExtractor.from_default_config() as ex:
        result = ex.extract_from_file("datasets/docs/project_a.md", save=True)
        print(result.to_summary())

仅做解析（不调用 LLM）::

    from extractor import parse_markdown_file
    doc = parse_markdown_file("docs/foo.md", rule_headings=["层间依赖规则"])

子模块结构
----------
* schema.py         — 数据契约（RuleSet / RuleType / RuleAction）
* md_parser.py      — Markdown → ParsedDocument
* prompt_builder.py — ParsedDocument → messages
* llm_client.py     — DeepSeek HTTP 客户端
* validator.py      — JSON 校验 / 规范化
* extractor.py      — 顶层编排（RuleExtractor / ExtractionResult）
"""

from __future__ import annotations

# ---- schema：数据契约 ----
from .schema import (
    LayerDependencyRule,
    PackageIsolationRule,
    RULES_JSON_SCHEMA,
    RuleAction,
    RuleSet,
    RuleType,
    empty_ruleset,
    make_layer_rule,
    make_package_rule,
)

# ---- md_parser：文档解析 ----
from .md_parser import (
    ParsedDocument,
    RuleSection,
    parse_markdown_file,
    parse_markdown_text,
    sections_summary,
)

# ---- prompt_builder：提示词组装 ----
from .prompt_builder import (
    PromptBuilder,
    PromptBuilderConfig,
    clear_prompt_cache,
    render_document_for_llm,
)

# ---- llm_client：HTTP 客户端 ----
from .llm_client import (
    DeepSeekClient,
    DeepSeekConfig,
    LLMConfigError,
    LLMError,
    LLMHTTPError,
    LLMResponseError,
)

# ---- validator：校验 / 规范化 ----
from .validator import (
    ValidationError,
    ValidationIssue,
    ValidationReport,
    fix_payload,
    postprocess,
    validate_payload,
)

# ---- extractor：顶层编排 ----
from .extractor import (
    ExtractionAttempt,
    ExtractionResult,
    RuleExtractor,
    extract_from_markdown,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    # schema
    "LayerDependencyRule",
    "PackageIsolationRule",
    "RULES_JSON_SCHEMA",
    "RuleAction",
    "RuleSet",
    "RuleType",
    "empty_ruleset",
    "make_layer_rule",
    "make_package_rule",
    # md_parser
    "ParsedDocument",
    "RuleSection",
    "parse_markdown_file",
    "parse_markdown_text",
    "sections_summary",
    # prompt_builder
    "PromptBuilder",
    "PromptBuilderConfig",
    "clear_prompt_cache",
    "render_document_for_llm",
    # llm_client
    "DeepSeekClient",
    "DeepSeekConfig",
    "LLMConfigError",
    "LLMError",
    "LLMHTTPError",
    "LLMResponseError",
    # validator
    "ValidationError",
    "ValidationIssue",
    "ValidationReport",
    "fix_payload",
    "postprocess",
    "validate_payload",
    # extractor
    "ExtractionAttempt",
    "ExtractionResult",
    "RuleExtractor",
    "extract_from_markdown",
]