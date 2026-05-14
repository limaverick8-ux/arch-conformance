"""
eval.metrics
============
规则级 precision / recall / F-beta 评估。

对比两个 :class:`extractor.schema.RuleSet`：
  * ``pred``  —— LLM 自动提取
  * ``gold``  —— 人工标注（黄金标准）

匹配口径（与 validator 一致）::

    layer_dependency  : (type, caller, callee, action)
    package_isolation : (type, source_package, target_package, action)

输出：:class:`MetricsResult` ——
  * ``global``           所有规则混合
  * ``layer_dependency`` 仅层规则
  * ``package_isolation``仅包规则

可调用 :meth:`MetricsResult.as_table` 输出可读表格（tabulate）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from extractor.schema import (
    LayerDependencyRule,
    PackageIsolationRule,
    RuleAction,
    RuleSet,
    RuleType,
)

logger = logging.getLogger(__name__)


# ============================================================
# 规则签名（不可变，可入集合）
# ============================================================
RuleKey = Tuple[str, str, str, str]
"""(type, a, b, action) —— 用 4-tuple 作为不可变签名。"""


def _canon(value: Optional[str], *, ignore_case: bool) -> str:
    if value is None:
        return ""
    s = str(value).strip()
    if ignore_case:
        s = s.lower()
    return s


def rule_to_key(rule: Any, *, ignore_case: bool = True) -> Optional[RuleKey]:
    """
    把规则对象转换为签名 RuleKey。

    参数支持两种输入：
      * ``LayerDependencyRule`` / ``PackageIsolationRule`` 对象
      * 等价的 dict（含 ``type`` 字段）

    返回 None 时表示规则结构不可识别。
    """
    if isinstance(rule, LayerDependencyRule):
        return (
            RuleType.LAYER_DEPENDENCY.value,
            _canon(rule.caller, ignore_case=ignore_case),
            _canon(rule.callee, ignore_case=ignore_case),
            rule.action.value,
        )
    if isinstance(rule, PackageIsolationRule):
        return (
            RuleType.PACKAGE_ISOLATION.value,
            # 包名通常区分大小写，但 ignore_case 时按用户配置走
            _canon(rule.source_package, ignore_case=ignore_case),
            _canon(rule.target_package, ignore_case=ignore_case),
            rule.action.value,
        )
    if isinstance(rule, dict):
        t = rule.get("type")
        if t == RuleType.LAYER_DEPENDENCY.value:
            return (
                t,
                _canon(rule.get("caller"), ignore_case=ignore_case),
                _canon(rule.get("callee"), ignore_case=ignore_case),
                _canon(rule.get("action", "allow"), ignore_case=True),
            )
        if t == RuleType.PACKAGE_ISOLATION.value:
            return (
                t,
                _canon(rule.get("source_package"), ignore_case=ignore_case),
                _canon(rule.get("target_package"), ignore_case=ignore_case),
                _canon(rule.get("action", "deny"), ignore_case=True),
            )
    return None


def ruleset_to_keys(
    rs: RuleSet, *, ignore_case: bool = True
) -> Tuple[Set[RuleKey], List[Any]]:
    """
    把 RuleSet 转换为签名集合，并返回"被忽略（无法识别）"的原始规则列表。
    """
    keys: Set[RuleKey] = set()
    skipped: List[Any] = []
    for r in rs.rules:
        k = rule_to_key(r, ignore_case=ignore_case)
        if k is None:
            skipped.append(r)
            continue
        keys.add(k)
    return keys, skipped


# ============================================================
# 混淆矩阵 & 指标
# ============================================================
@dataclass
class Confusion:
    """单一规则类别下的 TP/FP/FN 集合（保留具体 key，便于审查）。"""

    tp: Set[RuleKey] = field(default_factory=set)
    fp: Set[RuleKey] = field(default_factory=set)
    fn: Set[RuleKey] = field(default_factory=set)

    @property
    def n_pred(self) -> int:
        return len(self.tp) + len(self.fp)

    @property
    def n_gold(self) -> int:
        return len(self.tp) + len(self.fn)

    def precision(self) -> float:
        n = self.n_pred
        return (len(self.tp) / n) if n else 0.0

    def recall(self) -> float:
        n = self.n_gold
        return (len(self.tp) / n) if n else 0.0

    def f_score(self, beta: float = 1.0) -> float:
        p = self.precision()
        r = self.recall()
        if p == 0 and r == 0:
            return 0.0
        b2 = beta * beta
        return (1 + b2) * p * r / (b2 * p + r)

    def to_summary(self, beta: float = 1.0) -> Dict[str, Any]:
        return {
            "tp": len(self.tp),
            "fp": len(self.fp),
            "fn": len(self.fn),
            "n_pred": self.n_pred,
            "n_gold": self.n_gold,
            "precision": round(self.precision(), 4),
            "recall": round(self.recall(), 4),
            f"f{beta:g}": round(self.f_score(beta), 4),
        }


# ============================================================
# 顶层结果
# ============================================================
@dataclass
class MetricsResult:
    """跨多个类别的评估结果。"""

    f_beta: float = 1.0
    ignore_case: bool = True
    # 三个分类的混淆矩阵
    by_category: Dict[str, Confusion] = field(default_factory=dict)
    # 解析时被跳过（未识别）的规则数（pred / gold）
    pred_skipped: int = 0
    gold_skipped: int = 0
    # 上下文元数据
    pred_project: Optional[str] = None
    gold_project: Optional[str] = None

    # ---- 派生指标 ----
    def global_confusion(self) -> Confusion:
        return self.by_category.get("global", Confusion())

    def summary(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "f_beta": self.f_beta,
            "ignore_case": self.ignore_case,
            "pred_project": self.pred_project,
            "gold_project": self.gold_project,
            "pred_skipped": self.pred_skipped,
            "gold_skipped": self.gold_skipped,
            "by_category": {
                cat: c.to_summary(self.f_beta) for cat, c in self.by_category.items()
            },
        }
        return out

    # ---- 表格渲染 ----
    def as_table(self, *, tablefmt: str = "github") -> str:
        try:
            from tabulate import tabulate
        except ImportError:  # pragma: no cover
            return _ascii_table(self)

        header = [
            "category", "TP", "FP", "FN",
            "P", "R", f"F{self.f_beta:g}",
            "n_pred", "n_gold",
        ]
        rows: List[List[Any]] = []
        for cat, c in self.by_category.items():
            rows.append([
                cat,
                len(c.tp), len(c.fp), len(c.fn),
                f"{c.precision():.3f}",
                f"{c.recall():.3f}",
                f"{c.f_score(self.f_beta):.3f}",
                c.n_pred, c.n_gold,
            ])
        return tabulate(rows, headers=header, tablefmt=tablefmt)

    # ---- 错误样本导出 ----
    def export_errors(self, category: str = "global") -> Dict[str, List[Dict[str, Any]]]:
        """
        导出某一类别下的 FP / FN 列表，每条以 dict 形式呈现，便于落盘或调试。
        """
        conf = self.by_category.get(category)
        if conf is None:
            return {"fp": [], "fn": []}

        return {
            "fp": [_key_to_dict(k) for k in sorted(conf.fp)],
            "fn": [_key_to_dict(k) for k in sorted(conf.fn)],
        }


def _key_to_dict(key: RuleKey) -> Dict[str, Any]:
    rtype, a, b, action = key
    if rtype == RuleType.LAYER_DEPENDENCY.value:
        return {"type": rtype, "caller": a, "callee": b, "action": action}
    if rtype == RuleType.PACKAGE_ISOLATION.value:
        return {"type": rtype, "source_package": a, "target_package": b, "action": action}
    return {"type": rtype, "a": a, "b": b, "action": action}


def _ascii_table(result: MetricsResult) -> str:  # pragma: no cover
    lines = ["category | TP FP FN  P     R     F     n_pred n_gold"]
    lines.append("-" * 60)
    for cat, c in result.by_category.items():
        lines.append(
            f"{cat:18s}|{len(c.tp):3d}{len(c.fp):3d}{len(c.fn):3d}"
            f" {c.precision():.3f} {c.recall():.3f} {c.f_score(result.f_beta):.3f}"
            f" {c.n_pred:6d} {c.n_gold:6d}"
        )
    return "\n".join(lines)


# ============================================================
# 主入口
# ============================================================
def evaluate_rulesets(
    pred: RuleSet,
    gold: RuleSet,
    *,
    f_beta: float = 1.0,
    ignore_case: bool = True,
    categories: Sequence[str] = (
        "global",
        RuleType.LAYER_DEPENDENCY.value,
        RuleType.PACKAGE_ISOLATION.value,
    ),
) -> MetricsResult:
    """
    评估单对 (pred, gold) RuleSet。

    参数
    ----
    f_beta : F 值的 beta 参数（=1.0 即标准 F1）。
    ignore_case : 是否忽略大小写（影响层名 / 包名比较）。
    categories : 要计算的类别。``"global"`` 即所有规则混合。

    返回
    ----
    MetricsResult。
    """
    pred_keys, pred_skipped = ruleset_to_keys(pred, ignore_case=ignore_case)
    gold_keys, gold_skipped = ruleset_to_keys(gold, ignore_case=ignore_case)

    result = MetricsResult(
        f_beta=f_beta,
        ignore_case=ignore_case,
        pred_project=pred.project,
        gold_project=gold.project,
        pred_skipped=len(pred_skipped),
        gold_skipped=len(gold_skipped),
    )

    for cat in categories:
        if cat == "global":
            p = pred_keys
            g = gold_keys
        else:
            p = {k for k in pred_keys if k[0] == cat}
            g = {k for k in gold_keys if k[0] == cat}
        result.by_category[cat] = _confusion(p, g)

    # FIX #8: 当用户传入的 categories 不含 "global" 时，
    # 直接读 result.by_category["global"] 会 KeyError；改为 defensive get。
    g = result.by_category.get("global")
    if g is not None:
        logger.info(
            "Eval %s vs %s: global P=%.3f R=%.3f F=%.3f",
            pred.project, gold.project,
            g.precision(), g.recall(), g.f_score(f_beta),
        )
    else:
        logger.info(
            "Eval %s vs %s: categories=%s (no global)",
            pred.project, gold.project, list(result.by_category.keys()),
        )
    return result


def _confusion(pred_keys: Set[RuleKey], gold_keys: Set[RuleKey]) -> Confusion:
    tp = pred_keys & gold_keys
    fp = pred_keys - gold_keys
    fn = gold_keys - pred_keys
    return Confusion(tp=tp, fp=fp, fn=fn)


# ============================================================
# 微 / 宏平均（用于多项目汇总）
# ============================================================
@dataclass
class AggregatedMetrics:
    """跨多个项目聚合后的指标。"""

    f_beta: float = 1.0
    n_projects: int = 0
    by_category: Dict[str, Dict[str, float]] = field(default_factory=dict)
    # by_category[cat] = {"micro_p":..., "micro_r":..., "micro_f":..., "macro_p":..., ...}

    def as_table(self, *, tablefmt: str = "github") -> str:
        try:
            from tabulate import tabulate
        except ImportError:  # pragma: no cover
            return self._ascii()

        header = ["category", "micro_P", "micro_R", f"micro_F{self.f_beta:g}",
                  "macro_P", "macro_R", f"macro_F{self.f_beta:g}"]
        rows = []
        for cat, m in self.by_category.items():
            rows.append([
                cat,
                f"{m.get('micro_p', 0):.3f}",
                f"{m.get('micro_r', 0):.3f}",
                f"{m.get('micro_f', 0):.3f}",
                f"{m.get('macro_p', 0):.3f}",
                f"{m.get('macro_r', 0):.3f}",
                f"{m.get('macro_f', 0):.3f}",
            ])
        return tabulate(rows, headers=header, tablefmt=tablefmt)

    def _ascii(self) -> str:  # pragma: no cover
        return str(self.by_category)


def aggregate_metrics(
    results: Iterable[MetricsResult],
    *,
    f_beta: float = 1.0,
) -> AggregatedMetrics:
    """
    把多项目的 MetricsResult 聚合：
      * **micro**：累加 TP/FP/FN 后再算 P/R/F
      * **macro**：每个项目分别算 P/R/F 再取算术平均
    """
    results_list = list(results)
    agg = AggregatedMetrics(f_beta=f_beta, n_projects=len(results_list))
    if not results_list:
        return agg

    # 假设所有 result 拥有相同的 categories；以第一项为准
    categories = list(results_list[0].by_category.keys())
    for cat in categories:
        sum_tp = sum_fp = sum_fn = 0
        ps, rs, fs = [], [], []
        for r in results_list:
            conf = r.by_category.get(cat)
            if conf is None:
                continue
            sum_tp += len(conf.tp)
            sum_fp += len(conf.fp)
            sum_fn += len(conf.fn)
            ps.append(conf.precision())
            rs.append(conf.recall())
            fs.append(conf.f_score(f_beta))

        # micro：直接用累加的 TP/FP/FN 算 P/R/F
        micro_p = (sum_tp / (sum_tp + sum_fp)) if (sum_tp + sum_fp) else 0.0
        micro_r = (sum_tp / (sum_tp + sum_fn)) if (sum_tp + sum_fn) else 0.0
        if micro_p == 0 and micro_r == 0:
            micro_f = 0.0
        else:
            b2 = f_beta * f_beta
            micro_f = (1 + b2) * micro_p * micro_r / (b2 * micro_p + micro_r)

        # macro：算术平均
        def _avg(xs: List[float]) -> float:
            return sum(xs) / len(xs) if xs else 0.0

        agg.by_category[cat] = {
            "micro_p": round(micro_p, 4),
            "micro_r": round(micro_r, 4),
            "micro_f": round(micro_f, 4),
            "macro_p": round(_avg(ps), 4),
            "macro_r": round(_avg(rs), 4),
            "macro_f": round(_avg(fs), 4),
        }
    return agg


__all__ = [
    "RuleKey",
    "Confusion",
    "MetricsResult",
    "AggregatedMetrics",
    "rule_to_key",
    "ruleset_to_keys",
    "evaluate_rulesets",
    "aggregate_metrics",
]