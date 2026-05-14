"""
compiler
========
"JSON 规约 → ArchGuard SCL 规则文件"包。

子模块结构
----------
* pattern_generator.py — 层名/包名 → 正则
* json_loader.py        — JSON → RuleSet（复用 extractor.validator）
* rule_mapper.py        — RuleSet → List[SclRule]
* scl_writer.py         — List[SclRule] → SCL YAML 文件

典型用法
--------
端到端::

    from compiler import (
        load_ruleset_from_file, RuleMapper, compile_to_file,
    )

    loaded = load_ruleset_from_file("outputs/extracted/petclinic.json")
    scl_rules, mapping_report = RuleMapper().map_rule_set(loaded.rule_set)
    path, _ = compile_to_file(
        scl_rules,
        output_dir="outputs/scl",
        project=loaded.rule_set.project,
    )

或一行调用::

    from compiler import compile_rule_set_to_file
    out_path = compile_rule_set_to_file(rule_set, output_dir="outputs/scl")
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

# ---- pattern_generator ----
from .pattern_generator import (
    BUILTIN_LAYER_PATTERNS,
    DEFAULT_LAYER_TEMPLATE,
    PatternGenerationError,
    PatternKind,
    build_layer_pattern_map,
    compile_to_regex,
    layer_to_pattern,
    looks_like_java_package,
    overrides_from_settings,
    package_to_pattern,
    validate_regex,
)

# ---- json_loader ----
from .json_loader import (
    LoaderError,
    LoadResult,
    load,
    load_all_in_directory,
    load_ruleset_from_dict,
    load_ruleset_from_file,
    load_ruleset_from_str,
)

# ---- rule_mapper ----
from .rule_mapper import (
    MappingIssue,
    MappingReport,
    RuleMapper,
    SclRule,
    map_rule_set,
)

# ---- scl_writer ----
from .scl_writer import (
    GENERATOR_TAG,
    SCL_SCHEMA_VERSION,
    build_scl_document,
    compile_to_file,
    default_output_path,
    dumps_scl,
    write_scl,
)

# 项目内 RuleSet 类型仅用于一站式封装的类型注解
from extractor.schema import RuleSet


__version__ = "0.1.0"


# ============================================================
# 一站式便捷封装
# ============================================================
def compile_rule_set_to_file(
    rule_set: RuleSet,
    *,
    output_dir: Union[str, Path],
    settings: Optional[Dict[str, Any]] = None,
    extra_metadata: Optional[Dict[str, Any]] = None,
) -> Tuple[Path, str, MappingReport]:
    """
    RuleSet → SclRule → SCL YAML 文件，一行串联三步。

    返回 ``(path, yaml_text, mapping_report)``。

    FIX #5: 补充返回值类型注解，便于 IDE 推断与调用方解构。
    """
    mapper = RuleMapper.from_settings(settings)
    scl_rules, report = mapper.map_rule_set(rule_set)
    path, text = compile_to_file(
        scl_rules,
        output_dir=output_dir,
        project=rule_set.project,
        extra_metadata=extra_metadata,
    )
    return path, text, report


__all__ = [
    "__version__",
    # pattern_generator
    "BUILTIN_LAYER_PATTERNS",
    "DEFAULT_LAYER_TEMPLATE",
    "PatternGenerationError",
    "PatternKind",
    "build_layer_pattern_map",
    "compile_to_regex",
    "layer_to_pattern",
    "looks_like_java_package",
    "overrides_from_settings",
    "package_to_pattern",
    "validate_regex",
    # json_loader
    "LoaderError",
    "LoadResult",
    "load",
    "load_all_in_directory",
    "load_ruleset_from_dict",
    "load_ruleset_from_file",
    "load_ruleset_from_str",
    # rule_mapper
    "MappingIssue",
    "MappingReport",
    "RuleMapper",
    "SclRule",
    "map_rule_set",
    # scl_writer
    "GENERATOR_TAG",
    "SCL_SCHEMA_VERSION",
    "build_scl_document",
    "compile_to_file",
    "default_output_path",
    "dumps_scl",
    "write_scl",
    # one-shot
    "compile_rule_set_to_file",
]