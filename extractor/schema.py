"""
extractor.schema
================
定义"架构规约 JSON"的强类型数据结构与 JSON Schema 校验规则。

本模块是整个项目的核心数据契约：
  * LLM 输出 → 经 validator 按 RULES_JSON_SCHEMA 校验 →
    反序列化为 RuleSet → 供 compiler 生成 SCL。

支持的规则类型（v0.1）：
  1. layer_dependency  层间依赖规则（controller -> service ...）
  2. package_isolation 包隔离规则（包 A 不能访问包 B）

后续如需扩展规则类型，仅需：
  * 在 RuleType 枚举新增取值；
  * 编写对应 dataclass 并注册到 _RULE_REGISTRY；
  * 在 _RULE_SCHEMAS 中追加该类型的 JSON Schema 分支。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Type


# ============================================================
# 枚举：规则类型与动作
# ============================================================
class RuleType(str, Enum):
    """规则类型枚举。值与 JSON 中的 ``type`` 字段保持一致。"""

    LAYER_DEPENDENCY = "layer_dependency"
    PACKAGE_ISOLATION = "package_isolation"


class RuleAction(str, Enum):
    """规则动作：允许 / 禁止。"""

    ALLOW = "allow"
    DENY = "deny"

    @classmethod
    def normalize(cls, value: str) -> "RuleAction":
        """规范化输入字符串（容忍中英文混用、大小写差异）。"""
        if value is None:
            return cls.ALLOW
        v = str(value).strip().lower()
        mapping = {
            "allow": cls.ALLOW, "permit": cls.ALLOW,
            "可以": cls.ALLOW, "允许": cls.ALLOW,
            "deny": cls.DENY, "forbid": cls.DENY, "prohibit": cls.DENY,
            "禁止": cls.DENY, "不允许": cls.DENY, "不能": cls.DENY,
        }
        if v in mapping:
            return mapping[v]
        raise ValueError(f"Unsupported RuleAction value: {value!r}")


# ============================================================
# 单条规则的数据结构
# ============================================================
@dataclass
class LayerDependencyRule:
    """
    层间依赖规则。

    示例 JSON::

        {
          "type": "layer_dependency",
          "caller": "controller",
          "callee": "repository",
          "action": "deny",
          "description": "controller 不能直接调用 repository"
        }
    """

    caller: str
    callee: str
    action: RuleAction = RuleAction.ALLOW
    description: Optional[str] = None
    type: RuleType = field(default=RuleType.LAYER_DEPENDENCY, init=False)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["type"] = self.type.value
        d["action"] = self.action.value
        if self.description is None:
            d.pop("description", None)
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LayerDependencyRule":
        return cls(
            caller=str(data["caller"]).strip().lower(),
            callee=str(data["callee"]).strip().lower(),
            action=RuleAction.normalize(data.get("action", "allow")),
            description=data.get("description"),
        )


@dataclass
class PackageIsolationRule:
    """
    包隔离规则。

    示例 JSON::

        {
          "type": "package_isolation",
          "source_package": "com.example.web",
          "target_package": "com.example.dao",
          "action": "deny",
          "description": "web 包不得直接访问 dao 包"
        }
    """

    source_package: str
    target_package: str
    action: RuleAction = RuleAction.DENY
    description: Optional[str] = None
    type: RuleType = field(default=RuleType.PACKAGE_ISOLATION, init=False)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["type"] = self.type.value
        d["action"] = self.action.value
        if self.description is None:
            d.pop("description", None)
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PackageIsolationRule":
        return cls(
            source_package=str(data["source_package"]).strip(),
            target_package=str(data["target_package"]).strip(),
            action=RuleAction.normalize(data.get("action", "deny")),
            description=data.get("description"),
        )


# 规则类型到 dataclass 的注册表（便于 RuleSet.from_dict 分发）
_RULE_REGISTRY: Dict[RuleType, Type] = {
    RuleType.LAYER_DEPENDENCY: LayerDependencyRule,
    RuleType.PACKAGE_ISOLATION: PackageIsolationRule,
}


# ============================================================
# 规则集合（一个文档对应一个 RuleSet）
# ============================================================
@dataclass
class RuleSet:
    """
    架构规约的顶层容器。

    JSON 结构示例::

        {
          "schema_version": "0.1",
          "project": "spring-petclinic",
          "layers": ["controller", "service", "repository"],
          "rules": [ {...}, {...} ]
        }
    """

    schema_version: str = "0.1"
    project: Optional[str] = None
    layers: List[str] = field(default_factory=list)
    rules: List[Any] = field(default_factory=list)  # 元素为 LayerDependencyRule | PackageIsolationRule

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "project": self.project,
            "layers": list(self.layers),
            "rules": [r.to_dict() for r in self.rules],
        }

    def to_json(self, *, indent: int = 2, ensure_ascii: bool = False) -> str:
        return json.dumps(self.to_dict(), indent=indent, ensure_ascii=ensure_ascii)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "RuleSet":
        rules: List[Any] = []
        for raw in data.get("rules", []):
            t = RuleType(raw["type"])
            rule_cls = _RULE_REGISTRY[t]
            rules.append(rule_cls.from_dict(raw))
        return cls(
            schema_version=str(data.get("schema_version", "0.1")),
            project=data.get("project"),
            layers=[str(x).strip().lower() for x in data.get("layers", [])],
            rules=rules,
        )

    @classmethod
    def from_json(cls, text: str) -> "RuleSet":
        return cls.from_dict(json.loads(text))


# ============================================================
# JSON Schema：用于运行时严格校验 LLM 输出
# ============================================================
_LAYER_RULE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["type", "caller", "callee"],
    "properties": {
        "type": {"const": RuleType.LAYER_DEPENDENCY.value},
        "caller": {"type": "string", "minLength": 1},
        "callee": {"type": "string", "minLength": 1},
        "action": {"type": "string", "enum": [a.value for a in RuleAction]},
        "description": {"type": ["string", "null"]},
    },
    "additionalProperties": False,
}

_PACKAGE_RULE_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "required": ["type", "source_package", "target_package"],
    "properties": {
        "type": {"const": RuleType.PACKAGE_ISOLATION.value},
        "source_package": {"type": "string", "minLength": 1},
        "target_package": {"type": "string", "minLength": 1},
        "action": {"type": "string", "enum": [a.value for a in RuleAction]},
        "description": {"type": ["string", "null"]},
    },
    "additionalProperties": False,
}

RULES_JSON_SCHEMA: Dict[str, Any] = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "DongSQL Architecture Rule Set",
    "type": "object",
    "required": ["schema_version", "rules"],
    "properties": {
        "schema_version": {"type": "string", "minLength": 1},
        "project": {"type": ["string", "null"]},
        "layers": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "uniqueItems": True,
        },
        "rules": {
            "type": "array",
            # 通过 oneOf + 各 type 分支实现多态校验
            "items": {
                "oneOf": [_LAYER_RULE_SCHEMA, _PACKAGE_RULE_SCHEMA],
            },
        },
    },
    "additionalProperties": False,
}


# ============================================================
# 便捷工厂方法
# ============================================================
def empty_ruleset(project: Optional[str] = None) -> RuleSet:
    """创建一个空的 RuleSet，便于增量构造。"""
    return RuleSet(project=project)


def make_layer_rule(
    caller: str,
    callee: str,
    *,
    action: str = "allow",
    description: Optional[str] = None,
) -> LayerDependencyRule:
    """快捷构造层间依赖规则。"""
    return LayerDependencyRule(
        caller=caller.strip().lower(),
        callee=callee.strip().lower(),
        action=RuleAction.normalize(action),
        description=description,
    )


def make_package_rule(
    source_package: str,
    target_package: str,
    *,
    action: str = "deny",
    description: Optional[str] = None,
) -> PackageIsolationRule:
    """快捷构造包隔离规则。"""
    return PackageIsolationRule(
        source_package=source_package.strip(),
        target_package=target_package.strip(),
        action=RuleAction.normalize(action),
        description=description,
    )


__all__ = [
    "RuleType",
    "RuleAction",
    "LayerDependencyRule",
    "PackageIsolationRule",
    "RuleSet",
    "RULES_JSON_SCHEMA",
    "empty_ruleset",
    "make_layer_rule",
    "make_package_rule",
]