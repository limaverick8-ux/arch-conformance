"""
tests.test_scl_writer
=====================
``compiler.scl_writer`` 单元测试。

测试覆盖：
* build_scl_document：字段顺序、stats 自动统计、可注入 generated_at
* dumps_scl：YAML round-trip、保留顺序、中文不转义、正则用引号
* write_scl：自动建父目录、overwrite 控制
* default_output_path / compile_to_file 联动
"""

from __future__ import annotations

import datetime as _dt
import sys
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from compiler.rule_mapper import SclRule  # noqa: E402
from compiler.scl_writer import (  # noqa: E402
    GENERATOR_TAG,
    SCL_SCHEMA_VERSION,
    build_scl_document,
    compile_to_file,
    default_output_path,
    dumps_scl,
    write_scl,
)


# ============================================================
# 工具：构造 SclRule
# ============================================================
def _layer_rule(
    *,
    caller="controller",
    callee="repository",
    action="deny",
    description="controller 不能直接调 repository",
    idx=0,
) -> SclRule:
    return SclRule(
        id=f"layer-{caller}-{action}-{callee}",
        kind="layer",
        action=action,
        caller_label=caller,
        caller_pattern=fr".*\.{caller}(\..*)?",
        callee_label=callee,
        callee_pattern=fr".*\.{callee}(\..*)?",
        description=description,
        source_rule_index=idx,
    )


def _pkg_rule(
    *, src="com.example.web", dst="com.example.dao",
    action="deny", idx=1,
) -> SclRule:
    return SclRule(
        id=f"package-{src}-{action}-{dst}",
        kind="package",
        action=action,
        caller_label=src,
        caller_pattern=fr"{src.replace('.', r'\.')}(\..*)?",
        callee_label=dst,
        callee_pattern=fr"{dst.replace('.', r'\.')}(\..*)?",
        description=None,
        source_rule_index=idx,
    )


# ============================================================
# 1. build_scl_document
# ============================================================
class TestBuildDocument:
    def test_field_order(self):
        rules = [_layer_rule()]
        doc = build_scl_document(
            rules,
            project="petclinic",
            generated_at="2026-05-14T00:00:00Z",
        )
        keys = list(doc.keys())
        # 顺序固定：schema_version → project → generated_at → generator → stats → rules
        assert keys == [
            "schema_version", "project", "generated_at",
            "generator", "stats", "rules",
        ]

    def test_metadata(self):
        doc = build_scl_document([_layer_rule()], project="x")
        assert doc["schema_version"] == SCL_SCHEMA_VERSION
        assert doc["generator"] == GENERATOR_TAG
        assert "generated_at" in doc

    def test_stats_counts(self):
        rules = [
            _layer_rule(action="allow"),
            _layer_rule(action="deny"),
            _pkg_rule(action="deny"),
        ]
        doc = build_scl_document(rules)
        assert doc["stats"] == {"total": 3, "allow": 1, "deny": 2}

    def test_rules_serialization_keys(self):
        doc = build_scl_document([_layer_rule()])
        rule = doc["rules"][0]
        assert list(rule.keys()) == [
            "id", "kind", "action",
            "pattern", "labels",
            "description", "source_index",
        ]

    def test_extra_metadata_appended(self):
        doc = build_scl_document(
            [_layer_rule()],
            extra_metadata={"commit": "abc1234"},
        )
        assert doc["commit"] == "abc1234"

    def test_extra_metadata_does_not_override(self):
        doc = build_scl_document(
            [_layer_rule()],
            project="real",
            extra_metadata={"project": "fake"},  # 不应覆盖
        )
        assert doc["project"] == "real"


# ============================================================
# 2. dumps_scl —— YAML 文本
# ============================================================
class TestDumpsScl:
    def test_roundtrip(self):
        rules = [_layer_rule(), _pkg_rule()]
        text = dumps_scl(rules, project="proj",
                         generated_at="2026-05-14T00:00:00Z")
        # 头部注释存在
        assert text.lstrip().startswith("#")
        # 解析回来
        loaded = yaml.safe_load(text)
        assert loaded["schema_version"] == SCL_SCHEMA_VERSION
        assert loaded["project"] == "proj"
        assert loaded["stats"]["total"] == 2
        assert len(loaded["rules"]) == 2

    def test_chinese_not_escaped(self):
        rules = [_layer_rule(description="控制器不能直接调用仓储")]
        text = dumps_scl(rules)
        assert "控制器不能直接调用仓储" in text
        assert "\\u" not in text  # 没有 unicode 转义

    def test_regex_pattern_quoted(self):
        rules = [_layer_rule()]
        text = dumps_scl(rules, project="p")
        # 正则含特殊字符 → PyYAML 应使用双引号包裹
        assert '".*\\\\.controller(\\\\..*)?"' in text or \
               '".*\\.controller(\\..*)?"' in text or \
               'caller: "' in text  # 至少存在引号包裹

    def test_no_header_when_disabled(self):
        text = dumps_scl([_layer_rule()], add_header_comment=False)
        # 第一行应是 yaml 实际内容（schema_version）而非注释
        assert text.lstrip().startswith("schema_version")

    def test_empty_rules(self):
        text = dumps_scl([], project="empty")
        loaded = yaml.safe_load(text)
        assert loaded["stats"] == {"total": 0, "allow": 0, "deny": 0}
        assert loaded["rules"] == []


# ============================================================
# 3. write_scl —— 文件落盘
# ============================================================
class TestWriteFile:
    def test_creates_parent_dir(self, tmp_path: Path):
        out = tmp_path / "deep" / "nested" / "out.scl.yaml"
        path = write_scl([_layer_rule()], out, project="x")
        assert path == out
        assert path.exists()
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert loaded["project"] == "x"

    def test_overwrite_default_true(self, tmp_path: Path):
        out = tmp_path / "out.yaml"
        write_scl([_layer_rule()], out, project="v1")
        write_scl([_layer_rule()], out, project="v2")
        loaded = yaml.safe_load(out.read_text(encoding="utf-8"))
        assert loaded["project"] == "v2"

    def test_overwrite_false_raises(self, tmp_path: Path):
        out = tmp_path / "out.yaml"
        write_scl([_layer_rule()], out)
        with pytest.raises(FileExistsError):
            write_scl([_layer_rule()], out, overwrite=False)


# ============================================================
# 4. default_output_path / compile_to_file
# ============================================================
class TestPathHelpers:
    def test_default_output_path_slug(self, tmp_path: Path):
        p = default_output_path(tmp_path, "spring petclinic v1.0")
        assert p.parent == tmp_path
        # slug 化：保留字母数字 / 点 / 下划线 / 连字符；其它替换为 -
        assert p.name.endswith(".scl.yaml")
        assert " " not in p.name
        assert "spring" in p.name and "petclinic" in p.name

    def test_default_output_path_fallback_stem(self, tmp_path: Path):
        p = default_output_path(tmp_path, None)
        assert p.name == "rules.scl.yaml"

    def test_compile_to_file_writes(self, tmp_path: Path):
        rules = [_layer_rule(), _pkg_rule()]
        path, text = compile_to_file(rules, output_dir=tmp_path, project="demo")
        assert path.exists()
        assert path.parent == tmp_path
        assert "schema_version" in text
        # 二次解析无误
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
        assert loaded["project"] == "demo"
        assert len(loaded["rules"]) == 2