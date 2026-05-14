"""
eval.case_study_report
======================
把 evaluator 的冷数据（TP / FP / FN）翻译为"有原文支撑的可读案例"，便于
论文中"案例研究"与"难点与解决方案"两章直接引用。

输入
----
* outputs/reports/<stem>.json  —— evaluator 落盘的单项目报告
* outputs/extracted/<stem>.json —— pred 端 RuleSet（含 description）
* datasets/golden/<stem>.json   —— gold 端 RuleSet（含 description）

输出
----
* outputs/reports/<stem>.case.md     —— 单项目逐错案例
* outputs/reports/_case_summary.md   —— 跨项目错误模式分布

错误模式分类（启发式）
----------------------
* ``action_flipped``    caller/callee 一致，但 allow ↔ deny 错配 → 句子歧义
* ``layer_mismatch``    caller/callee 中至少一个 layer 名在 gold 中未出现 → 层名误译
* ``package_mismatch``  package 规则中 source/target 任一未在 gold 中出现 → 包名错配
* ``missing_rule``      纯 FN → 漏抽
* ``spurious_rule``     纯 FP，且与 gold 无任何关联 → 幻觉
"""

from __future__ import annotations

import json
import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple, Union

from extractor.schema import RuleType

logger = logging.getLogger(__name__)


# ============================================================
# 数据模型
# ============================================================
@dataclass
class CaseItem:
    """单条 FP 或 FN 案例。"""

    bucket: str        # "fp" | "fn"
    pattern: str       # 错误模式（见模块头部）
    rule_type: str     # layer_dependency / package_isolation
    a: str             # caller 或 source_package
    b: str             # callee 或 target_package
    action: str        # allow | deny
    description: Optional[str] = None  # 来源原文（pred 或 gold）
    counterpart: Optional[Dict[str, Any]] = None  # 关联的另一侧（如 action_flipped 的对照）


@dataclass
class CaseReport:
    """单项目案例报告。"""

    stem: str
    pred_path: Optional[Path] = None
    gold_path: Optional[Path] = None
    items: List[CaseItem] = field(default_factory=list)
    metrics_summary: Dict[str, Any] = field(default_factory=dict)

    def by_pattern(self) -> Dict[str, List[CaseItem]]:
        groups: Dict[str, List[CaseItem]] = defaultdict(list)
        for it in self.items:
            groups[it.pattern].append(it)
        return dict(groups)

    def pattern_counts(self) -> Counter:
        return Counter(it.pattern for it in self.items)


@dataclass
class CaseSummary:
    """跨项目错误模式汇总。"""

    n_projects: int = 0
    total_items: int = 0
    pattern_counts: Counter = field(default_factory=Counter)
    by_project: Dict[str, Counter] = field(default_factory=dict)


# ============================================================
# 辅助：读取原始资源
# ============================================================
def _load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as fp:
        return json.load(fp)


def _index_rules(rules: List[Dict[str, Any]]) -> Dict[Tuple[str, str, str, str], Dict[str, Any]]:
    """按 (type, a, b, action) 索引 rules，便于关联 description / 反向规则。"""
    idx: Dict[Tuple[str, str, str, str], Dict[str, Any]] = {}
    for r in rules or []:
        t = r.get("type", "")
        if t == RuleType.LAYER_DEPENDENCY.value:
            key = (t, _norm(r.get("caller")), _norm(r.get("callee")),
                   _norm(r.get("action")))
        elif t == RuleType.PACKAGE_ISOLATION.value:
            key = (t, _norm(r.get("source_package")), _norm(r.get("target_package")),
                   _norm(r.get("action")))
        else:
            continue
        idx[key] = r
    return idx


def _norm(value: Any) -> str:
    return str(value or "").strip().lower()


def _ab_of(rule: Dict[str, Any]) -> Tuple[str, str]:
    """从 rule dict 取出 (a, b)。"""
    t = rule.get("type")
    if t == RuleType.LAYER_DEPENDENCY.value:
        return _norm(rule.get("caller")), _norm(rule.get("callee"))
    return _norm(rule.get("source_package")), _norm(rule.get("target_package"))


# ============================================================
# 错误模式分类
# ============================================================
def _classify_fp(
    fp: Dict[str, Any],
    pred_index: Dict[Tuple, Dict[str, Any]],
    gold_index: Dict[Tuple, Dict[str, Any]],
    gold_names: Set[str],
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """对一条 FP 分类，返回 (pattern, counterpart_or_None)。"""
    t = fp.get("type")
    a, b = _ab_of(fp)
    action = _norm(fp.get("action"))

    # action_flipped：gold 中存在 (a, b, 相反 action)
    flipped_action = "deny" if action == "allow" else "allow"
    flipped_key = (t, a, b, flipped_action)
    if flipped_key in gold_index:
        return "action_flipped", gold_index[flipped_key]

    # 层 / 包 名错配：a 或 b 没在 gold 任意规则里出现
    if t == RuleType.LAYER_DEPENDENCY.value:
        if a not in gold_names or b not in gold_names:
            return "layer_mismatch", None
    elif t == RuleType.PACKAGE_ISOLATION.value:
        if a not in gold_names or b not in gold_names:
            return "package_mismatch", None

    # 否则视为"幻觉"——pred 编造的一条规则
    return "spurious_rule", None


def _classify_fn(
    fn: Dict[str, Any],
    pred_index: Dict[Tuple, Dict[str, Any]],
    gold_index: Dict[Tuple, Dict[str, Any]],
    pred_names: Set[str],
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """对一条 FN 分类。"""
    t = fn.get("type")
    a, b = _ab_of(fn)
    action = _norm(fn.get("action"))

    # action_flipped：pred 给了一条 (a, b, 相反 action)
    flipped_action = "deny" if action == "allow" else "allow"
    flipped_key = (t, a, b, flipped_action)
    if flipped_key in pred_index:
        return "action_flipped", pred_index[flipped_key]

    # 包名错配
    if t == RuleType.PACKAGE_ISOLATION.value:
        if a not in pred_names or b not in pred_names:
            return "package_mismatch", None
    elif t == RuleType.LAYER_DEPENDENCY.value:
        if a not in pred_names or b not in pred_names:
            return "layer_mismatch", None

    # 否则视为"漏抽"
    return "missing_rule", None


def _collect_names(rules: List[Dict[str, Any]]) -> Set[str]:
    """收集所有规则中出现的层名 / 包名（仅 a/b）。"""
    names: Set[str] = set()
    for r in rules or []:
        a, b = _ab_of(r)
        if a:
            names.add(a)
        if b:
            names.add(b)
    return names


# ============================================================
# 单项目案例报告
# ============================================================
def build_case_report(
    *,
    project_stem: str,
    report_json: Dict[str, Any],
    pred_rules: List[Dict[str, Any]],
    gold_rules: List[Dict[str, Any]],
    pred_path: Optional[Path] = None,
    gold_path: Optional[Path] = None,
    category: str = "global",
) -> CaseReport:
    """
    根据 evaluator 报告 + pred / gold 原始 rules，生成可读案例。
    """
    report = CaseReport(
        stem=project_stem,
        pred_path=pred_path,
        gold_path=gold_path,
        metrics_summary=(report_json.get("metrics") or {})
            .get("by_category", {}).get(category, {}),
    )

    errors = ((report_json.get("errors") or {}).get(category, {})) or {}
    fps: List[Dict[str, Any]] = errors.get("fp", []) or []
    fns: List[Dict[str, Any]] = errors.get("fn", []) or []

    pred_index = _index_rules(pred_rules)
    gold_index = _index_rules(gold_rules)
    pred_names = _collect_names(pred_rules)
    gold_names = _collect_names(gold_rules)

    # FP：从 pred 中找 description
    for fp in fps:
        a, b = _ab_of(fp)
        pattern, counterpart = _classify_fp(fp, pred_index, gold_index, gold_names)
        key = (fp.get("type"), a, b, _norm(fp.get("action")))
        src_rule = pred_index.get(key, {})
        report.items.append(CaseItem(
            bucket="fp",
            pattern=pattern,
            rule_type=fp.get("type", ""),
            a=a, b=b,
            action=_norm(fp.get("action")),
            description=src_rule.get("description"),
            counterpart=counterpart,
        ))

    # FN：从 gold 中找 description
    for fn in fns:
        a, b = _ab_of(fn)
        pattern, counterpart = _classify_fn(fn, pred_index, gold_index, pred_names)
        key = (fn.get("type"), a, b, _norm(fn.get("action")))
        src_rule = gold_index.get(key, {})
        report.items.append(CaseItem(
            bucket="fn",
            pattern=pattern,
            rule_type=fn.get("type", ""),
            a=a, b=b,
            action=_norm(fn.get("action")),
            description=src_rule.get("description"),
            counterpart=counterpart,
        ))

    return report


# ============================================================
# Markdown 渲染
# ============================================================
_PATTERN_LABELS: Dict[str, str] = {
    "action_flipped": "动作反转（句子歧义）",
    "layer_mismatch": "层名误译/未识别",
    "package_mismatch": "包名错配",
    "missing_rule": "规则漏抽",
    "spurious_rule": "规则幻觉",
}


def _format_rule_inline(item: CaseItem) -> str:
    if item.rule_type == RuleType.LAYER_DEPENDENCY.value:
        body = f"`{item.a}` → `{item.b}` (`{item.action}`)"
    else:
        body = f"`{item.a}` ⇒ `{item.b}` (`{item.action}`)"
    return body


def render_project_case_md(report: CaseReport) -> str:
    """把单项目 CaseReport 渲染为 Markdown 文本。"""
    lines: List[str] = []
    lines.append(f"# Case Study: {report.stem}")
    lines.append("")

    if report.metrics_summary:
        m = report.metrics_summary
        # f-score 字段名形如 "f1" / "f0.5"；找不到时退化为 0
        f_key = next((k for k in m if k.startswith("f")), None)
        f_val = m.get(f_key, 0.0) if f_key else 0.0
        lines.append(
            "- Global metrics: "
            f"P={m.get('precision', 0.0):.3f} R={m.get('recall', 0.0):.3f} "
            f"{(f_key or 'f').upper()}={f_val:.3f} "
            f"(TP={m.get('tp', 0)} FP={m.get('fp', 0)} FN={m.get('fn', 0)})"
        )
    if report.pred_path:
        lines.append(f"- pred: `{report.pred_path}`")
    if report.gold_path:
        lines.append(f"- gold: `{report.gold_path}`")
    lines.append("")

    if not report.items:
        lines.append("> ✅ No FP / FN under category=global.")
        return "\n".join(lines)

    # 模式分布
    counts = report.pattern_counts()
    lines.append("## Error Pattern Distribution")
    lines.append("")
    for pat, cnt in counts.most_common():
        label = _PATTERN_LABELS.get(pat, pat)
        lines.append(f"- **{label}** (`{pat}`): {cnt}")
    lines.append("")

    # 按模式分组列出
    for pat, items in report.by_pattern().items():
        label = _PATTERN_LABELS.get(pat, pat)
        lines.append(f"## {label}  (`{pat}`, n={len(items)})")
        lines.append("")
        for it in items:
            bullet_head = "🔴 FP" if it.bucket == "fp" else "🟡 FN"
            lines.append(
                f"- {bullet_head} | {it.rule_type} | {_format_rule_inline(it)}"
            )
            if it.description:
                lines.append(f"  - 原文：*{it.description}*")
            if it.counterpart:
                cp = it.counterpart
                cp_a, cp_b = _ab_of(cp)
                lines.append(
                    f"  - 对照（另一侧规则）：`{cp_a}` ⇄ `{cp_b}` "
                    f"(`{cp.get('action')}`)"
                    + (f"，原文：*{cp.get('description')}*" if cp.get("description") else "")
                )
        lines.append("")
    return "\n".join(lines)


# ============================================================
# 跨项目汇总
# ============================================================
def summarize_cases(reports: Iterable[CaseReport]) -> CaseSummary:
    reports_list = list(reports)
    summary = CaseSummary(n_projects=len(reports_list))
    for r in reports_list:
        c = r.pattern_counts()
        summary.pattern_counts.update(c)
        summary.by_project[r.stem] = c
        summary.total_items += sum(c.values())
    return summary


def render_summary_md(summary: CaseSummary) -> str:
    lines: List[str] = []
    lines.append("# Case Study — Cross-Project Error Pattern Summary")
    lines.append("")
    lines.append(
        f"- Projects: **{summary.n_projects}**, "
        f"total error cases (FP + FN): **{summary.total_items}**"
    )
    lines.append("")

    lines.append("## Overall Distribution")
    lines.append("")
    for pat, cnt in summary.pattern_counts.most_common():
        label = _PATTERN_LABELS.get(pat, pat)
        share = (cnt / summary.total_items * 100) if summary.total_items else 0.0
        lines.append(f"- **{label}** (`{pat}`): {cnt} ({share:.1f}%)")
    lines.append("")

    # Per-project 表格
    try:
        from tabulate import tabulate

        patterns = list(summary.pattern_counts.keys())
        header = ["project", *patterns, "total"]
        rows: List[List[Any]] = []
        for stem, c in summary.by_project.items():
            row: List[Any] = [stem]
            for p in patterns:
                row.append(c.get(p, 0))
            row.append(sum(c.values()))
            rows.append(row)
        lines.append("## Per-project Breakdown")
        lines.append("")
        lines.append(tabulate(rows, headers=header, tablefmt="github"))
        lines.append("")
    except ImportError:  # pragma: no cover
        pass

    return "\n".join(lines)


# ============================================================
# 顶层编排
# ============================================================
def generate_case_studies(
    *,
    reports_dir: Union[str, Path],
    extracted_dir: Union[str, Path],
    gold_dir: Union[str, Path],
    output_dir: Optional[Union[str, Path]] = None,
    category: str = "global",
) -> Tuple[List[CaseReport], CaseSummary]:
    """
    扫描 reports_dir 下的每个 `<stem>.json`（不含下划线开头的特殊文件），
    生成对应的 `<stem>.case.md` 与跨项目 `_case_summary.md`。
    """
    rdir = Path(reports_dir)
    edir = Path(extracted_dir)
    gdir = Path(gold_dir)
    odir = Path(output_dir) if output_dir else rdir

    if not rdir.is_dir():
        raise FileNotFoundError(f"reports_dir not found: {rdir}")
    odir.mkdir(parents=True, exist_ok=True)

    project_reports: List[CaseReport] = []
    for rep_path in sorted(rdir.glob("*.json")):
        if rep_path.name.startswith("_"):
            continue
        stem = rep_path.stem
        try:
            rep_json = _load_json(rep_path)
        except (OSError, json.JSONDecodeError) as e:
            logger.warning("Skipping unreadable report %s: %s", rep_path, e)
            continue

        # 从 extracted 与 gold 拿原始 rules
        pred_rules: List[Dict[str, Any]] = []
        gold_rules: List[Dict[str, Any]] = []
        pred_path = edir / f"{stem}.json"
        gold_path = gdir / f"{stem}.json"
        if pred_path.exists():
            try:
                pred_rules = (_load_json(pred_path).get("rules") or [])
            except (OSError, json.JSONDecodeError):
                logger.warning("Failed to read pred rules: %s", pred_path)
        if gold_path.exists():
            try:
                gold_rules = (_load_json(gold_path).get("rules") or [])
            except (OSError, json.JSONDecodeError):
                logger.warning("Failed to read gold rules: %s", gold_path)

        case = build_case_report(
            project_stem=stem,
            report_json=rep_json,
            pred_rules=pred_rules,
            gold_rules=gold_rules,
            pred_path=pred_path if pred_path.exists() else None,
            gold_path=gold_path if gold_path.exists() else None,
            category=category,
        )
        project_reports.append(case)

        md = render_project_case_md(case)
        (odir / f"{stem}.case.md").write_text(md, encoding="utf-8")

    summary = summarize_cases(project_reports)
    (odir / "_case_summary.md").write_text(
        render_summary_md(summary), encoding="utf-8",
    )

    logger.info(
        "Generated %d case studies; summary at %s",
        len(project_reports), odir / "_case_summary.md",
    )
    return project_reports, summary


__all__ = [
    "CaseItem",
    "CaseReport",
    "CaseSummary",
    "build_case_report",
    "render_project_case_md",
    "summarize_cases",
    "render_summary_md",
    "generate_case_studies",
]


# ============================================================
# CLI
#   python -m eval.case_study_report \
#     --reports outputs/reports --pred outputs/extracted --gold datasets/golden
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse

    logging.basicConfig(level="INFO",
                        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s")
    parser = argparse.ArgumentParser(description="case_study_report CLI")
    parser.add_argument("--reports", required=True, help="evaluator reports dir")
    parser.add_argument("--pred", required=True, help="extracted dir")
    parser.add_argument("--gold", required=True, help="golden dir")
    parser.add_argument("--out", default=None, help="output dir (default = reports dir)")
    parser.add_argument("--category", default="global")
    args = parser.parse_args()

    reports, summary = generate_case_studies(
        reports_dir=args.reports,
        extracted_dir=args.pred,
        gold_dir=args.gold,
        output_dir=args.out,
        category=args.category,
    )
    print(f"Generated {len(reports)} case studies.")
    print("Pattern distribution:", dict(summary.pattern_counts))