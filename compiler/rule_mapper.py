"""
compiler.rule_mapper
====================
把 :class:`extractor.schema.RuleSet` 翻译为可被 ``scl_writer`` 序列化的中间
结构 :class:`SclRule` 列表。

中间结构：SclRule
-----------------
::

    SclRule(
        id="layer-controller-deny-repository",
        kind="layer" | "package",
        action="allow" | "deny",
        caller_label="controller",                 # 原始层/包名
        caller_pattern=".*\\.controller(\\..*)?",
        callee_label="repository",
        callee_pattern=".*\\.repository(\\..*)?",
        description="controller 不能直接调用 repository",  # 可选
        source_rule_index=2,                       # 在 RuleSet.rules 中的位置
    )

设计要点
--------
* **输入只读**：不修改入参 RuleSet，便于上层调试。
* **统计而非中断**：遇到不可映射的规则只记 warning 并跳过，让流水线尽量
  产出可用 SCL；详细信息在 :class:`MappingReport` 中。
* **唯一 ID**：使用 ``{kind}-{caller}-{action}-{callee}`` 生成可读 id，
  冲突时追加 ``#2 / #3`` 后缀。
* **启发式回退**：若一条 ``layer_dependency`` 规则的 caller/callee 看起来更像
  Java 包名，则把它降级为 ``package`` 模式处理（用户在文档里偶尔会混写）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from extractor.schema import (
    LayerDependencyRule,
    PackageIsolationRule,
    RuleAction,
    RuleSet,
    RuleType,
)

from .pattern_generator import (
    PatternGenerationError,
    build_layer_pattern_map,
    layer_to_pattern,
    looks_like_java_package,
    overrides_from_settings,
    package_to_pattern,
    validate_regex,
)

logger = logging.getLogger(__name__)


# ============================================================
# 中间结构
# ============================================================
@dataclass
class SclRule:
    """SCL YAML 中一条规则的内存表示。"""

    id: str
    kind: str                     # "layer" | "package"
    action: str                   # "allow" | "deny"
    caller_label: str
    caller_pattern: str
    callee_label: str
    callee_pattern: str
    description: Optional[str] = None
    source_rule_index: int = -1   # 在 RuleSet.rules 中的位置（调试用）

    def to_dict(self) -> Dict[str, Any]:
        """便于 scl_writer 或调试时序列化。"""
        d: Dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "action": self.action,
            "caller_label": self.caller_label,
            "caller_pattern": self.caller_pattern,
            "callee_label": self.callee_label,
            "callee_pattern": self.callee_pattern,
            "source_rule_index": self.source_rule_index,
        }
        if self.description:
            d["description"] = self.description
        return d


@dataclass
class MappingIssue:
    """一条映射时的 warning。"""

    rule_index: int
    message: str
    context: Optional[Dict[str, Any]] = None


@dataclass
class MappingReport:
    """映射阶段的统计与告警。"""

    total_input: int = 0
    total_output: int = 0
    skipped: int = 0
    warnings: List[MappingIssue] = field(default_factory=list)

    def add_warning(
        self,
        rule_index: int,
        message: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.warnings.append(
            MappingIssue(rule_index=rule_index, message=message, context=context)
        )

    def summary(self) -> str:
        lines = [
            f"[Mapping] input={self.total_input} "
            f"output={self.total_output} skipped={self.skipped} "
            f"warnings={len(self.warnings)}"
        ]
        for w in self.warnings:
            ctx = f" {w.context!r}" if w.context else ""
            lines.append(f"  [WARN] rules[{w.rule_index}]: {w.message}{ctx}")
        return "\n".join(lines)


# ============================================================
# 主类
# ============================================================
class RuleMapper:
    """
    把 RuleSet 翻译为 SclRule 列表。

    典型用法::

        mapper = RuleMapper.from_settings(settings_dict)
        scl_rules, report = mapper.map_rule_set(rule_set)
        print(report.summary())
    """

    def __init__(
        self,
        *,
        layer_overrides: Optional[Dict[str, str]] = None,
        fallback_template: Optional[str] = None,
    ):
        # 用户在 settings 中显式给出的层 → 正则映射
        self._layer_overrides: Dict[str, str] = dict(layer_overrides or {})
        self._fallback_template: Optional[str] = fallback_template

    # ---- 工厂 ----
    @classmethod
    def from_settings(cls, settings: Optional[Dict[str, Any]]) -> "RuleMapper":
        """从 settings.yaml 解析后的 dict 构造，自动读取
        ``compiler.default_layer_patterns``。"""
        overrides = overrides_from_settings(settings or {})
        return cls(layer_overrides=overrides)

    # ============================================================
    # 主入口
    # ============================================================
    def map_rule_set(
        self,
        rule_set: RuleSet,
    ) -> Tuple[List[SclRule], MappingReport]:
        """
        把整个 RuleSet 翻译为 SclRule 列表。

        - 首先用 ``layers`` + 各规则中出现的层名预算一份"层→正则"映射；
        - 接着逐条规则翻译；
        - 全程不修改 ``rule_set``。
        """
        report = MappingReport(total_input=len(rule_set.rules))

        # ---- 1. 预先构建层名 → 正则 查表 ----
        all_layer_names = set(rule_set.layers or [])
        for r in rule_set.rules:
            if isinstance(r, LayerDependencyRule):
                all_layer_names.add(r.caller)
                all_layer_names.add(r.callee)

        layer_pattern_map = build_layer_pattern_map(
            all_layer_names,
            overrides=self._layer_overrides,
            fallback_template=self._fallback_template,
        )

        # 用于生成唯一 id
        id_counter: Dict[str, int] = {}
        out: List[SclRule] = []

        # ---- 2. 逐条映射 ----
        for idx, rule in enumerate(rule_set.rules):
            try:
                if isinstance(rule, LayerDependencyRule):
                    mapped = self._map_layer_rule(
                        rule, idx, layer_pattern_map, report
                    )
                elif isinstance(rule, PackageIsolationRule):
                    mapped = self._map_package_rule(rule, idx, report)
                else:
                    report.add_warning(
                        idx, "unknown rule type, skipped",
                        context={"type": type(rule).__name__},
                    )
                    mapped = None
            except Exception as e:  # 防御性：单条异常不应炸掉整个流程
                logger.exception("Unexpected error mapping rule index=%d", idx)
                report.add_warning(idx, f"unexpected error: {e}")
                mapped = None

            if mapped is None:
                report.skipped += 1
                continue

            # 生成唯一 id
            base_id = mapped.id
            count = id_counter.get(base_id, 0)
            if count > 0:
                mapped.id = f"{base_id}#{count + 1}"
            id_counter[base_id] = count + 1

            out.append(mapped)

        report.total_output = len(out)
        logger.info(
            "Mapped %d → %d SCL rule(s); skipped=%d, warnings=%d",
            report.total_input, report.total_output,
            report.skipped, len(report.warnings),
        )
        return out, report

    # ============================================================
    # 单规则映射：layer_dependency
    # ============================================================
    def _map_layer_rule(
        self,
        rule: LayerDependencyRule,
        idx: int,
        layer_pattern_map: Dict[str, str],
        report: MappingReport,
    ) -> Optional[SclRule]:
        caller = rule.caller.strip().lower()
        callee = rule.callee.strip().lower()
        if not caller or not callee:
            report.add_warning(idx, "empty caller/callee in layer rule")
            return None

        # 启发式：caller / callee 看起来是 Java 包名 → 当作 package 处理
        if looks_like_java_package(caller) or looks_like_java_package(callee):
            report.add_warning(
                idx,
                "caller/callee looks like java package; mapped as package rule",
                context={"caller": caller, "callee": callee},
            )
            return self._build_scl_rule(
                kind="package",
                action=rule.action.value,
                caller_label=caller,
                caller_pattern=package_to_pattern(caller),
                callee_label=callee,
                callee_pattern=package_to_pattern(callee),
                description=rule.description,
                idx=idx,
            )

        # 标准路径：从层 → 正则查表（缺失则现算）
        try:
            cp = layer_pattern_map.get(caller) or layer_to_pattern(
                caller,
                overrides=self._layer_overrides,
                fallback_template=self._fallback_template,
            )
            ep = layer_pattern_map.get(callee) or layer_to_pattern(
                callee,
                overrides=self._layer_overrides,
                fallback_template=self._fallback_template,
            )
        except PatternGenerationError as e:
            report.add_warning(idx, f"invalid layer name: {e}")
            return None

        if not validate_regex(cp) or not validate_regex(ep):
            report.add_warning(
                idx, "generated regex is invalid",
                context={"caller_pattern": cp, "callee_pattern": ep},
            )
            return None

        return self._build_scl_rule(
            kind="layer",
            action=rule.action.value,
            caller_label=caller,
            caller_pattern=cp,
            callee_label=callee,
            callee_pattern=ep,
            description=rule.description,
            idx=idx,
        )

    # ============================================================
    # 单规则映射：package_isolation
    # ============================================================
    def _map_package_rule(
        self,
        rule: PackageIsolationRule,
        idx: int,
        report: MappingReport,
    ) -> Optional[SclRule]:
        src = (rule.source_package or "").strip()
        dst = (rule.target_package or "").strip()
        if not src or not dst:
            report.add_warning(idx, "empty source/target package")
            return None

        if not looks_like_java_package(src):
            report.add_warning(
                idx, "source_package does not look like a java package",
                context={"value": src},
            )
        if not looks_like_java_package(dst):
            report.add_warning(
                idx, "target_package does not look like a java package",
                context={"value": dst},
            )

        try:
            cp = package_to_pattern(src)
            ep = package_to_pattern(dst)
        except PatternGenerationError as e:
            report.add_warning(idx, f"invalid package: {e}")
            return None

        if not validate_regex(cp) or not validate_regex(ep):
            report.add_warning(
                idx, "generated package regex is invalid",
                context={"caller_pattern": cp, "callee_pattern": ep},
            )
            return None

        return self._build_scl_rule(
            kind="package",
            action=rule.action.value,
            caller_label=src,
            caller_pattern=cp,
            callee_label=dst,
            callee_pattern=ep,
            description=rule.description,
            idx=idx,
        )

    # ============================================================
    # 构造 SclRule 并生成 id
    # ============================================================
    @staticmethod
    def _build_scl_rule(
        *,
        kind: str,
        action: str,
        caller_label: str,
        caller_pattern: str,
        callee_label: str,
        callee_pattern: str,
        description: Optional[str],
        idx: int,
    ) -> SclRule:
        rid = _make_id(kind, caller_label, action, callee_label)
        return SclRule(
            id=rid,
            kind=kind,
            action=action,
            caller_label=caller_label,
            caller_pattern=caller_pattern,
            callee_label=callee_label,
            callee_pattern=callee_pattern,
            description=description,
            source_rule_index=idx,
        )


# ============================================================
# 工具
# ============================================================
def _make_id(kind: str, caller: str, action: str, callee: str) -> str:
    """生成 SCL rule id：kind-caller-action-callee（slug 化）。"""
    parts = [kind, _slug(caller), action, _slug(callee)]
    return "-".join(p for p in parts if p)


def _slug(text: str) -> str:
    """把任意字符串变成 slug：保留字母数字 / 点 / 下划线，其余替为 ``-``。"""
    out: List[str] = []
    prev_dash = False
    for ch in str(text).strip():
        if ch.isalnum() or ch in "._":
            out.append(ch)
            prev_dash = False
        else:
            if not prev_dash:
                out.append("-")
                prev_dash = True
    s = "".join(out).strip("-_") or "x"
    return s


# ============================================================
# 模块级便捷函数
# ============================================================
def map_rule_set(
    rule_set: RuleSet,
    *,
    settings: Optional[Dict[str, Any]] = None,
) -> Tuple[List[SclRule], MappingReport]:
    """便捷一次性调用：等价于 ``RuleMapper.from_settings(settings).map_rule_set(rule_set)``。"""
    return RuleMapper.from_settings(settings).map_rule_set(rule_set)


__all__ = [
    "SclRule",
    "MappingIssue",
    "MappingReport",
    "RuleMapper",
    "map_rule_set",
]


# ============================================================
# CLI 自检
#   python -m compiler.rule_mapper path/to/rules.json
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse
    import json
    from pathlib import Path

    from .json_loader import load_ruleset_from_file

    parser = argparse.ArgumentParser(description="RuleMapper self-test")
    parser.add_argument("path", help="path to extracted JSON")
    parser.add_argument("--show-rules", action="store_true",
                        help="dump SclRule list as JSON")
    args = parser.parse_args()

    loaded = load_ruleset_from_file(args.path)
    mapper = RuleMapper()
    scl_rules, report = mapper.map_rule_set(loaded.rule_set)

    print(report.summary())
    if args.show_rules:
        print(json.dumps([r.to_dict() for r in scl_rules],
                         ensure_ascii=False, indent=2))