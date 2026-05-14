#!/usr/bin/env python3
"""
scripts/run_pipeline.py
=======================
端到端编排脚本：

    Markdown 文档目录
        │
        ▼  Stage 1: extract   →  outputs/extracted/*.json
        ▼  Stage 2: compile   →  outputs/scl/*.scl.yaml
        ▼  Stage 3: scan      →  (占位；待 ArchGuard 接入)
        ▼  Stage 4: evaluate  →  outputs/reports/{*.json, _aggregate.*}
        ▼  Stage 5: case_study→  outputs/reports/{*.case.md, _case_summary.md}

用法
----
完整端到端（含评估）::

    python -m scripts.run_pipeline \
        --docs datasets/docs \
        --gold datasets/golden

仅 extract + compile（无黄金标准时）::

    python -m scripts.run_pipeline --docs datasets/docs --skip-eval --skip-case-study

跳过 scan（默认就跳过，此处仅作示意）::

    python -m scripts.run_pipeline --docs datasets/docs --skip-scan
"""

from __future__ import annotations

import logging
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

import click
import yaml
from rich.console import Console
from rich.table import Table

# 允许从仓库根目录直接执行
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from compiler import (  # noqa: E402
    LoaderError,
    RuleMapper,
    compile_to_file,
    load_ruleset_from_file,
)
from eval import (  # noqa: E402
    DatasetEvaluator,
    generate_case_studies,
)
from extractor import RuleExtractor  # noqa: E402

console = Console()
logger = logging.getLogger("run_pipeline")


# ============================================================
# 阶段记录
# ============================================================
@dataclass
class StageResult:
    """单一阶段的执行结果。"""

    name: str
    ok: bool = False
    skipped: bool = False
    duration_sec: float = 0.0
    notes: str = ""
    counts: dict = field(default_factory=dict)
    error: Optional[str] = None

    @property
    def status(self) -> str:
        if self.skipped:
            return "[grey50]SKIP[/]"
        return "[green]OK[/]" if self.ok else "[red]FAIL[/]"


@dataclass
class PipelineResult:
    """整条流水线结果。"""

    stages: List[StageResult] = field(default_factory=list)
    total_duration_sec: float = 0.0

    def add(self, s: StageResult) -> None:
        self.stages.append(s)

    @property
    def ok(self) -> bool:
        return all(s.ok or s.skipped for s in self.stages)


# ============================================================
# 辅助
# ============================================================
def _setup_logging(verbose: bool) -> None:
    level = "DEBUG" if verbose else "INFO"
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )


def _load_settings() -> dict:
    cfg = _REPO_ROOT / "config" / "settings.yaml"
    if not cfg.exists():
        return {}
    try:
        with cfg.open("r", encoding="utf-8") as fp:
            return yaml.safe_load(fp) or {}
    except (OSError, yaml.YAMLError):
        return {}


def _resolve_path(
    cli_value: Optional[Path], settings: dict, key: str, default: str,
) -> Path:
    """统一路径解析：CLI > settings.paths.<key> > 默认。"""
    if cli_value is not None:
        return cli_value
    rel = ((settings.get("paths") or {}).get(key, default))
    p = Path(rel)
    if p.is_absolute():
        return p
    root = (settings.get("project") or {}).get("root")
    base = Path(root) if root else _REPO_ROOT
    return base / p


# ============================================================
# Stage 实现
# ============================================================
def stage_extract(
    docs_dir: Path,
    extracted_dir: Path,
    *,
    continue_on_error: bool,
) -> StageResult:
    s = StageResult(name="extract")
    t0 = time.time()

    files = sorted(p for p in docs_dir.glob("*.md") if p.is_file())
    if not files:
        s.skipped = True
        s.notes = f"no .md files under {docs_dir}"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][extract] skipped: {s.notes}[/]")
        return s

    succeeded = 0
    failed = 0
    total_rules = 0

    extracted_dir.mkdir(parents=True, exist_ok=True)

    with RuleExtractor.from_default_config() as ex:
        # 覆盖输出目录
        ex.settings.setdefault("paths", {})["extracted_json_dir"] = str(extracted_dir)

        for f in files:
            console.print(f"  [extract] {f.name}")
            try:
                result = ex.extract_from_file(f, save=True)
            except Exception as e:  # noqa: BLE001
                logger.exception("extract failed on %s", f)
                failed += 1
                if not continue_on_error:
                    s.error = f"{f.name}: {e}"
                    s.ok = False
                    s.duration_sec = time.time() - t0
                    s.counts = {"succeeded": succeeded, "failed": failed,
                                "total": len(files)}
                    return s
                continue

            if result.success:
                succeeded += 1
                total_rules += result.num_rules
            else:
                failed += 1
                console.print(f"    [red]✗ {result.error_message}[/]")
                if not continue_on_error:
                    s.error = f"{f.name}: {result.error_message}"
                    s.ok = False
                    s.duration_sec = time.time() - t0
                    s.counts = {"succeeded": succeeded, "failed": failed,
                                "total": len(files)}
                    return s

    s.ok = (failed == 0)
    s.duration_sec = time.time() - t0
    s.counts = {
        "succeeded": succeeded,
        "failed": failed,
        "total": len(files),
        "total_rules": total_rules,
    }
    return s


def stage_compile(
    extracted_dir: Path,
    scl_dir: Path,
    *,
    strict: bool,
    settings: dict,
    continue_on_error: bool,
) -> StageResult:
    s = StageResult(name="compile")
    t0 = time.time()

    files = sorted(p for p in extracted_dir.glob("*.json") if p.is_file())
    if not files:
        s.skipped = True
        s.notes = f"no .json files under {extracted_dir}"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][compile] skipped: {s.notes}[/]")
        return s

    scl_dir.mkdir(parents=True, exist_ok=True)
    succeeded = 0
    failed = 0
    rules_out_total = 0

    for f in files:
        console.print(f"  [compile] {f.name}")
        try:
            loaded = load_ruleset_from_file(f, strict=strict)
        except LoaderError as e:
            failed += 1
            console.print(f"    [red]✗ load: {e}[/]")
            if not continue_on_error:
                s.error = f"{f.name}: {e}"
                s.ok = False
                s.duration_sec = time.time() - t0
                s.counts = {"succeeded": succeeded, "failed": failed,
                            "total": len(files)}
                return s
            continue

        mapper = RuleMapper.from_settings(settings)
        scl_rules, _report = mapper.map_rule_set(loaded.rule_set)
        if not scl_rules:
            failed += 1
            console.print("    [red]✗ no rule mapped[/]")
            if not continue_on_error:
                s.error = f"{f.name}: no rule mapped"
                s.ok = False
                s.duration_sec = time.time() - t0
                s.counts = {"succeeded": succeeded, "failed": failed,
                            "total": len(files)}
                return s
            continue

        try:
            scl_path, _ = compile_to_file(
                scl_rules,
                output_dir=scl_dir,
                project=loaded.rule_set.project or f.stem,
            )
        except OSError as e:
            failed += 1
            console.print(f"    [red]✗ write: {e}[/]")
            if not continue_on_error:
                s.error = f"{f.name}: {e}"
                s.ok = False
                s.duration_sec = time.time() - t0
                s.counts = {"succeeded": succeeded, "failed": failed,
                            "total": len(files)}
                return s
            continue

        succeeded += 1
        rules_out_total += len(scl_rules)
        console.print(f"    → {scl_path}")

    s.ok = (failed == 0)
    s.duration_sec = time.time() - t0
    s.counts = {
        "succeeded": succeeded,
        "failed": failed,
        "total": len(files),
        "rules_out": rules_out_total,
    }
    return s


def stage_scan() -> StageResult:
    """Scan 阶段占位 —— 等 ArchGuard 接入后再实现。"""
    s = StageResult(name="scan", skipped=True)
    s.notes = "ArchGuard scan not wired up yet; placeholder."
    console.print("[grey50][scan] skipped (ArchGuard placeholder).[/]")
    return s


def stage_evaluate(
    extracted_dir: Path,
    gold_dir: Path,
    reports_dir: Path,
) -> StageResult:
    s = StageResult(name="evaluate")
    t0 = time.time()

    if not gold_dir.exists() or not gold_dir.is_dir():
        s.skipped = True
        s.notes = f"gold dir missing: {gold_dir}"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][evaluate] skipped: {s.notes}[/]")
        return s
    if not extracted_dir.exists() or not extracted_dir.is_dir():
        s.skipped = True
        s.notes = f"pred dir missing: {extracted_dir}"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][evaluate] skipped: {s.notes}[/]")
        return s

    try:
        ev = DatasetEvaluator.from_default_config()
        result = ev.run(
            pred_dir=extracted_dir,
            gold_dir=gold_dir,
            output_dir=reports_dir,
            save=True,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("evaluate failed")
        s.error = str(e)
        s.duration_sec = time.time() - t0
        return s

    s.ok = True
    s.duration_sec = time.time() - t0
    g = (result.aggregated.by_category.get("global", {}) if result.aggregated else {})
    s.counts = {
        "matched": len(result.pairing.matched),
        "only_pred": len(result.pairing.only_pred),
        "only_gold": len(result.pairing.only_gold),
        "micro_p": g.get("micro_p"),
        "micro_r": g.get("micro_r"),
        "micro_f": g.get("micro_f"),
    }
    return s


def stage_case_study(
    reports_dir: Path,
    extracted_dir: Path,
    gold_dir: Path,
) -> StageResult:
    s = StageResult(name="case_study")
    t0 = time.time()

    if not reports_dir.exists() or not reports_dir.is_dir():
        s.skipped = True
        s.notes = f"reports dir missing: {reports_dir}"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][case_study] skipped: {s.notes}[/]")
        return s
    if not (extracted_dir.is_dir() and gold_dir.is_dir()):
        s.skipped = True
        s.notes = "extracted_dir or gold_dir missing"
        s.duration_sec = time.time() - t0
        console.print(f"[yellow][case_study] skipped: {s.notes}[/]")
        return s

    try:
        reports, summary = generate_case_studies(
            reports_dir=reports_dir,
            extracted_dir=extracted_dir,
            gold_dir=gold_dir,
        )
    except Exception as e:  # noqa: BLE001
        logger.exception("case_study failed")
        s.error = str(e)
        s.duration_sec = time.time() - t0
        return s

    s.ok = True
    s.duration_sec = time.time() - t0
    s.counts = {
        "projects": len(reports),
        "total_cases": summary.total_items,
        "top_pattern": (
            summary.pattern_counts.most_common(1)[0][0]
            if summary.pattern_counts else "n/a"
        ),
    }
    return s


# ============================================================
# 汇总
# ============================================================
def _render_pipeline_summary(result: PipelineResult) -> Table:
    table = Table(title="Pipeline Summary", show_lines=False)
    table.add_column("stage")
    table.add_column("status", justify="center")
    table.add_column("duration(s)", justify="right")
    table.add_column("details", overflow="fold")

    for s in result.stages:
        details_parts: List[str] = []
        if s.counts:
            details_parts.append(", ".join(f"{k}={v}" for k, v in s.counts.items()))
        if s.notes:
            details_parts.append(s.notes)
        if s.error:
            details_parts.append(f"[red]error: {s.error}[/]")
        table.add_row(
            s.name, s.status, f"{s.duration_sec:.2f}",
            " | ".join(details_parts) or "-",
        )

    return table


# ============================================================
# CLI
# ============================================================
@click.command(
    name="run_pipeline",
    help="End-to-end pipeline: extract → compile → (scan) → evaluate → case study.",
)
@click.option(
    "--docs", "docs_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("datasets/docs"),
    show_default=True, help="Markdown documents directory.",
)
@click.option(
    "--gold", "gold_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=Path("datasets/golden"),
    show_default=True, help="Golden standard JSON directory.",
)
@click.option(
    "--extracted", "extracted_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None, help="Extracted JSON output (default from settings).",
)
@click.option(
    "--scl", "scl_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None, help="SCL output directory (default from settings).",
)
@click.option(
    "--reports", "reports_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None, help="Reports output directory (default from settings).",
)
@click.option("--skip-extract", is_flag=True, default=False)
@click.option("--skip-compile", is_flag=True, default=False)
@click.option("--skip-scan", is_flag=True, default=True,
              help="Default true (ArchGuard placeholder).")
@click.option("--skip-eval", is_flag=True, default=False)
@click.option("--skip-case-study", is_flag=True, default=False)
@click.option("--strict/--lenient", default=True, show_default=True,
              help="Compile-stage JSON validation strictness.")
@click.option("--continue-on-error", is_flag=True, default=False)
@click.option("-v", "--verbose", is_flag=True, default=False)
def main(
    docs_dir: Path,
    gold_dir: Path,
    extracted_dir: Optional[Path],
    scl_dir: Optional[Path],
    reports_dir: Optional[Path],
    skip_extract: bool,
    skip_compile: bool,
    skip_scan: bool,
    skip_eval: bool,
    skip_case_study: bool,
    strict: bool,
    continue_on_error: bool,
    verbose: bool,
) -> None:
    _setup_logging(verbose)
    settings = _load_settings()

    # 路径解析
    extracted_dir_p = _resolve_path(
        extracted_dir, settings, "extracted_json_dir", "outputs/extracted",
    )
    scl_dir_p = _resolve_path(
        scl_dir, settings, "compiled_scl_dir", "outputs/scl",
    )
    reports_dir_p = _resolve_path(
        reports_dir, settings, "reports_dir", "outputs/reports",
    )

    console.print("[bold]run_pipeline[/]")
    console.print(f"  docs       : {docs_dir}")
    console.print(f"  gold       : {gold_dir}")
    console.print(f"  extracted  : {extracted_dir_p}")
    console.print(f"  scl        : {scl_dir_p}")
    console.print(f"  reports    : {reports_dir_p}")
    console.print(
        f"  stages     : "
        f"extract={'-' if skip_extract else '✓'} "
        f"compile={'-' if skip_compile else '✓'} "
        f"scan={'-' if skip_scan else '✓'} "
        f"eval={'-' if skip_eval else '✓'} "
        f"case_study={'-' if skip_case_study else '✓'}"
    )
    console.print()

    result = PipelineResult()
    t_total = time.time()

    # Stage 1: extract
    if skip_extract:
        result.add(StageResult(name="extract", skipped=True, notes="--skip-extract"))
    else:
        if not docs_dir.exists():
            console.print(f"[red]docs dir not found: {docs_dir}[/]")
            sys.exit(2)
        result.add(stage_extract(
            docs_dir, extracted_dir_p,
            continue_on_error=continue_on_error,
        ))
        if not result.stages[-1].ok and not result.stages[-1].skipped \
                and not continue_on_error:
            _finalize(result, t_total)
            sys.exit(1)

    # Stage 2: compile
    if skip_compile:
        result.add(StageResult(name="compile", skipped=True, notes="--skip-compile"))
    else:
        result.add(stage_compile(
            extracted_dir_p, scl_dir_p,
            strict=strict, settings=settings,
            continue_on_error=continue_on_error,
        ))
        if not result.stages[-1].ok and not result.stages[-1].skipped \
                and not continue_on_error:
            _finalize(result, t_total)
            sys.exit(1)

    # Stage 3: scan (placeholder)
    if skip_scan:
        result.add(StageResult(name="scan", skipped=True,
                               notes="ArchGuard placeholder"))
    else:
        result.add(stage_scan())

    # Stage 4: evaluate
    if skip_eval:
        result.add(StageResult(name="evaluate", skipped=True, notes="--skip-eval"))
    else:
        result.add(stage_evaluate(extracted_dir_p, gold_dir, reports_dir_p))

    # Stage 5: case study
    if skip_case_study:
        result.add(StageResult(name="case_study", skipped=True,
                               notes="--skip-case-study"))
    else:
        result.add(stage_case_study(reports_dir_p, extracted_dir_p, gold_dir))

    _finalize(result, t_total)
    sys.exit(0 if result.ok else 1)


def _finalize(result: PipelineResult, t_start: float) -> None:
    result.total_duration_sec = time.time() - t_start
    console.print()
    console.print(_render_pipeline_summary(result))
    console.print(
        f"[bold]Total duration:[/] {result.total_duration_sec:.2f}s "
        f"| overall={'[green]OK[/]' if result.ok else '[red]FAIL[/]'}"
    )


if __name__ == "__main__":  # pragma: no cover
    main()