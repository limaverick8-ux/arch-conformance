# petclinic 架构设计

本文档描述了 `petclinic` 项目的高层架构，作为后续一致性检查的依据。系统
采用经典的 Spring 三层架构 —— controller / service / repository ——
辅以 domain 与 dto 两个领域辅助层。

## 总体架构

| 层 | 职责 |
|---|---|
| controller | 接收 HTTP 请求、参数校验、路由 |
| service    | 编排业务流程、事务边界 |
| repository | 与数据库交互、聚合根查询 |
| domain     | 领域模型与不变式 |
| dto        | 接口层数据契约 |

## 层间依赖规则

- controller 层可以调用 service 层。
- service 层可以调用 repository 层。
- service 层可以调用 domain 层。
- controller 层禁止直接调用 repository 层。
- repository 层禁止反向调用 service 层。

## 包隔离规则

- com.example.petclinic.web 包禁止访问 com.example.petclinic.dao 包。

## 命名约定

- 控制器类以 `Controller` 结尾。
- 服务类以 `Service` 结尾，接口与实现分离。
- 仓储接口以 `Repository` 结尾，并由 Spring Data 注入。

## 部署说明

本节与架构依赖无关，仅供运维参考。

- 使用 Docker Compose 启动 PostgreSQL 与应用容器。
- 监控通过 Prometheus + Grafana。
- 日志通过 ELK 栈集中收集。

## 性能与可靠性

> 此节描述非功能性需求，不应被规约提取器抽取为规则。

- 单个请求的 P95 延迟应低于 200ms。
- 支持水平扩展，无状态服务。

## 后续演进

- 引入 CQRS 拆分读写模型。
- 把 domain 包提升为独立模块。

---

附录：源码模块结构
```
com.example.petclinic
├── web        # controller 实现
├── service    # 业务编排
├── dao        # 数据访问（即 repository）
├── domain     # 领域模型
└── dto        # 接口契约
```