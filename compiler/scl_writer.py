"""
compiler.scl_writer
===================
把 :class:`compiler.rule_mapper.SclRule` 列表序列化为 ArchGuard SCL
（YAML 格式）。

SCL 文件结构（本项目采用的方言）::

    schema_version: "0.1"
    project: spring-petclinic
    generated_at: "2026-05-14T02:57:00Z"
    generator: "dongsql-arch-conformance/0.1.0"
    stats:
      total: 3
      allow: 1
      deny: 2

    rules:
      - id: layer-controller-deny-repository
        kind: layer
        action: deny
        pattern:
          caller: ".*\\.controller(\\..*)?"
          callee: ".*\\.repository(\\..*)?"
        labels:
          caller: controller
          callee: repository
        description: "controller 不能直接调用 repository"
        source_index: 2

设计要点
--------
* **保留写入顺序**：使用 ``yaml.safe_dump(..., sort_keys=False)``，便于人工
  diff/review。
* **块式风格**：``default_flow_style=False``，确保 YAML 是多行块式，不会被
  压缩成行内 dict/list。
* **UTF-8 + allow_unicode**：中文 description 不会被转义为 ``\\uXXXX``。
* **可注入时间**：``write_*`` 允许传入 ``now`` 便于单测复现。
* **自动统计**：根据 action 自动汇总 allow/deny 计数。
"""

from __future__ import annotations

import datetime as _dt
import logging
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple, Union

import yaml

from .rule_mapper import SclRule

logger = logging.getLogger(__name__)


# ============================================================
# 常量
# ============================================================
SCL_SCHEMA_VERSION: str = "0.1"
GENERATOR_TAG: str = "dongsql-arch-conformance/0.1.0"


# ============================================================
# YAML 内部约定：让 PyYAML 输出我们想要的多行块式风格
# ============================================================
def _str_presenter(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    """
    自定义字符串呈现：
      * 含换行 → 块式 ``|``；
      * 含正则特殊字符或冒号等 → 双引号；
      * 其余 → 默认（裸字符串）。
    避免 PyYAML 把 ``.*\\.controller(\\..*)?`` 这种正则用裸串输出后引发歧义。
    """
    if "\n" in data:
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style="|")
    # 含特殊字符则强制双引号
    if any(ch in data for ch in ":#{}[],&*!?<>|\\\""):
        return dumper.represent_scalar("tag:yaml.org,2002:str", data, style='"')
    return dumper.represent_scalar("tag:yaml.org,2002:str", data)


class _OrderedDumper(yaml.SafeDumper):
    """SafeDumper 的子类，确保 dict 顺序被保留。"""


_OrderedDumper.add_representer(str, _str_presenter)
# FIX #6: 把 OrderedDict representer 在模块级一次性注册，避免每次
# dumps_scl 调用时重复 add_representer 污染全局 Dumper。
_OrderedDumper.add_representer(
    OrderedDict,
    lambda dumper, data: dumper.represent_dict(data.items()),
)


# ============================================================
# 内部：SclRule → OrderedDict（保证字段顺序）
# ============================================================
def _rule_to_ordered(rule: SclRule) -> "OrderedDict[str, Any]":
    d: "OrderedDict[str, Any]" = OrderedDict()
    d["id"] = rule.id
    d["kind"] = rule.kind
    d["action"] = rule.action
    d["pattern"] = OrderedDict([
        ("caller", rule.caller_pattern),
        ("callee", rule.callee_pattern),
    ])
    d["labels"] = OrderedDict([
        ("caller", rule.caller_label),
        ("callee", rule.callee_label),
    ])
    if rule.description:
        d["description"] = rule.description
    if rule.source_rule_index >= 0:
        d["source_index"] = rule.source_rule_index
    return d


def _compute_stats(rules: Iterable[SclRule]) -> Dict[str, int]:
    total = 0
    allow = 0
    deny = 0
    for r in rules:
        total += 1
        if r.action == "allow":
            allow += 1
        elif r.action == "deny":
            deny += 1
    return {"total": total, "allow": allow, "deny": deny}


def _utc_isoformat(now: Optional[_dt.datetime] = None) -> str:
    """生成 ISO-8601 UTC 时间戳，秒级精度，末尾 'Z'。

    FIX #7: 对 naive datetime 显式视为 UTC（保留旧行为），但加 docstring
    告知调用方；以便测试 / 复现实验时可注入固定时间戳。
    """
    dt = now or _dt.datetime.now(tz=_dt.timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return (
        dt.astimezone(_dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


# ============================================================
# 字典化与字符串化
# ============================================================
def build_scl_document(
    rules: List[SclRule],
    *,
    project: Optional[str] = None,
    generated_at: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> "OrderedDict[str, Any]":
    """
    生成 SCL YAML 对应的 Python 数据结构（OrderedDict）。

    本函数不做任何 IO，便于：
      * 单元测试断言；
      * 复用相同结构以输出 JSON / 其它格式。
    """
    doc: "OrderedDict[str, Any]" = OrderedDict()
    doc["schema_version"] = SCL_SCHEMA_VERSION
    if project:
        doc["project"] = project
    doc["generated_at"] = generated_at or _utc_isoformat()
    doc["generator"] = GENERATOR_TAG
    doc["stats"] = _compute_stats(rules)
    if extra_metadata:
        # 在不覆盖关键键的前提下追加扩展元数据
        for k, v in extra_metadata.items():
            if k not in doc:
                doc[k] = v
    doc["rules"] = [_rule_to_ordered(r) for r in rules]
    return doc


def dumps_scl(
    rules: List[SclRule],
    *,
    project: Optional[str] = None,
    generated_at: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    add_header_comment: bool = True,
) -> str:
    """
    把 SclRule 列表序列化为 YAML 字符串。
    """
    doc = build_scl_document(
        rules,
        project=project,
        generated_at=generated_at,
        extra_metadata=extra_metadata,
    )

    # FIX #6 续：representer 已在模块级注册，此处不再重复 add_representer。
    yaml_str = yaml.dump(
        doc,
        Dumper=_OrderedDumper,
        default_flow_style=False,
        sort_keys=False,
        allow_unicode=True,
        width=120,
        indent=2,
    )

    if add_header_comment:
        header = (
            "# ============================================================\n"
            f"# ArchGuard SCL Rules (generated by {GENERATOR_TAG})\n"
            "#   Do NOT edit by hand; regenerate via scripts/run_compile.py\n"
            "# ============================================================\n"
        )
        yaml_str = header + yaml_str

    return yaml_str


# ============================================================
# 写文件
# ============================================================
def write_scl(
    rules: List[SclRule],
    output_path: Union[str, Path],
    *,
    project: Optional[str] = None,
    generated_at: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    add_header_comment: bool = True,
    overwrite: bool = True,
) -> Path:
    """
    把 SclRule 列表写入 YAML 文件。

    参数
    ----
    rules : 待写入的规则列表。
    output_path : 目标路径；若不存在则自动创建父目录。
    project / generated_at / extra_metadata : 元数据透传。
    add_header_comment : 文件首部是否插入"自动生成"提示。
    overwrite : ``False`` 时若文件已存在则抛 ``FileExistsError``。

    返回
    ----
    实际写入路径。
    """
    p = Path(output_path)
    if p.exists() and not overwrite:
        raise FileExistsError(f"File already exists: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)

    text = dumps_scl(
        rules,
        project=project,
        generated_at=generated_at,
        extra_metadata=extra_metadata,
        add_header_comment=add_header_comment,
    )
    p.write_text(text, encoding="utf-8")
    logger.info(
        "SCL written: %s (rules=%d, project=%s)",
        p, len(rules), project,
    )
    return p


# ============================================================
# 高层便捷：项目名 → 默认输出路径
# ============================================================
def default_output_path(
    output_dir: Union[str, Path],
    project: Optional[str],
    *,
    fallback_stem: str = "rules",
    suffix: str = ".scl.yaml",
) -> Path:
    """
    根据项目名推导默认 SCL 文件路径：``<output_dir>/<slug(project)>.scl.yaml``。
    """
    base = Path(output_dir)
    if project:
        stem = _slug(project)
    else:
        stem = fallback_stem
    return base / f"{stem}{suffix}"


def _slug(text: str) -> str:
    """与 rule_mapper._slug 风格保持一致的轻量 slug。"""
    out: List[str] = []
    prev_dash = False
    for ch in str(text).strip():
        if ch.isalnum() or ch in "._-":
            out.append(ch)
            prev_dash = False
        else:
            if not prev_dash:
                out.append("-")
                prev_dash = True
    s = "".join(out).strip("-_") or "rules"
    return s[:64]


# ============================================================
# 一站式接口：RuleSet → SCL 文件（供 scripts 使用）
# ============================================================
def compile_to_file(
    scl_rules: List[SclRule],
    *,
    output_dir: Union[str, Path],
    project: Optional[str] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    add_header_comment: bool = True,
) -> Tuple[Path, str]:
    """
    便捷封装：根据 ``project`` 推导文件名并写盘，返回 ``(path, yaml_text)``。
    """
    out_path = default_output_path(output_dir, project)
    text = dumps_scl(
        scl_rules,
        project=project,
        extra_metadata=extra_metadata,
        add_header_comment=add_header_comment,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    logger.info("compile_to_file: %s (rules=%d)", out_path, len(scl_rules))
    return out_path, text


__all__ = [
    "SCL_SCHEMA_VERSION",
    "GENERATOR_TAG",
    "build_scl_document",
    "dumps_scl",
    "write_scl",
    "default_output_path",
    "compile_to_file",
]


# ============================================================
# CLI 自检
#   python -m compiler.scl_writer path/to/extracted.json --out outputs/scl
# ============================================================
if __name__ == "__main__":  # pragma: no cover
    import argparse

    from .json_loader import load_ruleset_from_file
    from .rule_mapper import RuleMapper

    parser = argparse.ArgumentParser(description="scl_writer self-test")
    parser.add_argument("path", help="path to extracted JSON")
    parser.add_argument("--out", default="outputs/scl", help="output directory")
    parser.add_argument("--print", action="store_true", help="print YAML to stdout")
    args = parser.parse_args()

    loaded = load_ruleset_from_file(args.path)
    mapper = RuleMapper()
    scl_rules, report = mapper.map_rule_set(loaded.rule_set)

    out_path, text = compile_to_file(
        scl_rules,
        output_dir=args.out,
        project=loaded.rule_set.project,
    )
    print(report.summary())
    print(f"Wrote: {out_path}")
    if args.print:
        print("---")
        print(text)