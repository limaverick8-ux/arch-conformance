#!/usr/bin/env python3
"""
scripts/run_extract.py
======================
批量执行规约提取：

    Markdown 文档（datasets/docs/*.md）
        │
        ▼  extractor.RuleExtractor
        ▼
    outputs/extracted/<project>.json

用法
----
单文件::

    python -m scripts.run_extract --input datasets/docs/petclinic.md

整个目录::

    python -m scripts.run_extract --input datasets/docs

更换输出目录 / 关闭落盘 / 失败继续::

    python -m scripts.run_extract \
        --input datasets/docs \
        --output outputs/extracted \
        --continue-on-error
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import List

import click
from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table

# 允许从仓库根目录 `python -m scripts.run_extract` 调用
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from extractor import ExtractionResult, RuleExtractor  # noqa: E402


console = Console()
logger = logging.getLogger("run_extract")


# ============================================================
# 辅助
# ============================================================
def _collect_inputs(path: Path) -> List[Path]:
    """按文件 / 目录展开为 .md 文件列表。"""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(p for p in path.glob("*.md") if p.is_file())
    raise click.BadParameter(f"path not found: {path}")


def _setup_logging(verbose: bool) -> None:
    level = "DEBUG" if verbose else "INFO"
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )


def _summarize_results(results: List[ExtractionResult]) -> Table:
    table = Table(title="Extraction Summary", show_lines=False)
    table.add_column("status", justify="center")
    table.add_column("file", overflow="fold")
    table.add_column("rules", justify="right")
    table.add_column("attempts", justify="right")
    table.add_column("duration(s)", justify="right")
    table.add_column("output", overflow="fold")

    for r in results:
        status = "[green]OK[/]" if r.success else "[red]FAIL[/]"
        src = (
            r.parsed_document.source_path
            if r.parsed_document and r.parsed_document.source_path
            else "<inline>"
        )
        rules = str(r.num_rules) if r.rule_set else "-"
        attempts = str(len(r.attempts))
        duration = f"{r.total_duration_sec:.2f}"
        output = str(r.output_path) if r.output_path else "-"
        table.add_row(status, src, rules, attempts, duration, output)

    return table


# ============================================================
# CLI
# ============================================================
@click.command(
    name="run_extract",
    help="Batch extract architectural rules from Markdown documents.",
)
@click.option(
    "--input", "-i", "input_path",
    type=click.Path(exists=True, path_type=Path),
    default=Path("datasets/docs"),
    show_default=True,
    help="Markdown file or directory containing *.md files.",
)
@click.option(
    "--output", "-o", "output_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Output directory (defaults to settings.paths.extracted_json_dir).",
)
@click.option(
    "--no-save",
    is_flag=True,
    default=False,
    help="Run pipeline but do not write JSON files.",
)
@click.option(
    "--continue-on-error",
    is_flag=True,
    default=False,
    help="Keep processing remaining files on failure.",
)
@click.option(
    "--verbose", "-v",
    is_flag=True,
    default=False,
    help="Enable DEBUG-level logging.",
)
@click.option(
    "--dry-run",
    is_flag=True,
    default=False,
    help="Print the list of inputs and exit (no LLM calls).",
)
def main(
    input_path: Path,
    output_dir: "Path | None",
    no_save: bool,
    continue_on_error: bool,
    verbose: bool,
    dry_run: bool,
) -> None:
    _setup_logging(verbose)

    # ---- 收集输入 ----
    files = _collect_inputs(input_path)
    if not files:
        console.print(f"[yellow]No Markdown files found under:[/] {input_path}")
        sys.exit(2)

    console.print(
        f"[bold]run_extract[/] | inputs={len(files)} "
        f"| save={'no' if no_save else 'yes'}"
    )
    for f in files:
        console.print(f"  • {f}")

    if dry_run:
        console.print("[cyan]--dry-run set; exiting without LLM calls.[/]")
        return

    # ---- 构造 RuleExtractor ----
    extractor = RuleExtractor.from_default_config()

    # 可选覆盖输出目录：临时把 settings.paths.extracted_json_dir 改写
    if output_dir is not None:
        paths_cfg = extractor.settings.setdefault("paths", {})
        paths_cfg["extracted_json_dir"] = str(output_dir)

    results: List[ExtractionResult] = []
    failures = 0

    # ---- 主循环 ----
    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:
        task = progress.add_task("Extracting", total=len(files))

        try:
            for f in files:
                progress.update(task, description=f"Extracting {f.name}")
                try:
                    result = extractor.extract_from_file(f, save=not no_save)
                except Exception as e:  # noqa: BLE001 — 安全网
                    logger.exception("Unhandled error on %s", f)
                    failures += 1
                    if not continue_on_error:
                        console.print(f"[red]Aborting due to error: {e}[/]")
                        sys.exit(1)
                    progress.advance(task)
                    continue

                results.append(result)
                if not result.success:
                    failures += 1
                    console.print(
                        f"[red]✗[/] {f.name}: {result.error_message or 'unknown'}"
                    )
                    if not continue_on_error:
                        console.print(
                            "[red]Aborting; rerun with --continue-on-error to skip.[/]"
                        )
                        sys.exit(1)
                progress.advance(task)
        finally:
            extractor.close()

    # ---- 汇总 ----
    console.print()
    console.print(_summarize_results(results))
    console.print(
        f"[bold]Done.[/] success={len(results) - failures} "
        f"failures={failures} total={len(files)}"
    )

    sys.exit(0 if failures == 0 else 1)


if __name__ == "__main__":  # pragma: no cover
    main()