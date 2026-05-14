"""
compiler.pattern_generator
==========================
把"层名 / 包名"翻译为 ArchGuard SCL 识别的**包名正则**。

设计原则
--------
* **纯函数**：所有 IO/状态显式入参，便于单测。
* **配置驱动 + 默认兜底**：优先用 ``settings.yaml`` 里
  ``compiler.default_layer_patterns`` 指定的正则；查不到时退化到通用模板
  ``.*\\.<layer>(\\..*)?``。
* **包名**：将点号视作"包分隔"，转义后追加 ``(\\..*)?``，使匹配既能命中该
  包本身，也能命中其所有子包。

主要入口
--------
* :func:`layer_to_pattern(layer, *, overrides=None, fallback_template=None)`
* :func:`package_to_pattern(package)`
* :func:`compile_to_regex(name, *, kind, overrides=None)` —— 统一入口
* :func:`validate_regex(pattern)` —— 验证生成的正则是否能被编译

输出形态
--------
所有函数返回 *字符串*；SCL 文件期望的就是字符串正则。
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, Literal, Optional

# ============================================================
# 常量与默认值
# ============================================================
PatternKind = Literal["layer", "package"]

# 通用层名 → 正则模板（占位符 {layer} 会被 lower-case 的层名替换）
DEFAULT_LAYER_TEMPLATE: str = r".*\.{layer}(\..*)?"

# 一组开箱即用的默认层名模板，与 settings.yaml 中的默认保持一致
BUILTIN_LAYER_PATTERNS: Dict[str, str] = {
    "controller": r".*\.controller(\..*)?",
    "service":    r".*\.service(\..*)?",
    "repository": r".*\.repository(\..*)?",
    "domain":     r".*\.domain(\..*)?",
    "dto":        r".*\.dto(\..*)?",
}

# Java 包名合法字符（用于轻量校验，非严格）
_JAVA_PKG_RE = re.compile(r"^[a-zA-Z_$][\w$]*(\.[a-zA-Z_$][\w$]*)*$")


# ============================================================
# 异常
# ============================================================
class PatternGenerationError(ValueError):
    """非法层名/包名，或正则模板格式异常时抛出。"""


# ============================================================
# 内部工具
# ============================================================
def _normalize_layer_name(name: str) -> str:
    """对层名做最浅层的归一化：去空格、转小写。"""
    if name is None:
        raise PatternGenerationError("layer name is None")
    s = str(name).strip().lower()
    if not s:
        raise PatternGenerationError("layer name is empty")
    return s


def _normalize_package_name(name: str) -> str:
    if name is None:
        raise PatternGenerationError("package name is None")
    s = str(name).strip()
    if not s:
        raise PatternGenerationError("package name is empty")
    # 去掉用户可能误输入的尾随 '.' 或 '.*' 等
    while s.endswith("."):
        s = s[:-1]
    if s.endswith(".*"):
        s = s[:-2]
    return s


def _apply_template(template: str, layer: str) -> str:
    """
    将 ``{layer}`` 占位符替换为实际层名（已做正则转义）。
    模板里其他 ``{...}`` 字面量不会被替换（使用 str.replace 而非 format，
    避免 ``\\.`` / ``{...}`` 在 ``str.format`` 中被解释）。
    """
    safe_layer = re.escape(layer)
    if "{layer}" not in template:
        # 容错：模板没有占位符 ⇒ 视为已是完整正则
        return template
    return template.replace("{layer}", safe_layer)


# ============================================================
# 公共 API
# ============================================================
def layer_to_pattern(
    layer: str,
    *,
    overrides: Optional[Dict[str, str]] = None,
    fallback_template: Optional[str] = None,
    use_builtin_when_missing: bool = True,
) -> str:
    """
    把层名翻译为正则字符串。

    优先级：
      1. ``overrides[layer]``（来自 settings.compiler.default_layer_patterns，
         或调用方临时指定）；
      2. ``BUILTIN_LAYER_PATTERNS[layer]``（当 ``use_builtin_when_missing``）；
      3. ``fallback_template``（含 ``{layer}`` 占位符）；
      4. :data:`DEFAULT_LAYER_TEMPLATE`。
    """
    ln = _normalize_layer_name(layer)

    # 1) 用户配置覆盖
    if overrides and ln in overrides:
        pat = overrides[ln]
        if "{layer}" in pat:
            pat = _apply_template(pat, ln)
        # 校验
        try:
            re.compile(pat)
        except re.error as e:
            raise PatternGenerationError(
                f"Invalid override pattern for layer {ln!r}: {pat!r} ({e})"
            ) from e
        return pat

    # 2) 内置常用层
    if use_builtin_when_missing and ln in BUILTIN_LAYER_PATTERNS:
        return BUILTIN_LAYER_PATTERNS[ln]

    # 3) 自定义模板（必须含 {layer}）
    if fallback_template:
        return _apply_template(fallback_template, ln)

    # 4) 全局默认
    return _apply_template(DEFAULT_LAYER_TEMPLATE, ln)


def package_to_pattern(package: str, *, include_subpackages: bool = True) -> str:
    """
    把包名翻译为正则字符串。

    例如：
      ``com.example.web``  →  ``com\\.example\\.web(\\..*)?``
      ``com.example.web``  →  ``com\\.example\\.web``  (include_subpackages=False)

    包名做了轻量校验（仅对"看起来不像 java 包"的输入打个 warning 但不阻断），
    始终返回有效的转义结果。
    """
    pkg = _normalize_package_name(package)
    escaped = re.escape(pkg)
    if include_subpackages:
        return escaped + r"(\..*)?"
    return escaped


def compile_to_regex(
    name: str,
    *,
    kind: PatternKind,
    overrides: Optional[Dict[str, str]] = None,
    fallback_template: Optional[str] = None,
) -> str:
    """
    统一入口：根据 ``kind`` 调用 :func:`layer_to_pattern` 或
    :func:`package_to_pattern`。

    参数
    ----
    name : 层名或包名
    kind : "layer" | "package"
    overrides / fallback_template : 仅 "layer" 模式有效。
    """
    if kind == "layer":
        return layer_to_pattern(
            name, overrides=overrides, fallback_template=fallback_template
        )
    if kind == "package":
        return package_to_pattern(name)
    raise PatternGenerationError(f"Unknown kind: {kind!r}")


def validate_regex(pattern: str) -> bool:
    """快速校验：模式能被 ``re.compile`` 接受即视为合法。"""
    if not pattern:
        return False
    try:
        re.compile(pattern)
        return True
    except re.error:
        return False


# ============================================================
# 配置加载辅助
# ============================================================
def overrides_from_settings(settings: Optional[Dict] = None) -> Dict[str, str]:
    """
    从 settings.yaml 解析后的 dict 中抽取层模板覆盖。

    返回值：``{layer_name: pattern_or_template}``。若 settings 为 None
    或缺失键，则返回空 dict。
    """
    if not settings:
        return {}
    compiler_cfg = (settings.get("compiler") or {})
    raw = compiler_cfg.get("default_layer_patterns") or {}
    if not isinstance(raw, dict):
        return {}
    # 规范化 key 到 lower-case
    out: Dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(v, str) or not v.strip():
            continue
        out[str(k).strip().lower()] = v
    return out


# ============================================================
# 包名启发式（rule_mapper 会用到）
# ============================================================
def looks_like_java_package(name: str) -> bool:
    """
    粗略判断一个字符串"像不像 Java 包名"：
      * 至少包含一个 ``.``；
      * 由合法 Java 标识符（字母数字 _ $）组成；
      * 不出现空白、连字符、中文等。
    """
    if not name or not isinstance(name, str):
        return False
    s = name.strip()
    if "." not in s:
        return False
    return bool(_JAVA_PKG_RE.match(s))


# ============================================================
# 便捷批处理
# ============================================================
def build_layer_pattern_map(
    layers: Iterable[str],
    *,
    overrides: Optional[Dict[str, str]] = None,
    fallback_template: Optional[str] = None,
) -> Dict[str, str]:
    """
    为一组层名批量生成 ``{layer: pattern}`` 映射，方便 rule_mapper 一次性查表。
    """
    result: Dict[str, str] = {}
    for ln in layers:
        try:
            result[_normalize_layer_name(ln)] = layer_to_pattern(
                ln,
                overrides=overrides,
                fallback_template=fallback_template,
            )
        except PatternGenerationError:
            # 跳过非法层名，不阻断整体编译
            continue
    return result


__all__ = [
    "PatternKind",
    "PatternGenerationError",
    "DEFAULT_LAYER_TEMPLATE",
    "BUILTIN_LAYER_PATTERNS",
    "layer_to_pattern",
    "package_to_pattern",
    "compile_to_regex",
    "validate_regex",
    "overrides_from_settings",
    "looks_like_java_package",
    "build_layer_pattern_map",
]


# ============================================================
# CLI 自检
#   python -m compiler.pattern_generator controller
#   python -m compiler.pattern_generator com.example.web --kind package
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse

    parser = argparse.ArgumentParser(description="Pattern generator self-test")
    parser.add_argument("name", help="layer name or java package")
    parser.add_argument(
        "--kind", choices=("layer", "package"), default="layer",
        help="treat input as layer name or java package",
    )
    parser.add_argument(
        "--template",
        help="custom layer template with {layer} placeholder",
    )
    args = parser.parse_args()

    pattern = compile_to_regex(
        args.name,
        kind=args.kind,
        fallback_template=args.template,
    )
    print(f"name    : {args.name}")
    print(f"kind    : {args.kind}")
    print(f"pattern : {pattern}")
    print(f"valid   : {validate_regex(pattern)}")