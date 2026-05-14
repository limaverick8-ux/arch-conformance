"""
eval.evaluator
==============
数据集级评估编排：批量加载 pred / gold 目录，逐项评估，落盘报告，汇总输出。

工作流
------
::

    pred_dir, gold_dir
        │
        ▼  按 stem 匹配 → List[ProjectPair]
        ▼  json_loader 加载 RuleSet
        ▼  metrics.evaluate_rulesets → MetricsResult
        ▼  落盘 outputs/reports/<stem>.json
        │
        ▼  aggregate_metrics → AggregatedMetrics
        ▼  outputs/reports/_aggregate.json + _aggregate.md
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import yaml

from compiler.json_loader import LoaderError, load_ruleset_from_file
from extractor.schema import RuleSet

from .metrics import (
    AggregatedMetrics,
    MetricsResult,
    aggregate_metrics,
    evaluate_rulesets,
)

logger = logging.getLogger(__name__)


# ============================================================
# 配置加载
# ============================================================
_DEFAULT_SETTINGS_PATH = (
    Path(__file__).resolve().parent.parent / "config" / "settings.yaml"
)


def _load_settings(path: Optional[Union[str, Path]] = None) -> Dict[str, Any]:
    p = Path(path) if path else _DEFAULT_SETTINGS_PATH
    if not p.exists():
        logger.warning("settings.yaml not found at %s; using defaults.", p)
        return {}
    with p.open("r", encoding="utf-8") as fp:
        return yaml.safe_load(fp) or {}


def _eval_options(settings: Dict[str, Any]) -> Tuple[float, bool]:
    """从 settings.yaml 中读取 evaluation 配置。"""
    e = (settings.get("evaluation") or {})
    return (
        float(e.get("f_beta", 1.0)),
        bool(e.get("ignore_case", True)),
    )


def _reports_dir(settings: Dict[str, Any]) -> Path:
    paths = (settings.get("paths") or {})
    rel = paths.get("reports_dir", "outputs/reports")
    p = Path(rel)
    if p.is_absolute():
        return p
    root = (settings.get("project") or {}).get("root")
    base = Path(root) if root else _DEFAULT_SETTINGS_PATH.parent.parent
    return base / p


# ============================================================
# 文件配对
# ============================================================
@dataclass
class ProjectPair:
    """对应同一项目的 pred / gold 文件路径。"""

    stem: str
    pred_path: Optional[Path]
    gold_path: Optional[Path]

    @property
    def matched(self) -> bool:
        return self.pred_path is not None and self.gold_path is not None


@dataclass
class PairingReport:
    """文件配对结果。"""

    matched: List[ProjectPair] = field(default_factory=list)
    only_pred: List[ProjectPair] = field(default_factory=list)
    only_gold: List[ProjectPair] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            f"matched : {len(self.matched)}",
            f"only_pred: {len(self.only_pred)}",
            f"only_gold: {len(self.only_gold)}",
        ]
        for p in self.only_pred:
            lines.append(f"  [pred-only] {p.pred_path}")
        for p in self.only_gold:
            lines.append(f"  [gold-only] {p.gold_path}")
        return "\n".join(lines)


def pair_files(
    pred_dir: Union[str, Path],
    gold_dir: Union[str, Path],
    *,
    pattern: str = "*.json",
) -> PairingReport:
    """
    按文件名 stem 配对 pred_dir / gold_dir 下的 JSON 文件。
    """
    pd = Path(pred_dir)
    gd = Path(gold_dir)
    if not pd.exists() or not pd.is_dir():
        raise FileNotFoundError(f"pred_dir not found: {pd}")
    if not gd.exists() or not gd.is_dir():
        raise FileNotFoundError(f"gold_dir not found: {gd}")

    pred_map = {p.stem: p for p in sorted(pd.glob(pattern)) if p.is_file()}
    gold_map = {p.stem: p for p in sorted(gd.glob(pattern)) if p.is_file()}

    all_stems = sorted(set(pred_map) | set(gold_map))
    report = PairingReport()
    for stem in all_stems:
        pair = ProjectPair(
            stem=stem,
            pred_path=pred_map.get(stem),
            gold_path=gold_map.get(stem),
        )
        if pair.matched:
            report.matched.append(pair)
        elif pair.pred_path is not None:
            report.only_pred.append(pair)
        else:
            report.only_gold.append(pair)
    return report


# ============================================================
# 单项目评估
# ============================================================
@dataclass
class ProjectEvaluation:
    """单个项目的评估结果（pair + metrics + 错误明细）。"""

    stem: str
    pred_path: Path
    gold_path: Path
    metrics: MetricsResult
    error_message: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error_message is None


def evaluate_pair(
    pair: ProjectPair,
    *,
    f_beta: float = 1.0,
    ignore_case: bool = True,
) -> ProjectEvaluation:
    """评估单个配对项目，不写盘。"""
    if not pair.matched:
        raise ValueError(f"pair not matched: {pair.stem}")

    try:
        pred_rs: RuleSet = load_ruleset_from_file(pair.pred_path).rule_set
        gold_rs: RuleSet = load_ruleset_from_file(pair.gold_path).rule_set
    except LoaderError as e:
        return ProjectEvaluation(
            stem=pair.stem,
            pred_path=pair.pred_path,
            gold_path=pair.gold_path,
            metrics=MetricsResult(f_beta=f_beta, ignore_case=ignore_case),
            error_message=f"load error: {e}",
        )

    metrics = evaluate_rulesets(
        pred_rs, gold_rs,
        f_beta=f_beta, ignore_case=ignore_case,
    )
    return ProjectEvaluation(
        stem=pair.stem,
        pred_path=pair.pred_path,
        gold_path=pair.gold_path,
        metrics=metrics,
    )


# ============================================================
# 顶层结果与编排
# ============================================================
@dataclass
class DatasetEvaluation:
    """整个数据集的评估结果。"""

    pairing: PairingReport
    per_project: List[ProjectEvaluation] = field(default_factory=list)
    aggregated: Optional[AggregatedMetrics] = None
    f_beta: float = 1.0
    ignore_case: bool = True

    @property
    def n_evaluated(self) -> int:
        return sum(1 for p in self.per_project if p.ok)

    def summary(self) -> str:
        lines: List[str] = []
        lines.append(self.pairing.summary())
        lines.append("--- per-project ---")
        for p in self.per_project:
            tag = "OK " if p.ok else "ERR"
            g = p.metrics.by_category.get("global")
            if g:
                lines.append(
                    f"  {tag} {p.stem:30s} "
                    f"P={g.precision():.3f} R={g.recall():.3f} "
                    f"F{self.f_beta:g}={g.f_score(self.f_beta):.3f} "
                    f"(TP={len(g.tp)} FP={len(g.fp)} FN={len(g.fn)})"
                )
            if not p.ok:
                lines.append(f"      {p.error_message}")
        if self.aggregated is not None:
            lines.append("--- aggregated ---")
            lines.append(self.aggregated.as_table())
        return "\n".join(lines)


class DatasetEvaluator:
    """
    顶层评估编排器。

    用法::

        ev = DatasetEvaluator.from_default_config()
        result = ev.run(pred_dir="outputs/extracted",
                        gold_dir="datasets/golden",
                        save=True)
        print(result.summary())
    """

    def __init__(self, *, settings: Optional[Dict[str, Any]] = None):
        self.settings: Dict[str, Any] = settings or {}

    @classmethod
    def from_default_config(
        cls, *, settings_path: Optional[Union[str, Path]] = None,
    ) -> "DatasetEvaluator":
        return cls(settings=_load_settings(settings_path))

    # ---- settings helpers ----
    def _opts(self) -> Tuple[float, bool]:
        return _eval_options(self.settings)

    def _output_dir(self, override: Optional[Union[str, Path]] = None) -> Path:
        return Path(override) if override else _reports_dir(self.settings)

    # ============================================================
    # 主入口
    # ============================================================
    def run(
        self,
        *,
        pred_dir: Union[str, Path],
        gold_dir: Union[str, Path],
        output_dir: Optional[Union[str, Path]] = None,
        save: bool = True,
        save_errors: bool = True,
    ) -> DatasetEvaluation:
        f_beta, ignore_case = self._opts()
        pairing = pair_files(pred_dir, gold_dir)

        result = DatasetEvaluation(
            pairing=pairing, f_beta=f_beta, ignore_case=ignore_case,
        )

        # 逐项目评估
        for pair in pairing.matched:
            ev = evaluate_pair(pair, f_beta=f_beta, ignore_case=ignore_case)
            result.per_project.append(ev)

        # 聚合
        metrics_list = [p.metrics for p in result.per_project if p.ok]
        result.aggregated = aggregate_metrics(metrics_list, f_beta=f_beta)

        # 落盘
        if save:
            out = self._output_dir(output_dir)
            out.mkdir(parents=True, exist_ok=True)
            for p in result.per_project:
                self._persist_project(p, out, save_errors=save_errors)
            self._persist_aggregate(result, out)
            self._persist_pairing(pairing, out)
            logger.info("Reports written under %s", out)

        return result

    # ============================================================
    # 落盘细节
    # ============================================================
    def _persist_project(
        self,
        ev: ProjectEvaluation,
        out_dir: Path,
        *,
        save_errors: bool,
    ) -> None:
        payload: Dict[str, Any] = {
            "stem": ev.stem,
            "pred_path": str(ev.pred_path),
            "gold_path": str(ev.gold_path),
            "ok": ev.ok,
            "error_message": ev.error_message,
            "metrics": ev.metrics.summary(),
        }
        if save_errors:
            payload["errors"] = {
                cat: ev.metrics.export_errors(cat)
                for cat in ev.metrics.by_category.keys()
            }

        path = out_dir / f"{ev.stem}.json"
        path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _persist_aggregate(
        self, result: DatasetEvaluation, out_dir: Path,
    ) -> None:
        if result.aggregated is None:
            return

        # JSON
        json_path = out_dir / "_aggregate.json"
        json_path.write_text(
            json.dumps(
                {
                    "f_beta": result.aggregated.f_beta,
                    "n_projects": result.aggregated.n_projects,
                    "by_category": result.aggregated.by_category,
                },
                ensure_ascii=False, indent=2,
            ),
            encoding="utf-8",
        )

        # Markdown 报告
        md_path = out_dir / "_aggregate.md"
        md_lines = [
            "# Architecture Rule Extraction — Aggregated Report",
            "",
            f"- F-beta: **{result.f_beta:g}**",
            f"- Projects evaluated: **{result.n_evaluated}** / "
            f"matched={len(result.pairing.matched)}, "
            f"only_pred={len(result.pairing.only_pred)}, "
            f"only_gold={len(result.pairing.only_gold)}",
            "",
            "## Aggregated Metrics",
            "",
            result.aggregated.as_table(),
            "",
            "## Per-project Metrics",
            "",
            self._per_project_table(result),
            "",
        ]
        md_path.write_text("\n".join(md_lines), encoding="utf-8")

    def _persist_pairing(
        self, pairing: PairingReport, out_dir: Path,
    ) -> None:
        payload = {
            "matched": [p.stem for p in pairing.matched],
            "only_pred": [str(p.pred_path) for p in pairing.only_pred],
            "only_gold": [str(p.gold_path) for p in pairing.only_gold],
        }
        (out_dir / "_pairing.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @staticmethod
    def _per_project_table(result: DatasetEvaluation) -> str:
        try:
            from tabulate import tabulate
        except ImportError:  # pragma: no cover
            return str([(p.stem, p.ok) for p in result.per_project])

        header = [
            "project", "ok", "TP", "FP", "FN",
            "P", "R", f"F{result.f_beta:g}",
        ]
        rows = []
        for p in result.per_project:
            g = p.metrics.by_category.get("global")
            if not g:
                rows.append([p.stem, p.ok, "-", "-", "-", "-", "-", "-"])
                continue
            rows.append([
                p.stem, p.ok,
                len(g.tp), len(g.fp), len(g.fn),
                f"{g.precision():.3f}",
                f"{g.recall():.3f}",
                f"{g.f_score(result.f_beta):.3f}",
            ])
        return tabulate(rows, headers=header, tablefmt="github")


__all__ = [
    "ProjectPair",
    "PairingReport",
    "ProjectEvaluation",
    "DatasetEvaluation",
    "DatasetEvaluator",
    "pair_files",
    "evaluate_pair",
]


# ============================================================
# CLI
#   python -m eval.evaluator \
#     --pred outputs/extracted --gold datasets/golden --out outputs/reports
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse

    logging.basicConfig(
        level="INFO",
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )
    parser = argparse.ArgumentParser(description="DatasetEvaluator CLI")
    parser.add_argument("--pred", required=True, help="predictions directory")
    parser.add_argument("--gold", required=True, help="gold-standard directory")
    parser.add_argument("--out", default=None, help="reports output directory")
    parser.add_argument("--no-save", action="store_true", help="do not write files")
    args = parser.parse_args()

    ev = DatasetEvaluator.from_default_config()
    result = ev.run(
        pred_dir=args.pred,
        gold_dir=args.gold,
        output_dir=args.out,
        save=not args.no_save,
    )
    print(result.summary())