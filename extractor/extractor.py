"""
extractor.extractor
===================
端到端编排：Markdown → ParsedDocument → messages → LLM → JSON → RuleSet。

层与层的交互：

    parse_markdown_*               (md_parser.py)
        │
        ▼  ParsedDocument
    PromptBuilder.build_messages   (prompt_builder.py)
        │
        ▼  messages (List[Dict])
    DeepSeekClient.chat_for_json   (llm_client.py)
        │
        ▼  raw_dict
    validate_payload(strict=True)  (validator.py)
        │
        ▼  canonical_dict
    RuleSet.from_dict              (schema.py)
        │
        ▼  RuleSet
    ExtractionResult (包装)

重试策略：
* 网络层 / 5xx / 429 重试由 llm_client 内部完成；
* **语义层**重试由本模块完成：当 validator 报错时，把错误反馈拼到 messages
  里再请 LLM 修正，最多 ``extractor.max_retries`` 次（来自 settings.yaml）。
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

import yaml

# FIX #1: removed unused LLMResponseError import.
from .llm_client import (
    DeepSeekClient,
    DeepSeekConfig,
    LLMError,
)
from .md_parser import ParsedDocument, parse_markdown_file, parse_markdown_text
from .prompt_builder import PromptBuilder, PromptBuilderConfig
from .schema import RuleSet
from .validator import (
    ValidationError,
    ValidationReport,
    validate_payload,
)

logger = logging.getLogger(__name__)


# ============================================================
# 默认 settings.yaml 路径
# ============================================================
_DEFAULT_SETTINGS_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "settings.yaml"
)
_DEFAULT_DEEPSEEK_CFG_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "deepseek_config.yaml"
)


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        logger.warning("Config file not found: %s; using empty config.", path)
        return {}
    with path.open("r", encoding="utf-8") as fp:
        return yaml.safe_load(fp) or {}


# ============================================================
# 结果数据结构
# ============================================================
@dataclass
class ExtractionAttempt:
    """单次 LLM 调用 + 校验的尝试记录。"""

    index: int                              # 第几次尝试（1-based）
    raw_response: Optional[Dict[str, Any]] = None
    validation: Optional[ValidationReport] = None
    error: Optional[str] = None             # 异常字符串（若有）
    duration_sec: float = 0.0


@dataclass
class ExtractionResult:
    """端到端提取结果。"""

    rule_set: Optional[RuleSet] = None
    parsed_document: Optional[ParsedDocument] = None
    success: bool = False
    attempts: List[ExtractionAttempt] = field(default_factory=list)
    total_duration_sec: float = 0.0
    output_path: Optional[Path] = None
    error_message: Optional[str] = None     # 失败时的最终错误信息

    @property
    def num_rules(self) -> int:
        return len(self.rule_set.rules) if self.rule_set else 0

    def to_summary(self) -> str:
        lines: List[str] = []
        status = "OK" if self.success else "FAILED"
        lines.append(f"[Extraction] status={status} attempts={len(self.attempts)} "
                     f"duration={self.total_duration_sec:.2f}s rules={self.num_rules}")
        if self.parsed_document and self.parsed_document.source_path:
            lines.append(f"  source: {self.parsed_document.source_path}")
        if self.output_path:
            lines.append(f"  saved : {self.output_path}")
        if self.error_message and not self.success:
            lines.append(f"  error : {self.error_message}")
        for a in self.attempts:
            ok = "✓" if (a.validation and a.validation.ok) else "✗"
            lines.append(f"   #{a.index} {ok} {a.duration_sec:.2f}s "
                         f"err={a.error or '-'}")
            if a.validation and (a.validation.fixed_keys or a.validation.warnings):
                if a.validation.fixed_keys:
                    lines.append(f"      fixed: {len(a.validation.fixed_keys)} field(s)")
                for w in a.validation.warnings:
                    lines.append(f"      warn : {w.path}: {w.message}")
        return "\n".join(lines)


# ============================================================
# 核心类：RuleExtractor
# ============================================================
class RuleExtractor:
    """
    端到端规约提取器。

    用法::

        ex = RuleExtractor.from_default_config()
        result = ex.extract_from_file("datasets/docs/project_a.md", save=True)
        print(result.to_summary())
    """

    def __init__(
        self,
        *,
        settings: Optional[Dict[str, Any]] = None,
        client: Optional[DeepSeekClient] = None,
        prompt_builder: Optional[PromptBuilder] = None,
        deepseek_cfg_dict: Optional[Dict[str, Any]] = None,
    ):
        self.settings: Dict[str, Any] = settings or {}
        self._owns_client = client is None
        self._client = client
        self._prompt_builder = prompt_builder
        self._deepseek_cfg_dict = deepseek_cfg_dict or {}

    # ---- 工厂方法 ----
    @classmethod
    def from_default_config(
        cls,
        *,
        settings_path: Optional[Union[str, Path]] = None,
        deepseek_cfg_path: Optional[Union[str, Path]] = None,
    ) -> "RuleExtractor":
        sp = Path(settings_path) if settings_path else _DEFAULT_SETTINGS_PATH
        dp = Path(deepseek_cfg_path) if deepseek_cfg_path else _DEFAULT_DEEPSEEK_CFG_PATH
        return cls(
            settings=_load_yaml(sp),
            deepseek_cfg_dict=_load_yaml(dp),
        )

    # ---- 惰性资源 ----
    @property
    def client(self) -> DeepSeekClient:
        if self._client is None:
            cfg = DeepSeekConfig.from_file(_DEFAULT_DEEPSEEK_CFG_PATH)
            self._client = DeepSeekClient(cfg)
        return self._client

    @property
    def prompt_builder(self) -> PromptBuilder:
        if self._prompt_builder is None:
            extr_cfg = (self.settings.get("extractor") or {})
            pb_cfg = PromptBuilderConfig.from_yaml_config(
                self._deepseek_cfg_dict,
                use_few_shot=bool(extr_cfg.get("use_few_shot", True)),
            )
            self._prompt_builder = PromptBuilder(pb_cfg)
        return self._prompt_builder

    # ---- settings 便捷读取 ----
    def _max_retries(self) -> int:
        return int(((self.settings.get("extractor") or {}).get("max_retries", 3)))

    def _fail_on_invalid(self) -> bool:
        return bool(((self.settings.get("extractor") or {}).get("fail_on_invalid_json", True)))

    def _rule_headings(self) -> List[str]:
        defaults = ["层间依赖规则", "包隔离规则", "依赖约束"]
        return list((self.settings.get("extractor") or {}).get("rule_section_headings", defaults))

    def _project_root(self) -> Path:
        root = ((self.settings.get("project") or {}).get("root"))
        if root:
            return Path(root)
        # 回退到本文件的祖父目录
        return Path(__file__).resolve().parent.parent

    def _extracted_dir(self) -> Path:
        rel = ((self.settings.get("paths") or {}).get(
            "extracted_json_dir", "outputs/extracted"
        ))
        p = Path(rel)
        return p if p.is_absolute() else (self._project_root() / p)

    # ============================================================
    # 主入口
    # ============================================================
    def extract_from_text(
        self,
        markdown_text: str,
        *,
        project_name_hint: Optional[str] = None,
        source_path: Optional[str] = None,
        save: bool = False,
    ) -> ExtractionResult:
        """对一段 Markdown 文本执行端到端提取。"""
        t_start = time.time()
        result = ExtractionResult()

        # 1) 解析
        doc = parse_markdown_text(
            markdown_text,
            rule_headings=self._rule_headings(),
            source_path=source_path,
        )
        if project_name_hint and not doc.project_name:
            doc.project_name = project_name_hint
        result.parsed_document = doc

        if not doc.raw_markdown.strip():
            result.error_message = "Empty markdown input."
            result.total_duration_sec = time.time() - t_start
            return result

        # 2) 调用 LLM + 校验（含语义层重试）
        messages = self.prompt_builder.build_messages(doc)
        result = self._invoke_with_retries(messages, result)

        # 3) 落盘
        if result.success and save:
            try:
                result.output_path = self._save_result(result)
            except OSError as e:
                logger.warning("Failed to persist extraction result: %s", e)

        result.total_duration_sec = time.time() - t_start
        return result

    def extract_from_file(
        self,
        path: Union[str, Path],
        *,
        save: bool = True,
    ) -> ExtractionResult:
        """对一个本地 Markdown 文件执行端到端提取。"""
        p = Path(path)
        text = p.read_text(encoding="utf-8")
        return self.extract_from_text(
            text,
            source_path=str(p),
            project_name_hint=p.stem,
            save=save,
        )

    # ============================================================
    # 重试编排
    # ============================================================
    def _invoke_with_retries(
        self,
        messages: List[Dict[str, str]],
        result: ExtractionResult,
    ) -> ExtractionResult:
        max_retries = self._max_retries()
        # 共享同一份 messages，每次校验失败会向其后追加修正指令
        working_msgs: List[Dict[str, str]] = list(messages)

        for i in range(1, max_retries + 2):  # 首次 + 至多 max_retries 次重试
            attempt = ExtractionAttempt(index=i)
            t0 = time.time()

            # ---- 1. 调 LLM ----
            try:
                raw = self.client.chat_for_json(working_msgs)
                attempt.raw_response = raw
            except LLMError as e:
                attempt.error = f"LLM error: {e}"
                attempt.duration_sec = time.time() - t0
                result.attempts.append(attempt)
                logger.warning("Attempt %d: LLM error: %s", i, e)
                # 网络/服务异常：无法通过追加 message 修复，直接放弃
                if i > max_retries:
                    result.error_message = str(e)
                    return result
                # 短暂退避后下一轮
                time.sleep(min(2.0 * i, 8.0))
                continue

            # ---- 2. 校验 ----
            try:
                canonical, report = validate_payload(raw, strict=self._fail_on_invalid())
                attempt.validation = report
                # 校验通过 → 构造 RuleSet 收尾
                try:
                    result.rule_set = RuleSet.from_dict(canonical)
                except (KeyError, ValueError) as e:
                    # 极少数情况下 RuleSet.from_dict 仍可能抛错（type 解析）
                    attempt.error = f"RuleSet.from_dict failed: {e}"
                    attempt.duration_sec = time.time() - t0
                    result.attempts.append(attempt)
                    # FIX #2: 当此分支出现在最后一轮时也要 break；否则 for 循环
                    # 还会再走一次 chat_for_json，浪费 token 且永远拿不到结果
                    if i > max_retries:
                        result.error_message = (
                            f"RuleSet.from_dict failed after retries: {e}"
                        )
                        return result
                    self._append_fix_request(working_msgs, raw, [str(e)])
                    continue

                attempt.duration_sec = time.time() - t0
                result.attempts.append(attempt)
                result.success = True
                logger.info(
                    "Extraction succeeded on attempt %d (rules=%d)",
                    i, len(result.rule_set.rules),
                )
                return result

            except ValidationError as ve:
                attempt.validation = ve.report
                attempt.error = str(ve)
                attempt.duration_sec = time.time() - t0
                result.attempts.append(attempt)
                logger.warning(
                    "Attempt %d: validation failed:\n%s",
                    i, ve.report.summary(),
                )
                # 把错误反馈塞回对话，让 LLM 修正后下一轮再试
                err_msgs = [
                    f"{it.path}: {it.message}" + (f" -> {it.suggestion}" if it.suggestion else "")
                    for it in ve.report.errors
                ]
                self._append_fix_request(working_msgs, raw, err_msgs)
                if i > max_retries:
                    result.error_message = (
                        f"Validation failed after {max_retries + 1} attempts: "
                        f"{len(ve.report.errors)} error(s) remain."
                    )
                    return result

        # 理论不可达
        if not result.success and not result.error_message:
            result.error_message = "Unknown failure."
        return result

    @staticmethod
    def _append_fix_request(
        messages: List[Dict[str, str]],
        last_raw: Optional[Dict[str, Any]],
        errors: List[str],
    ) -> None:
        """
        把上一轮 LLM 输出当作 assistant 消息追加，再追加一条 user 修正请求。
        """
        if last_raw is not None:
            messages.append({
                "role": "assistant",
                "content": json.dumps(last_raw, ensure_ascii=False),
            })
        feedback = (
            "Your previous JSON had the following issues:\n"
            + "\n".join(f"- {e}" for e in errors)
            + "\n\nPlease emit a corrected JSON object that strictly conforms to "
              "the schema. Output JSON only, no commentary."
        )
        messages.append({"role": "user", "content": feedback})

    # ============================================================
    # 持久化
    # ============================================================
    def _save_result(self, result: ExtractionResult) -> Path:
        out_dir = self._extracted_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        # 文件名：项目名优先，缺失则使用源文件 stem，再缺失用时间戳
        stem = "extracted"
        if result.rule_set and result.rule_set.project:
            stem = _slug(result.rule_set.project)
        elif result.parsed_document and result.parsed_document.source_path:
            stem = Path(result.parsed_document.source_path).stem
        else:
            stem = f"extracted_{int(time.time())}"

        out_path = out_dir / f"{stem}.json"
        out_path.write_text(
            result.rule_set.to_json(indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Saved RuleSet to %s", out_path)
        return out_path

    # ============================================================
    # 资源释放
    # ============================================================
    def close(self) -> None:
        if self._owns_client and self._client is not None:
            self._client.close()

    def __enter__(self) -> "RuleExtractor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


# ============================================================
# 工具
# ============================================================
def _slug(text: str) -> str:
    """简易 slug：保留字母数字与连字符，其它替换为 '-'。"""
    out = []
    prev_dash = False
    for ch in text.strip():
        if ch.isalnum() or ch in "-_":
            out.append(ch)
            prev_dash = False
        elif ch in " /\\.":
            if not prev_dash:
                out.append("-")
                prev_dash = True
        # 其余字符（中文/标点）直接保留为 '-'
        else:
            if not prev_dash:
                out.append("-")
                prev_dash = True
    s = "".join(out).strip("-_") or "extracted"
    return s[:64]


# ============================================================
# 模块级便捷函数（脚本可直接调用）
# ============================================================
def extract_from_markdown(
    source: Union[str, Path],
    *,
    save: bool = True,
) -> ExtractionResult:
    """
    便捷入口：source 既可以是文件路径，也可以是 Markdown 文本。

    判定规则：当 source 不含换行且对应文件存在时按"文件"处理；否则按"文本"。
    """
    text_mode = True
    if isinstance(source, Path):
        text_mode = False
    elif isinstance(source, str) and "\n" not in source and os.path.exists(source):
        text_mode = False

    with RuleExtractor.from_default_config() as ex:
        if text_mode:
            return ex.extract_from_text(str(source), save=save)
        return ex.extract_from_file(source, save=save)


__all__ = [
    "ExtractionAttempt",
    "ExtractionResult",
    "RuleExtractor",
    "extract_from_markdown",
]