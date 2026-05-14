"""
tests.test_metrics
==================
``eval.metrics`` 单元测试。

测试覆盖：
* rule_to_key：dataclass 与 dict 两种输入产出相同 key
* Confusion：TP/FP/FN/precision/recall/F-beta 公式，含分母为零保护
* evaluate_rulesets：分类（global / layer / package）正确切分
* ignore_case 行为
* 空 RuleSet / 完全相同 / 完全不同三种边界
* aggregate_metrics：micro 累加 + macro 算术平均
* export_errors：FP/FN 列表可读
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from eval.metrics import (  # noqa: E402
    AggregatedMetrics,
    Confusion,
    MetricsResult,
    aggregate_metrics,
    evaluate_rulesets,
    rule_to_key,
    ruleset_to_keys,
)
from extractor.schema import (  # noqa: E402
    LayerDependencyRule,
    PackageIsolationRule,
    RuleAction,
    RuleSet,
    RuleType,
    make_layer_rule,
    make_package_rule,
)


# ============================================================
# 工具
# ============================================================
def _ruleset(*rules, project="proj") -> RuleSet:
    rs = RuleSet(project=project)
    rs.rules.extend(rules)
    return rs


# ============================================================
# 1. rule_to_key
# ============================================================
class TestRuleToKey:
    def test_layer_dataclass(self):
        r = make_layer_rule("Controller", "Service", action="allow")
        key = rule_to_key(r, ignore_case=True)
        assert key == ("layer_dependency", "controller", "service", "allow")

    def test_package_dataclass(self):
        r = make_package_rule("com.A.web", "com.A.dao", action="deny")
        key = rule_to_key(r, ignore_case=True)
        assert key == ("package_isolation", "com.a.web", "com.a.dao", "deny")

    def test_dict_layer(self):
        d = {
            "type": "layer_dependency",
            "caller": "Controller", "callee": "Service",
            "action": "allow",
        }
        key = rule_to_key(d, ignore_case=True)
        assert key == ("layer_dependency", "controller", "service", "allow")

    def test_dict_package(self):
        d = {
            "type": "package_isolation",
            "source_package": "com.a", "target_package": "com.b",
            "action": "deny",
        }
        key = rule_to_key(d, ignore_case=True)
        assert key == ("package_isolation", "com.a", "com.b", "deny")

    def test_dataclass_and_dict_consistent(self):
        r = make_layer_rule("controller", "service", action="allow")
        d = {
            "type": "layer_dependency",
            "caller": "controller", "callee": "service", "action": "allow",
        }
        assert rule_to_key(r) == rule_to_key(d)

    def test_unknown_returns_none(self):
        assert rule_to_key("not-a-rule") is None  # type: ignore[arg-type]
        assert rule_to_key({"type": "??"}) is None


# ============================================================
# 2. Confusion 公式
# ============================================================
class TestConfusionMath:
    def test_perfect_prediction(self):
        c = Confusion(
            tp={("layer_dependency", "a", "b", "allow")},
            fp=set(), fn=set(),
        )
        assert c.precision() == 1.0
        assert c.recall() == 1.0
        assert c.f_score(1.0) == 1.0

    def test_zero_pred_and_gold(self):
        c = Confusion()
        # 防御性：分母为 0 时返回 0.0 而不是 ZeroDivisionError
        assert c.precision() == 0.0
        assert c.recall() == 0.0
        assert c.f_score(1.0) == 0.0

    def test_only_fp(self):
        c = Confusion(fp={("layer_dependency", "a", "b", "allow")})
        assert c.precision() == 0.0
        assert c.recall() == 0.0  # n_gold=0
        assert c.f_score(1.0) == 0.0

    def test_only_fn(self):
        c = Confusion(fn={("layer_dependency", "a", "b", "allow")})
        assert c.precision() == 0.0  # n_pred=0
        assert c.recall() == 0.0
        assert c.f_score(1.0) == 0.0

    def test_balanced_case(self):
        # TP=1, FP=1, FN=1 → P=R=0.5, F1=0.5
        c = Confusion(
            tp={("a", "x", "y", "z")},
            fp={("a", "x", "y", "w")},
            fn={("a", "x", "z", "z")},
        )
        assert c.precision() == pytest.approx(0.5)
        assert c.recall() == pytest.approx(0.5)
        assert c.f_score(1.0) == pytest.approx(0.5)

    def test_f_beta_weights(self):
        # P=1, R=0.5；F1=0.667；F2 偏向 R = 0.555…
        c = Confusion(
            tp={("a", "x", "y", "z")},
            fp=set(),
            fn={("a", "x", "y", "w")},
        )
        f1 = c.f_score(1.0)
        f2 = c.f_score(2.0)
        assert f1 == pytest.approx(2 / 3)
        assert f2 == pytest.approx(0.555, abs=0.01)


# ============================================================
# 3. evaluate_rulesets
# ============================================================
class TestEvaluateRulesets:
    def test_perfect_match(self):
        rules = [
            make_layer_rule("controller", "service"),
            make_layer_rule("service", "repository"),
        ]
        pred = _ruleset(*rules, project="A")
        gold = _ruleset(*rules, project="A")
        result = evaluate_rulesets(pred, gold, f_beta=1.0)
        g = result.by_category["global"]
        assert (len(g.tp), len(g.fp), len(g.fn)) == (2, 0, 0)
        assert g.f_score(1.0) == 1.0

    def test_partial_match(self):
        pred = _ruleset(
            make_layer_rule("controller", "service"),       # TP
            make_layer_rule("service", "repository", action="deny"),  # FP
        )
        gold = _ruleset(
            make_layer_rule("controller", "service"),       # matched
            make_layer_rule("controller", "repository", action="deny"),  # FN
        )
        result = evaluate_rulesets(pred, gold)
        g = result.by_category["global"]
        assert len(g.tp) == 1
        assert len(g.fp) == 1
        assert len(g.fn) == 1
        assert g.precision() == 0.5
        assert g.recall() == 0.5

    def test_category_split(self):
        pred = _ruleset(
            make_layer_rule("controller", "service"),
            make_package_rule("com.a", "com.b"),
        )
        gold = _ruleset(
            make_layer_rule("controller", "service"),
            make_package_rule("com.a", "com.c"),  # 与 pred 不同
        )
        result = evaluate_rulesets(pred, gold)
        layer = result.by_category[RuleType.LAYER_DEPENDENCY.value]
        pkg = result.by_category[RuleType.PACKAGE_ISOLATION.value]
        assert (len(layer.tp), len(layer.fp), len(layer.fn)) == (1, 0, 0)
        assert (len(pkg.tp), len(pkg.fp), len(pkg.fn)) == (0, 1, 1)

    def test_ignore_case_on(self):
        pred = _ruleset(make_layer_rule("Controller", "Service"))
        gold = _ruleset(make_layer_rule("controller", "service"))
        result = evaluate_rulesets(pred, gold, ignore_case=True)
        g = result.by_category["global"]
        assert len(g.tp) == 1 and len(g.fp) == 0 and len(g.fn) == 0

    def test_ignore_case_off(self):
        # FIX #14: 旧测试只验证不抛错，没有实际意义。
        # 改用 rule_to_key 在 ignore_case=False 时直接对比 dict，
        # 避免 dataclass 内置 lower 干扰。
        from eval.metrics import rule_to_key
        upper = {
            "type": "layer_dependency",
            "caller": "Controller", "callee": "Service",
            "action": "allow",
        }
        lower = {
            "type": "layer_dependency",
            "caller": "controller", "callee": "service",
            "action": "allow",
        }
        # ignore_case=True 时两者一致
        assert rule_to_key(upper, ignore_case=True) == \
               rule_to_key(lower, ignore_case=True)
        # ignore_case=False 时不一致
        assert rule_to_key(upper, ignore_case=False) != \
               rule_to_key(lower, ignore_case=False)

    def test_empty_rulesets(self):
        result = evaluate_rulesets(_ruleset(), _ruleset())
        g = result.by_category["global"]
        assert (len(g.tp), len(g.fp), len(g.fn)) == (0, 0, 0)
        assert g.precision() == 0.0  # 防御性

    def test_export_errors(self):
        pred = _ruleset(
            make_layer_rule("controller", "service", action="deny"),  # FP
        )
        gold = _ruleset(
            make_layer_rule("controller", "service", action="allow"),  # FN
        )
        result = evaluate_rulesets(pred, gold)
        errs = result.export_errors("global")
        assert len(errs["fp"]) == 1
        assert len(errs["fn"]) == 1
        assert errs["fp"][0]["action"] == "deny"
        assert errs["fn"][0]["action"] == "allow"


# ============================================================
# 4. aggregate_metrics
# ============================================================
class TestAggregate:
    def _mk_result(self, tp: int, fp: int, fn: int) -> MetricsResult:
        # 直接构造一个含 'global' 类别的 MetricsResult
        result = MetricsResult(f_beta=1.0)
        # 用占位 key 确保集合 size 准确
        result.by_category["global"] = Confusion(
            tp={("g", "tp", "i", str(i)) for i in range(tp)},
            fp={("g", "fp", "i", str(i)) for i in range(fp)},
            fn={("g", "fn", "i", str(i)) for i in range(fn)},
        )
        return result

    def test_micro_macro_simple(self):
        # 项目 A: TP=1, FP=0, FN=0  → P=R=F=1
        # 项目 B: TP=0, FP=1, FN=1  → P=R=F=0
        rs = [self._mk_result(1, 0, 0), self._mk_result(0, 1, 1)]
        agg = aggregate_metrics(rs, f_beta=1.0)

        m = agg.by_category["global"]
        # micro：累加 TP=1, FP=1, FN=1 → P=R=0.5, F=0.5
        assert m["micro_p"] == pytest.approx(0.5)
        assert m["micro_r"] == pytest.approx(0.5)
        assert m["micro_f"] == pytest.approx(0.5)
        # macro：(1 + 0)/2 = 0.5
        assert m["macro_p"] == pytest.approx(0.5)
        assert m["macro_r"] == pytest.approx(0.5)
        assert m["macro_f"] == pytest.approx(0.5)

    def test_empty_input(self):
        agg = aggregate_metrics([], f_beta=1.0)
        assert isinstance(agg, AggregatedMetrics)
        assert agg.n_projects == 0
        assert agg.by_category == {}