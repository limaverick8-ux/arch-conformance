"""
compiler.json_loader
====================
``compiler`` 阶段的输入门：从文件 / 字符串 / dict 三种来源加载 JSON，统一
经过 ``extractor.validator`` 的校验后，产出可直接交给 ``rule_mapper`` 的
:class:`extractor.schema.RuleSet`。

设计要点
--------
* **校验复用**：直接调 :func:`extractor.validator.validate_payload`，确保
  compiler 与 extractor 共用同一份 schema 与归一化规则。
* **错误友好**：所有失败统一抛 :class:`LoaderError`，附 source（路径或描
  述）与可选 ``ValidationReport``，让上层（CLI / pipeline）能精确报错。
* **批量入口**：:func:`load_all_in_directory` 适合一次性处理 outputs 目录
  下的所有 JSON。
* **宽严两档**：``strict=True``（默认）校验失败立即抛错；``strict=False``
  则返回 best-effort 的 ``RuleSet``，便于离线调试。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Union

from extractor.schema import RuleSet
from extractor.validator import (
    ValidationError,
    ValidationReport,
    validate_payload,
)

logger = logging.getLogger(__name__)


# ============================================================
# 异常 & 结果模型
# ============================================================
class LoaderError(Exception):
    """通用加载/校验失败异常。"""

    def __init__(
        self,
        message: str,
        *,
        source: Optional[str] = None,
        report: Optional[ValidationReport] = None,
    ):
        super().__init__(message)
        self.source = source
        self.report = report


@dataclass
class LoadResult:
    """单文件加载结果：包含 RuleSet、来源描述、校验报告。"""

    rule_set: RuleSet
    source: str                    # 路径或描述（"<dict>"、"<str>" 等）
    report: ValidationReport       # ok=True 表示完全合规；非严格模式下可能含 errors


# ============================================================
# 内部工具
# ============================================================
def _safe_json_loads(text: str, *, source: str) -> Dict[str, Any]:
    try:
        obj = json.loads(text)
    except json.JSONDecodeError as e:
        raise LoaderError(
            f"Invalid JSON: {e.msg} at line {e.lineno} col {e.colno}",
            source=source,
        ) from e
    if not isinstance(obj, dict):
        raise LoaderError(
            f"Top-level JSON must be an object, got {type(obj).__name__}",
            source=source,
        )
    return obj


def _read_text(path: Path, *, encoding: str = "utf-8") -> str:
    try:
        return path.read_text(encoding=encoding)
    except OSError as e:
        raise LoaderError(
            f"Failed to read file: {e}", source=str(path),
        ) from e


# ============================================================
# 三种公共加载入口
# ============================================================
def load_ruleset_from_dict(
    data: Dict[str, Any],
    *,
    source: str = "<dict>",
    strict: bool = True,
) -> LoadResult:
    """
    从 Python dict 加载并校验，返回 LoadResult。

    校验逻辑完全复用 :func:`extractor.validator.validate_payload`：
    * ``strict=True`` 时校验失败抛 :class:`LoaderError`；
    * ``strict=False`` 时返回 best-effort 的结果（RuleSet 可能不完整）。
    """
    try:
        canonical, report = validate_payload(data, strict=strict)
    except ValidationError as ve:
        raise LoaderError(
            f"Validation failed with {len(ve.report.errors)} error(s)",
            source=source,
            report=ve.report,
        ) from ve

    try:
        rs = RuleSet.from_dict(canonical)
    except (KeyError, ValueError) as e:
        # 极少数情况下 RuleSet.from_dict 因未知 type 抛错
        raise LoaderError(
            f"Failed to construct RuleSet: {e}",
            source=source,
            report=report,
        ) from e

    logger.debug(
        "Loaded RuleSet from %s (rules=%d, warnings=%d, fixed=%d)",
        source, len(rs.rules), len(report.warnings), len(report.fixed_keys),
    )
    return LoadResult(rule_set=rs, source=source, report=report)


def load_ruleset_from_str(
    text: str,
    *,
    source: str = "<str>",
    strict: bool = True,
) -> LoadResult:
    """从 JSON 字符串加载。"""
    if text is None or not text.strip():
        raise LoaderError("Empty JSON input.", source=source)
    data = _safe_json_loads(text, source=source)
    return load_ruleset_from_dict(data, source=source, strict=strict)


def load_ruleset_from_file(
    path: Union[str, Path],
    *,
    strict: bool = True,
    encoding: str = "utf-8",
) -> LoadResult:
    """从本地 JSON 文件加载。"""
    p = Path(path)
    if not p.exists():
        raise LoaderError(f"File not found: {p}", source=str(p))
    if p.is_dir():
        raise LoaderError(
            f"Path is a directory, expected a file: {p}",
            source=str(p),
        )
    text = _read_text(p, encoding=encoding)
    return load_ruleset_from_str(text, source=str(p), strict=strict)


# ============================================================
# 批量加载
# ============================================================
def load_all_in_directory(
    directory: Union[str, Path],
    *,
    pattern: str = "*.json",
    strict: bool = True,
    recursive: bool = False,
    skip_on_error: bool = False,
) -> List[LoadResult]:
    """
    扫描目录下的所有 JSON 文件并加载。

    参数
    ----
    directory : 目录路径。
    pattern   : glob 模式，默认 ``*.json``。
    strict    : 是否严格校验。
    recursive : 是否递归子目录。
    skip_on_error : True 时遇到加载/校验失败仅记录 warning 并跳过；
                    False 时直接抛 LoaderError 中断。

    返回
    ----
    LoadResult 列表，按文件名排序。
    """
    d = Path(directory)
    if not d.exists() or not d.is_dir():
        raise LoaderError(f"Directory not found: {d}", source=str(d))

    iterator: Iterable[Path] = (
        d.rglob(pattern) if recursive else d.glob(pattern)
    )
    files = sorted(p for p in iterator if p.is_file())

    results: List[LoadResult] = []
    for fp in files:
        try:
            results.append(load_ruleset_from_file(fp, strict=strict))
        except LoaderError as e:
            if skip_on_error:
                logger.warning("Skipping %s due to load error: %s", fp, e)
                continue
            raise

    logger.info(
        "Loaded %d JSON file(s) from %s (pattern=%s, recursive=%s)",
        len(results), d, pattern, recursive,
    )
    return results


# ============================================================
# 便捷别名（保持模块对外接口简洁）
# ============================================================
def load(
    source: Union[str, Path, Dict[str, Any]],
    *,
    strict: bool = True,
) -> LoadResult:
    """
    多态便捷入口：
      * ``Path`` / 看起来像文件路径的 ``str``  → 文件
      * ``dict``                              → dict
      * 其余 ``str``                          → 视作 JSON 字符串
    """
    if isinstance(source, dict):
        return load_ruleset_from_dict(source, strict=strict)
    if isinstance(source, Path):
        return load_ruleset_from_file(source, strict=strict)
    if isinstance(source, str):
        s = source.strip()
        # 非常轻量的启发式：以 '{' 开头视作 JSON 字符串
        if s.startswith("{"):
            return load_ruleset_from_str(source, strict=strict)
        # 否则按路径处理
        return load_ruleset_from_file(source, strict=strict)
    raise LoaderError(
        f"Unsupported source type: {type(source).__name__}",
        source=str(type(source).__name__),
    )


__all__ = [
    "LoaderError",
    "LoadResult",
    "load",
    "load_ruleset_from_dict",
    "load_ruleset_from_file",
    "load_ruleset_from_str",
    "load_all_in_directory",
]


# ============================================================
# CLI 自检
#   python -m compiler.json_loader path/to/rules.json
#   python -m compiler.json_loader outputs/extracted --dir
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse

    logging.basicConfig(
        level="INFO",
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    parser = argparse.ArgumentParser(description="JSON RuleSet loader self-test")
    parser.add_argument("path", help="path to JSON file or directory")
    parser.add_argument("--dir", action="store_true", help="load all *.json in directory")
    parser.add_argument("--recursive", action="store_true")
    parser.add_argument("--lenient", action="store_true", help="strict=False")
    args = parser.parse_args()

    if args.dir:
        rs_list = load_all_in_directory(
            args.path,
            recursive=args.recursive,
            strict=not args.lenient,
            skip_on_error=True,
        )
        for r in rs_list:
            print(f"- {r.source}: rules={len(r.rule_set.rules)} ok={r.report.ok}")
    else:
        r = load(args.path, strict=not args.lenient)
        print(f"source : {r.source}")
        print(f"rules  : {len(r.rule_set.rules)}")
        print(f"project: {r.rule_set.project}")
        print(f"layers : {r.rule_set.layers}")
        print("--- report ---")
        print(r.report.summary())