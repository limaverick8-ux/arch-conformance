#!/usr/bin/env python3
"""
scripts/run_compile.py
======================
批量编译 JSON 规则为 ArchGuard SCL YAML：

    outputs/extracted/*.json
        │
        ▼  compiler.json_loader  →  RuleSet
        ▼  compiler.RuleMapper   →  List[SclRule]
        ▼  compiler.scl_writer   →  YAML
        ▼
    outputs/scl/<project>.scl.yaml

用法
----
单文件::

    python -m scripts.run_compile --input outputs/extracted/petclinic.json

整个目录（默认 outputs/extracted）::

    python -m scripts.run_compile

更换输出目录 / 宽松校验 / 失败继续::

    python -m scripts.run_compile \
        --input outputs/extracted \
        --output outputs/scl \
        --lenient --continue-on-error
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import click
import yaml
from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Table

# 允许从仓库根目录 `python -m scripts.run_compile` 调用
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from compiler import (  # noqa: E402
    LoaderError,
    MappingReport,
    RuleMapper,
    compile_to_file,
    load_ruleset_from_file,
)


console = Console()
logger = logging.getLogger("run_compile")


# ============================================================
# 辅助
# ============================================================
def _setup_logging(verbose: bool) -> None:
    level = "DEBUG" if verbose else "INFO"
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )


def _collect_inputs(path: Path) -> List[Path]:
    """按文件 / 目录展开为 .json 文件列表。"""
    if path.is_file():
        return [path]
    if path.is_dir():
        return sorted(p for p in path.glob("*.json") if p.is_file())
    raise click.BadParameter(f"path not found: {path}")


def _load_settings() -> dict:
    """加载 settings.yaml；失败则返回空 dict 不阻断。"""
    cfg_path = _REPO_ROOT / "config" / "settings.yaml"
    if not cfg_path.exists():
        return {}
    try:
        with cfg_path.open("r", encoding="utf-8") as fp:
            return yaml.safe_load(fp) or {}
    except (OSError, yaml.YAMLError) as e:
        logger.warning("Failed to read settings.yaml: %s", e)
        return {}


def _resolve_output_dir(
    cli_override: Optional[Path],
    settings: dict,
) -> Path:
    """决定 SCL 输出目录：CLI > settings.paths.compiled_scl_dir > 默认。"""
    if cli_override is not None:
        return cli_override
    rel = ((settings.get("paths") or {}).get("compiled_scl_dir", "outputs/scl"))
    p = Path(rel)
    if p.is_absolute():
        return p
    root = (settings.get("project") or {}).get("root")
    base = Path(root) if root else _REPO_ROOT
    return base / p


# ============================================================
# 单文件流程
# ============================================================
def _compile_one(
    src: Path,
    output_dir: Path,
    *,
    strict: bool,
    settings: dict,
) -> Tuple[bool, Optional[Path], Optional[MappingReport], Optional[str]]:
    """
    返回 (success, scl_path, mapping_report, error_message)。
    """
    try:
        loaded = load_ruleset_from_file(src, strict=strict)
    except LoaderError as e:
        return False, None, None, f"load error: {e}"

    mapper = RuleMapper.from_settings(settings)
    scl_rules, report = mapper.map_rule_set(loaded.rule_set)

    if not scl_rules:
        return False, None, report, "no rule mapped (0 SCL rules)"

    try:
        scl_path, _ = compile_to_file(
            scl_rules,
            output_dir=output_dir,
            project=loaded.rule_set.project or src.stem,
        )
    except OSError as e:
        return False, None, report, f"write error: {e}"

    return True, scl_path, report, None


# ============================================================
# 汇总表
# ============================================================
def _build_summary(rows: List[dict]) -> Table:
    table = Table(title="Compilation Summary", show_lines=False)
    table.add_column("status", justify="center")
    table.add_column("input", overflow="fold")
    table.add_column("rules_in", justify="right")
    table.add_column("rules_out", justify="right")
    table.add_column("skipped", justify="right")
    table.add_column("warn", justify="right")
    table.add_column("scl_output", overflow="fold")

    for r in rows:
        status = "[green]OK[/]" if r["ok"] else "[red]FAIL[/]"
        table.add_row(
            status,
            str(r["src"]),
            str(r.get("rules_in", "-")),
            str(r.get("rules_out", "-")),
            str(r.get("skipped", "-")),
            str(r.get("warnings", "-")),
            str(r.get("scl") or r.get("error") or "-"),
        )
    return table


# ============================================================
# CLI
# ============================================================
@click.command(
    name="run_compile",
    help="Batch compile extracted JSON rules into ArchGuard SCL YAML.",
)
@click.option(
    "--input", "-i", "input_path",
    type=click.Path(exists=True, path_type=Path),
    default=Path("outputs/extracted"),
    show_default=True,
    help="JSON file or directory containing *.json rule sets.",
)
@click.option(
    "--output", "-o", "output_dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Output directory (defaults to settings.paths.compiled_scl_dir).",
)
@click.option(
    "--strict/--lenient",
    default=True,
    show_default=True,
    help="Strict JSON schema validation (--strict) or best-effort (--lenient).",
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
def main(
    input_path: Path,
    output_dir: Optional[Path],
    strict: bool,
    continue_on_error: bool,
    verbose: bool,
) -> None:
    _setup_logging(verbose)
    settings = _load_settings()

    files = _collect_inputs(input_path)
    if not files:
        console.print(f"[yellow]No JSON files found under:[/] {input_path}")
        sys.exit(2)

    out_dir = _resolve_output_dir(output_dir, settings)
    out_dir.mkdir(parents=True, exist_ok=True)

    console.print(
        f"[bold]run_compile[/] | inputs={len(files)} | "
        f"strict={strict} | output={out_dir}"
    )
    for f in files:
        console.print(f"  • {f}")

    rows: List[dict] = []
    failures = 0

    with Progress(
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TextColumn("{task.completed}/{task.total}"),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    ) as progress:
        task = progress.add_task("Compiling", total=len(files))

        for f in files:
            progress.update(task, description=f"Compiling {f.name}")

            try:
                ok, scl_path, report, err = _compile_one(
                    f, out_dir, strict=strict, settings=settings,
                )
            except Exception as e:  # noqa: BLE001 — 安全网
                logger.exception("Unhandled error on %s", f)
                ok, scl_path, report, err = False, None, None, str(e)

            row = {
                "ok": ok,
                "src": f,
                "rules_in": (report.total_input if report else None),
                "rules_out": (report.total_output if report else None),
                "skipped": (report.skipped if report else None),
                "warnings": (len(report.warnings) if report else None),
                "scl": (str(scl_path) if scl_path else None),
                "error": err,
            }
            rows.append(row)

            if not ok:
                failures += 1
                console.print(f"[red]✗[/] {f.name}: {err}")
                if not continue_on_error:
                    console.print(
                        "[red]Aborting; rerun with --continue-on-error to skip.[/]"
                    )
                    console.print(_build_summary(rows))
                    sys.exit(1)

            progress.advance(task)

    console.print()
    console.print(_build_summary(rows))
    console.print(
        f"[bold]Done.[/] success={len(rows) - failures} "
        f"failures={failures} total={len(files)}"
    )

    sys.exit(0 if failures == 0 else 1)


if __name__ == "__main__":  # pragma: no cover
    main()