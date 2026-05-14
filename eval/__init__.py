"""
eval
====
评估包：基于 ``compiler.json_loader`` 加载 pred / gold RuleSet，计算
precision / recall / F-beta，并生成可读案例研究。

子模块结构
----------
* metrics.py            — 规则级 P/R/F 计算（含 micro/macro 聚合）
* evaluator.py          — 数据集级编排（文件配对 + 落盘报告）
* case_study_report.py  — 错误模式分类 + 可读 Markdown 案例

典型用法
--------
端到端::

    from eval import DatasetEvaluator, generate_case_studies

    ev = DatasetEvaluator.from_default_config()
    ev.run(pred_dir="outputs/extracted",
           gold_dir="datasets/golden",
           save=True)

    generate_case_studies(
        reports_dir="outputs/reports",
        extracted_dir="outputs/extracted",
        gold_dir="datasets/golden",
    )
"""

from __future__ import annotations

# ---- metrics ----
from .metrics import (
    AggregatedMetrics,
    Confusion,
    MetricsResult,
    RuleKey,
    aggregate_metrics,
    evaluate_rulesets,
    rule_to_key,
    ruleset_to_keys,
)

# ---- evaluator ----
from .evaluator import (
    DatasetEvaluation,
    DatasetEvaluator,
    PairingReport,
    ProjectEvaluation,
    ProjectPair,
    evaluate_pair,
    pair_files,
)

# ---- case_study_report ----
from .case_study_report import (
    CaseItem,
    CaseReport,
    CaseSummary,
    build_case_report,
    generate_case_studies,
    render_project_case_md,
    render_summary_md,
    summarize_cases,
)

__version__ = "0.1.0"

__all__ = [
    "__version__",
    # metrics
    "AggregatedMetrics",
    "Confusion",
    "MetricsResult",
    "RuleKey",
    "aggregate_metrics",
    "evaluate_rulesets",
    "rule_to_key",
    "ruleset_to_keys",
    # evaluator
    "DatasetEvaluation",
    "DatasetEvaluator",
    "PairingReport",
    "ProjectEvaluation",
    "ProjectPair",
    "evaluate_pair",
    "pair_files",
    # case_study_report
    "CaseItem",
    "CaseReport",
    "CaseSummary",
    "build_case_report",
    "generate_case_studies",
    "render_project_case_md",
    "render_summary_md",
    "summarize_cases",
]