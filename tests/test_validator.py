"""
tests.test_validator
====================
``extractor.validator`` 的单元测试，覆盖：

* fix_payload：schema_version / action / 层名 / description 的无损修复
* jsonschema 严格校验：缺字段 / 未知字段 / 错 enum
* postprocess：规则去重、layers 自动补全、null description 清理
* validate_payload 严格 / 宽松双模式
* ValidationReport 报告字段与 summary 渲染
* 边界：非 dict / 空 rules / 未知 rule type
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from extractor.schema import RuleAction, RuleType  # noqa: E402
from extractor.validator import (  # noqa: E402
    ValidationError,
    ValidationReport,
    fix_payload,
    postprocess,
    validate_payload,
)


# ============================================================
# 通用构造工具
# ============================================================
def _layer_rule(caller="controller", callee="service", action="allow", **kw):
    rule = {
        "type": RuleType.LAYER_DEPENDENCY.value,
        "caller": caller, "callee": callee, "action": action,
    }
    rule.update(kw)
    return rule


def _pkg_rule(src="com.a", dst="com.b", action="deny", **kw):
    rule = {
        "type": RuleType.PACKAGE_ISOLATION.value,
        "source_package": src, "target_package": dst, "action": action,
    }
    rule.update(kw)
    return rule


def _payload(rules=None, **kw):
    body = {"schema_version": "0.1", "rules": rules or []}
    body.update(kw)
    return body


# ============================================================
# 1. fix_payload —— 无损修复
# ============================================================
class TestFixPayload:
    def test_adds_schema_version(self):
        fixed, keys = fix_payload({"rules": []})
        assert fixed["schema_version"] == "0.1"
        assert "$.schema_version" in keys

    def test_normalizes_action_chinese(self):
        fixed, keys = fix_payload(_payload(rules=[
            _layer_rule(action="禁止"),
            _layer_rule(caller="service", callee="repository", action="可以"),
        ]))
        actions = [r["action"] for r in fixed["rules"]]
        assert actions == ["deny", "allow"]
        # 两条都被修过
        assert any(k.endswith("action") for k in keys)

    def test_canonicalizes_layer_names(self):
        fixed, _ = fix_payload(_payload(rules=[
            _layer_rule(caller="控制器", callee="仓储"),
        ]))
        assert fixed["rules"][0]["caller"] == "controller"
        assert fixed["rules"][0]["callee"] == "repository"

    def test_strips_description_trailing_punct(self):
        fixed, _ = fix_payload(_payload(rules=[
            _layer_rule(description="controller 可以 service。"),
        ]))
        assert fixed["rules"][0]["description"] == "controller 可以 service"

    def test_infers_missing_type(self):
        # 缺 type 但 caller/callee 存在 → 自动补 layer_dependency
        fixed, _ = fix_payload(_payload(rules=[
            {"caller": "controller", "callee": "service", "action": "allow"},
        ]))
        assert fixed["rules"][0]["type"] == RuleType.LAYER_DEPENDENCY.value

    def test_top_level_not_dict_raises(self):
        with pytest.raises(ValidationError):
            fix_payload([1, 2, 3])  # type: ignore[arg-type]

    def test_layers_deduplicated_and_canonicalized(self):
        fixed, _ = fix_payload(_payload(
            rules=[],
            layers=["Controller", "  service  ", "controller", "服务层"],
        ))
        # 去重 + canonical
        assert fixed["layers"] == ["controller", "service"]


# ============================================================
# 2. jsonschema 严格校验
# ============================================================
class TestStrictSchema:
    def test_valid_payload_passes(self):
        canonical, report = validate_payload(
            _payload(rules=[_layer_rule()]), strict=True,
        )
        assert report.ok is True
        assert canonical["rules"][0]["caller"] == "controller"

    def test_missing_required_field_raises(self):
        bad = _payload(rules=[{
            "type": RuleType.LAYER_DEPENDENCY.value,
            "caller": "controller",
            # 缺 callee
            "action": "allow",
        }])
        with pytest.raises(ValidationError) as exc_info:
            validate_payload(bad, strict=True)
        report = exc_info.value.report
        assert report.ok is False
        assert any("callee" in e.message for e in report.errors)

    def test_additional_property_raises(self):
        bad = _payload(rules=[_layer_rule(unknown_field="oops")])
        with pytest.raises(ValidationError) as exc_info:
            validate_payload(bad, strict=True)
        assert any(
            "Additional properties" in e.message
            for e in exc_info.value.report.errors
        )

    def test_invalid_action_enum_raises(self):
        # 在 fix_payload 之前 action 已被尝试归一；
        # 这里给一个完全无法识别的值
        bad = _payload(rules=[_layer_rule(action="maybe")])
        with pytest.raises(ValidationError):
            validate_payload(bad, strict=True)

    def test_lenient_mode_returns_report(self):
        bad = _payload(rules=[{
            "type": RuleType.LAYER_DEPENDENCY.value,
            "caller": "controller",
            "action": "allow",
        }])
        payload, report = validate_payload(bad, strict=False)
        assert report.ok is False
        assert len(report.errors) >= 1
        # 即便失败，payload 仍是修复后的（可被上层做进一步处理）
        assert payload["schema_version"] == "0.1"


# ============================================================
# 3. postprocess —— 去重 / layers 补全 / null 清理
# ============================================================
class TestPostprocess:
    def test_dedupes_identical_rules(self):
        payload = _payload(rules=[
            _layer_rule(), _layer_rule(), _layer_rule(),  # 三条完全一致
        ])
        canonical, report = postprocess(payload)
        assert len(canonical["rules"]) == 1
        assert any("duplicate" in w.message for w in report.warnings)

    def test_keeps_different_actions(self):
        # 同一 (caller, callee) 但 action 不同 → 视为两条
        payload = _payload(rules=[
            _layer_rule(action="allow"),
            _layer_rule(action="deny"),
        ])
        canonical, _ = postprocess(payload)
        assert len(canonical["rules"]) == 2

    def test_autocompletes_layers(self):
        # layers 为空 → 从 rules 推断
        payload = _payload(
            layers=[],
            rules=[
                _layer_rule(caller="controller", callee="service"),
                _layer_rule(caller="service", callee="repository"),
            ],
        )
        canonical, report = postprocess(payload)
        assert set(canonical["layers"]) == {"controller", "service", "repository"}
        assert any("auto-completed" in w.message for w in report.warnings)

    def test_does_not_overwrite_existing_layers(self):
        payload = _payload(
            layers=["controller"],
            rules=[_layer_rule(caller="service", callee="repository")],
        )
        canonical, _ = postprocess(payload)
        assert canonical["layers"] == ["controller"]

    def test_drops_null_description(self):
        payload = _payload(rules=[_layer_rule(description=None)])
        canonical, _ = postprocess(payload)
        assert "description" not in canonical["rules"][0]


# ============================================================
# 4. validate_payload —— 全流水线
# ============================================================
class TestValidatePayloadEndToEnd:
    def test_chinese_to_canonical_roundtrip(self):
        canonical, report = validate_payload(_payload(rules=[
            _layer_rule(caller="控制器", callee="仓储", action="禁止",
                        description="控制器禁止访问仓储。"),
        ]), strict=True)

        assert report.ok is True
        rule = canonical["rules"][0]
        assert rule["caller"] == "controller"
        assert rule["callee"] == "repository"
        assert rule["action"] == "deny"
        assert rule["description"] == "控制器禁止访问仓储"

    def test_package_rule_passes(self):
        canonical, report = validate_payload(_payload(rules=[
            _pkg_rule(src="com.example.web", dst="com.example.dao"),
        ]), strict=True)
        assert report.ok is True
        assert canonical["rules"][0]["source_package"] == "com.example.web"

    def test_report_summary_renders(self):
        canonical, report = validate_payload(_payload(rules=[
            _layer_rule(action="禁止"),
        ]), strict=True)
        out = report.summary()
        assert "validation ok=True" in out


# ============================================================
# 5. 边界
# ============================================================
class TestEdgeCases:
    def test_empty_rules_valid(self):
        canonical, report = validate_payload(_payload(rules=[]), strict=True)
        assert report.ok is True
        assert canonical["rules"] == []

    def test_unknown_rule_type_caught_by_schema(self):
        bad = _payload(rules=[{
            "type": "unknown_type",
            "caller": "a", "callee": "b", "action": "allow",
        }])
        with pytest.raises(ValidationError):
            validate_payload(bad, strict=True)

    def test_validation_report_attached_to_exception(self):
        bad = _payload(rules=[{"type": "unknown_type"}])
        with pytest.raises(ValidationError) as exc_info:
            validate_payload(bad, strict=True)
        assert isinstance(exc_info.value.report, ValidationReport)
        assert exc_info.value.report.ok is False