"""
extractor.validator
===================
校验并规范化 LLM 输出的"架构规约 JSON"。

流水线：
    raw_dict (来自 llm_client.chat_for_json)
        │
        ▼  fix_payload      —— 无损补全（schema_version、action 规范化、层名映射）
        ▼  jsonschema 校验  —— 严格遵循 RULES_JSON_SCHEMA
        ▼  postprocess      —— 去重、layers 自动补全
        ▼
    canonical_dict (可直接 RuleSet.from_dict)

设计要点：
* 不抛"未校验通过就闷头修"的策略：先尝试温和修复，再交给 jsonschema 给出
  权威判定；这样既容忍 LLM 的小瑕疵，又保证最终结果严格合规。
* 校验失败时返回结构化 ``ValidationReport``，含错误路径、原值、建议，便于
  上层（extractor.py）打印日志或决定是否重试 LLM。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import jsonschema
from jsonschema import Draft7Validator

from .schema import RULES_JSON_SCHEMA, RuleAction, RuleType

logger = logging.getLogger(__name__)


# ============================================================
# 异常 & 报告结构
# ============================================================
class ValidationError(Exception):
    """规约 JSON 校验失败时抛出。携带 ValidationReport 便于上层定位。"""

    def __init__(self, message: str, report: "ValidationReport"):
        super().__init__(message)
        self.report = report


@dataclass
class ValidationIssue:
    """单条校验错误。"""

    path: str           # JSON Path，如 ``$.rules[2].caller``
    message: str        # 描述
    value: Any = None   # 触发错误的原值
    suggestion: Optional[str] = None  # 修复建议


@dataclass
class ValidationReport:
    """校验报告（既可用于成功也用于失败）。"""

    ok: bool
    errors: List[ValidationIssue] = field(default_factory=list)
    warnings: List[ValidationIssue] = field(default_factory=list)
    fixed_keys: List[str] = field(default_factory=list)  # 哪些字段被自动修复过

    def add_error(self, issue: ValidationIssue) -> None:
        self.errors.append(issue)
        self.ok = False

    def add_warning(self, issue: ValidationIssue) -> None:
        self.warnings.append(issue)

    def summary(self) -> str:
        lines: List[str] = [f"validation ok={self.ok}"]
        if self.fixed_keys:
            lines.append(f"  auto-fixed: {', '.join(self.fixed_keys)}")
        for e in self.errors:
            extra = f"  (got: {e.value!r})" if e.value is not None else ""
            tip = f" -- {e.suggestion}" if e.suggestion else ""
            lines.append(f"  [ERROR] {e.path}: {e.message}{extra}{tip}")
        for w in self.warnings:
            lines.append(f"  [WARN]  {w.path}: {w.message}")
        return "\n".join(lines)


# ============================================================
# 内部工具
# ============================================================
# 中文/中英混合层名 → canonical
_LAYER_ALIASES: Dict[str, str] = {
    "控制器": "controller",
    "控制层": "controller",
    "controller层": "controller",
    "controllers": "controller",
    "服务": "service",
    "服务层": "service",
    "services": "service",
    "仓储": "repository",
    "仓储层": "repository",
    "数据访问": "repository",
    "数据访问层": "repository",
    "dao": "repository",
    "repositories": "repository",
    "领域": "domain",
    "领域层": "domain",
    "models": "domain",
    "model": "domain",
    "dtos": "dto",
    "vo": "dto",
}


def _canon_layer(name: Any) -> str:
    """层名规范化：去空格、去尾随"层"字、小写、查别名表。"""
    if name is None:
        return ""
    s = str(name).strip().lower()
    if not s:
        return ""
    # 别名直接匹配（小写）
    if s in _LAYER_ALIASES:
        return _LAYER_ALIASES[s]
    # 尾随"层"字（如 "controller层"）—— 上面表已含 "controller层"，
    # 此处兜底处理任意未列出的 "xxx层"
    if s.endswith("层") and len(s) > 1:
        trimmed = s[:-1].strip()
        return _LAYER_ALIASES.get(trimmed, trimmed)
    return s


def _strip_trailing_punct(text: str) -> str:
    """去除句末的中英文句号/句点/逗号等装饰。"""
    return text.rstrip("。.,，；;：: ").strip()


def _path_of(error: jsonschema.ValidationError) -> str:
    """把 jsonschema 的 absolute_path 转为可读的 $.a.b[0] 形式。

    FIX #3: 修正 ``parts[-1] += "[%d]"`` 在仅有根 "$" 时把方括号粘到 "$"
    上的问题；改为显式构造段列表后再用 "." join。
    """
    segments: List[str] = []
    for p in error.absolute_path:
        if isinstance(p, int):
            # 索引：附加到上一段；若没有上一段，则视作根的索引（罕见）
            if segments:
                segments[-1] = f"{segments[-1]}[{p}]"
            else:
                segments.append(f"[{p}]")
        else:
            segments.append(str(p))
    return "$" + ("." + ".".join(segments) if segments else "")


# ============================================================
# 步骤 1：温和修复
# ============================================================
def fix_payload(raw: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """
    对 LLM 输出做无损修复。

    返回 (修复后的 dict, 被修复字段路径列表)。
    本函数 *不会* 引入新规则，也不会丢弃看不懂的字段（看不懂的字段会被原样
    保留，由后续 jsonschema 抛错，从而给上层重试 LLM 的机会）。
    """
    if not isinstance(raw, dict):
        raise ValidationError(
            "Top-level payload is not a JSON object.",
            ValidationReport(
                ok=False,
                errors=[
                    ValidationIssue(
                        path="$",
                        message="expected JSON object",
                        value=type(raw).__name__,
                        suggestion="Ensure LLM emits a single top-level object.",
                    )
                ],
            ),
        )

    fixed: Dict[str, Any] = dict(raw)  # 浅拷贝，避免污染原对象
    fixed_keys: List[str] = []

    # --- schema_version ---
    if "schema_version" not in fixed or not fixed.get("schema_version"):
        fixed["schema_version"] = "0.1"
        fixed_keys.append("$.schema_version")

    # --- project ---
    if "project" in fixed and fixed["project"] is not None:
        if not isinstance(fixed["project"], str):
            fixed["project"] = str(fixed["project"])
            fixed_keys.append("$.project")

    # --- layers ---
    layers = fixed.get("layers")
    if layers is None:
        fixed["layers"] = []
        fixed_keys.append("$.layers")
    elif isinstance(layers, list):
        new_layers: List[str] = []
        seen: set = set()
        for i, ln in enumerate(layers):
            cl = _canon_layer(ln)
            if not cl:
                continue
            if cl in seen:
                fixed_keys.append(f"$.layers[{i}](dup)")
                continue
            seen.add(cl)
            new_layers.append(cl)
            if cl != str(ln).strip().lower():
                fixed_keys.append(f"$.layers[{i}]")
        fixed["layers"] = new_layers

    # --- rules ---
    rules = fixed.get("rules")
    if rules is None:
        fixed["rules"] = []
        fixed_keys.append("$.rules")
    elif isinstance(rules, list):
        fixed["rules"] = [
            _fix_rule(r, idx, fixed_keys) for idx, r in enumerate(rules)
        ]

    return fixed, fixed_keys


def _fix_rule(rule: Any, idx: int, fixed_keys: List[str]) -> Any:
    """逐条规则修复（仅对 dict 生效；非 dict 原样返回，让 schema 抛错）。"""
    if not isinstance(rule, dict):
        return rule

    r = dict(rule)
    base = f"$.rules[{idx}]"
    rtype = r.get("type")

    # 推断 type：若缺失但 caller/callee 存在 → layer_dependency
    if not rtype:
        if "caller" in r and "callee" in r:
            r["type"] = RuleType.LAYER_DEPENDENCY.value
            fixed_keys.append(f"{base}.type")
            rtype = r["type"]
        elif "source_package" in r and "target_package" in r:
            r["type"] = RuleType.PACKAGE_ISOLATION.value
            fixed_keys.append(f"{base}.type")
            rtype = r["type"]

    # action 规范化
    if "action" in r and r["action"] is not None:
        try:
            normalized = RuleAction.normalize(r["action"]).value
            if normalized != r["action"]:
                fixed_keys.append(f"{base}.action")
            r["action"] = normalized
        except ValueError:
            # 留给 jsonschema 抛出 enum 错误
            pass

    # 字段级清洗
    if rtype == RuleType.LAYER_DEPENDENCY.value:
        if "caller" in r:
            cl = _canon_layer(r["caller"])
            if cl != r["caller"]:
                fixed_keys.append(f"{base}.caller")
            r["caller"] = cl
        if "callee" in r:
            cl = _canon_layer(r["callee"])
            if cl != r["callee"]:
                fixed_keys.append(f"{base}.callee")
            r["callee"] = cl
    elif rtype == RuleType.PACKAGE_ISOLATION.value:
        for key in ("source_package", "target_package"):
            if key in r and isinstance(r[key], str):
                stripped = r[key].strip()
                if stripped != r[key]:
                    fixed_keys.append(f"{base}.{key}")
                r[key] = stripped

    # description 清洗
    if "description" in r and isinstance(r["description"], str):
        cleaned = _strip_trailing_punct(r["description"])
        if cleaned != r["description"]:
            fixed_keys.append(f"{base}.description")
        r["description"] = cleaned or None

    return r


# ============================================================
# 步骤 2：jsonschema 校验
# ============================================================
_VALIDATOR = Draft7Validator(RULES_JSON_SCHEMA)


def _collect_schema_errors(payload: Dict[str, Any]) -> List[ValidationIssue]:
    issues: List[ValidationIssue] = []
    for err in sorted(_VALIDATOR.iter_errors(payload), key=lambda e: list(e.absolute_path)):
        issues.append(
            ValidationIssue(
                path=_path_of(err),
                message=err.message,
                value=err.instance if not isinstance(err.instance, (dict, list)) else None,
                suggestion=_suggest_fix(err),
            )
        )
    return issues


def _suggest_fix(err: jsonschema.ValidationError) -> Optional[str]:
    """给典型错误一个修复建议，便于人工调试 prompt。"""
    msg = err.message
    if "is a required property" in msg:
        return f"add the missing key in the rule object."
    if msg.startswith("Additional properties"):
        return "remove unknown keys not in the schema."
    if "is not one of" in msg or "is not valid under any of" in msg:
        return "ensure 'type' is layer_dependency or package_isolation."
    return None


# ============================================================
# 步骤 3：后处理（去重、layers 补全）
# ============================================================
def _rule_signature(r: Dict[str, Any]) -> Tuple:
    t = r.get("type")
    if t == RuleType.LAYER_DEPENDENCY.value:
        return (t, r.get("caller"), r.get("callee"), r.get("action"))
    if t == RuleType.PACKAGE_ISOLATION.value:
        return (t, r.get("source_package"), r.get("target_package"), r.get("action"))
    return (t, json_safe_dump(r))


def json_safe_dump(obj: Any) -> str:
    """供签名使用的稳定序列化（按 key 排序）。"""
    import json as _json

    return _json.dumps(obj, sort_keys=True, ensure_ascii=False)


def _dedupe_rules(rules: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """按签名去重；返回 (去重后规则, 移除数量)。"""
    seen: set = set()
    out: List[Dict[str, Any]] = []
    removed = 0
    for r in rules:
        sig = _rule_signature(r)
        if sig in seen:
            removed += 1
            continue
        seen.add(sig)
        out.append(r)
    return out, removed


def _autocomplete_layers(payload: Dict[str, Any]) -> Tuple[List[str], bool]:
    """
    若 layers 为空但 rules 中能推断出层名，则用 caller/callee 并集补全。

    返回 (补全后的 layers, 是否发生了补全)。
    """
    existing = list(payload.get("layers") or [])
    if existing:
        return existing, False

    inferred: List[str] = []
    seen: set = set()
    for r in payload.get("rules", []) or []:
        if r.get("type") != RuleType.LAYER_DEPENDENCY.value:
            continue
        for k in ("caller", "callee"):
            v = r.get(k)
            if v and v not in seen:
                seen.add(v)
                inferred.append(v)
    return inferred, bool(inferred)


def postprocess(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], ValidationReport]:
    """
    在校验通过后做语义层补强：
      * 规则去重；
      * layers 自动补全；
      * 把 ``description = None`` 的字段移除（避免下游 to_dict 写入 null）。
    """
    report = ValidationReport(ok=True)

    rules: List[Dict[str, Any]] = list(payload.get("rules", []) or [])
    deduped, removed = _dedupe_rules(rules)
    if removed:
        report.add_warning(
            ValidationIssue(
                path="$.rules",
                message=f"{removed} duplicate rule(s) removed",
                suggestion="Tune prompt to avoid restating same rule.",
            )
        )

    # 清理 description = None
    cleaned_rules: List[Dict[str, Any]] = []
    for r in deduped:
        rr = {k: v for k, v in r.items() if not (k == "description" and v is None)}
        cleaned_rules.append(rr)

    # 基于去重后的 rules 推断 layers
    intermediate = dict(payload)
    intermediate["rules"] = cleaned_rules
    layers, added = _autocomplete_layers(intermediate)
    if added:
        report.add_warning(
            ValidationIssue(
                path="$.layers",
                message="layers auto-completed from rules",
                suggestion=None,
            )
        )

    canonical = dict(payload)
    canonical["layers"] = layers
    canonical["rules"] = cleaned_rules
    return canonical, report


# ============================================================
# 对外主入口
# ============================================================
def validate_payload(
    raw: Dict[str, Any],
    *,
    strict: bool = True,
) -> Tuple[Dict[str, Any], ValidationReport]:
    """
    校验并规范化 LLM 输出。

    参数
    ----
    raw : dict
        ``llm_client.chat_for_json`` 返回的对象。
    strict : bool
        True 时遇到 schema 错误直接 raise ``ValidationError``；
        False 时仅在 ValidationReport 中记录错误并返回（payload 仍是修复后的）。

    返回
    ----
    (canonical_dict, report)
    """
    fixed, fixed_keys = fix_payload(raw)
    issues = _collect_schema_errors(fixed)

    report = ValidationReport(ok=not issues, fixed_keys=fixed_keys)
    for it in issues:
        report.add_error(it)

    if issues:
        if strict:
            raise ValidationError(
                f"Schema validation failed with {len(issues)} error(s).",
                report,
            )
        # 非严格：直接返回修复后的对象 + 错误报告
        return fixed, report

    canonical, post_report = postprocess(fixed)
    # 合并 post_report 的告警 / fixed_keys
    report.warnings.extend(post_report.warnings)
    if fixed_keys:
        logger.debug("Validator auto-fixed: %s", fixed_keys)
    return canonical, report


__all__ = [
    "ValidationError",
    "ValidationIssue",
    "ValidationReport",
    "fix_payload",
    "postprocess",
    "validate_payload",
]