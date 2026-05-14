# realworld-app Architecture Design

`realworld-app` is a reference Spring Boot service that exposes a small
blogging API. The architecture is intentionally a bit richer than the
classical 3-tier so the document can showcase several edge cases for the
rule extractor: 中英文混写、动作反转、隐含反向调用约束、以及一个额外的
``facade`` 层。

## Layers

| Layer      | Responsibility                                    |
|------------|---------------------------------------------------|
| controller | 接收 HTTP 请求；参数校验                          |
| facade     | 跨多个 service 的编排门面                         |
| service    | 业务逻辑、事务边界                                |
| repository | 持久化访问                                        |
| domain     | 领域模型                                          |
| dto        | 接口数据契约                                      |

## 层间依赖规则

- controller 层可以调用 facade 层。
- facade 层可以调用 service 层。
- service 层可以调用 repository 层。
- service 层可以调用 domain 层。
- controller 层禁止直接调用 service 层（必须经过 facade）。
- controller 层禁止直接调用 repository 层。
- repository 层禁止反向调用 service 层和 facade 层。
- domain 层不应依赖任何其他层（保持纯粹）。

## Package Isolation

- `com.realworld.api.controller` 包禁止访问 `com.realworld.infra.persistence` 包。
- `com.realworld.domain` 包不允许依赖 `com.realworld.api` 包。

## Notes on the rules above

> 本节属于补充说明，**不应**被视为新规则；提取器需要把这里的句子忽略。

- 上述 deny 规则比 allow 规则优先；同名冲突时以 deny 为准。
- "禁止直接调用" 中的"直接"二字仅作语义修饰，不改变规则类型。

## Naming Conventions

仅约定命名风格，与依赖无关，不应被抽取：

- Controllers end with `Controller`.
- Facades end with `Facade`.
- Services end with `Service`.
- Repository interfaces end with `Repository` and are managed by Spring Data.

## Cross-cutting Concerns

These are *non-structural* aspects:

- 日志通过 SLF4J + Logback。
- 监控指标使用 Micrometer 暴露 Prometheus。
- 配置通过 `application.yml` 注入，敏感信息走 Vault。

## Migration Plan

- 当前阶段保持单体；下一阶段考虑把 `facade` 拆分为独立 BFF。
- domain 层将逐步迁移到独立 module。

---

附录：包结构示意

```
com.realworld
├── api
│   ├── controller
│   └── dto
├── facade
├── service
├── domain
└── infra
    └── persistence    # repository 实现
```