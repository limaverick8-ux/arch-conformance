"""
tests.test_rule_mapper
======================
``compiler.rule_mapper`` 单元测试。

测试覆盖：
* 层规则映射：内置 / 覆盖 / 通用模板
* 包规则映射：默认含子包
* 启发式降级：layer 规则但 caller 像 java 包 → package 模式
* 唯一 ID 与冲突后缀（#2 / #3）
* MappingReport 统计与告警
* 非法输入容忍：空字段、未知 rule type
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from compiler.rule_mapper import (  # noqa: E402
    MappingReport,
    RuleMapper,
    SclRule,
    map_rule_set,
)
from extractor.schema import (  # noqa: E402
    LayerDependencyRule,
    PackageIsolationRule,
    RuleSet,
    make_layer_rule,
    make_package_rule,
)


# ============================================================
# 工具：快速构造 RuleSet
# ============================================================
def _ruleset(*rules, project="proj", layers=None) -> RuleSet:
    rs = RuleSet(project=project, layers=list(layers or []))
    rs.rules.extend(rules)
    return rs


# ============================================================
# 1. 层规则映射
# ============================================================
class TestLayerMapping:
    def test_builtin_pattern(self):
        rs = _ruleset(make_layer_rule("controller", "service", action="allow"))
        rules, report = RuleMapper().map_rule_set(rs)
        assert report.total_input == 1
        assert report.total_output == 1
        r = rules[0]
        assert r.kind == "layer"
        assert r.action == "allow"
        assert r.caller_label == "controller"
        assert r.callee_label == "service"
        assert r.caller_pattern == r".*\.controller(\..*)?"
        assert r.callee_pattern == r".*\.service(\..*)?"

    def test_override_pattern(self):
        rs = _ruleset(make_layer_rule("controller", "service"))
        overrides = {"controller": r"^web\..*", "service": r"^biz\..*"}
        mapper = RuleMapper(layer_overrides=overrides)
        rules, _ = mapper.map_rule_set(rs)
        assert rules[0].caller_pattern == r"^web\..*"
        assert rules[0].callee_pattern == r"^biz\..*"

    def test_unknown_layer_uses_default_template(self):
        rs = _ruleset(make_layer_rule("orchestrator", "scheduler"))
        rules, _ = RuleMapper().map_rule_set(rs)
        # 默认模板：.*\.{layer}(\..*)?
        assert rules[0].caller_pattern == r".*\.orchestrator(\..*)?"
        assert rules[0].callee_pattern == r".*\.scheduler(\..*)?"

    def test_deny_action_preserved(self):
        rs = _ruleset(make_layer_rule(
            "controller", "repository", action="deny",
            description="controller 不能直接调 repository",
        ))
        rules, _ = RuleMapper().map_rule_set(rs)
        assert rules[0].action == "deny"
        assert rules[0].description == "controller 不能直接调 repository"

    def test_from_settings_factory(self):
        settings = {
            "compiler": {
                "default_layer_patterns": {
                    "controller": ".*\\.api(\\..*)?",
                }
            }
        }
        mapper = RuleMapper.from_settings(settings)
        rs = _ruleset(make_layer_rule("controller", "service"))
        rules, _ = mapper.map_rule_set(rs)
        assert rules[0].caller_pattern == r".*\.api(\..*)?"


# ============================================================
# 2. 包规则映射
# ============================================================
class TestPackageMapping:
    def test_basic_package_isolation(self):
        rs = _ruleset(make_package_rule(
            "com.example.web", "com.example.dao", action="deny",
        ))
        rules, _ = RuleMapper().map_rule_set(rs)
        r = rules[0]
        assert r.kind == "package"
        assert r.action == "deny"
        # 默认包含子包：转义后追加 (\..*)?
        assert r.caller_pattern == r"com\.example\.web(\..*)?"
        assert r.callee_pattern == r"com\.example\.dao(\..*)?"

    def test_empty_package_skipped(self):
        rs = _ruleset(make_package_rule("com.x", "com.y"))
        # 手动构造一条非法（空包）
        bad = PackageIsolationRule(source_package="", target_package="com.z")
        rs.rules.append(bad)
        rules, report = RuleMapper().map_rule_set(rs)
        assert report.total_output == 1
        assert report.skipped == 1
        assert any("empty" in w.message for w in report.warnings)


# ============================================================
# 3. 启发式降级
# ============================================================
class TestHeuristicDowngrade:
    def test_layer_rule_with_java_package_caller(self):
        # 用户在文档里给了 caller="com.x.controller"
        rs = _ruleset(make_layer_rule(
            "com.x.controller", "com.x.repository", action="deny",
        ))
        rules, report = RuleMapper().map_rule_set(rs)
        assert rules[0].kind == "package"  # 自动降级
        assert any("package" in w.message for w in report.warnings)


# ============================================================
# 4. 唯一 ID & 冲突处理
# ============================================================
class TestRuleId:
    def test_id_format(self):
        rs = _ruleset(make_layer_rule("controller", "service", action="allow"))
        rules, _ = RuleMapper().map_rule_set(rs)
        # kind-caller-action-callee
        assert rules[0].id == "layer-controller-allow-service"

    def test_duplicate_id_gets_suffix(self):
        # 两条完全等价的规则 → id 冲突应追加 #2
        rs = _ruleset(
            make_layer_rule("controller", "service", action="allow",
                            description="first"),
            make_layer_rule("controller", "service", action="allow",
                            description="second"),
        )
        rules, _ = RuleMapper().map_rule_set(rs)
        ids = [r.id for r in rules]
        assert ids[0] == "layer-controller-allow-service"
        assert ids[1] == "layer-controller-allow-service#2"


# ============================================================
# 5. MappingReport
# ============================================================
class TestMappingReport:
    def test_counts(self):
        rs = _ruleset(
            make_layer_rule("controller", "service"),
            make_layer_rule("service", "repository"),
            make_package_rule("com.a", "com.b"),
        )
        _, report = RuleMapper().map_rule_set(rs)
        assert report.total_input == 3
        assert report.total_output == 3
        assert report.skipped == 0

    def test_summary_renders(self):
        rs = _ruleset(make_layer_rule("controller", "service"))
        _, report = RuleMapper().map_rule_set(rs)
        out = report.summary()
        assert "input=1" in out
        assert "output=1" in out


# ============================================================
# 6. 非法/未知输入
# ============================================================
class TestRobustness:
    def test_unknown_rule_type_skipped(self):
        rs = _ruleset(make_layer_rule("controller", "service"))
        # 注入一条不属于已知 dataclass 的 rule
        rs.rules.append("not-a-rule")  # type: ignore[arg-type]
        rules, report = RuleMapper().map_rule_set(rs)
        assert report.total_input == 2
        assert report.total_output == 1
        assert report.skipped == 1
        assert any("unknown rule type" in w.message for w in report.warnings)

    def test_empty_layer_name_skipped(self):
        bad = LayerDependencyRule(caller="", callee="service")
        rs = _ruleset(bad)
        rules, report = RuleMapper().map_rule_set(rs)
        assert report.skipped == 1
        assert rules == []


# ============================================================
# 7. 模块级便捷函数
# ============================================================
def test_module_level_helper_works():
    rs = _ruleset(make_layer_rule("controller", "service"))
    rules, report = map_rule_set(rs)
    assert isinstance(report, MappingReport)
    assert isinstance(rules[0], SclRule)
    assert rules[0].caller_label == "controller"