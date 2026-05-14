# eshop-java 架构设计

`eshop-java` 是一个多模块的电商后端示例。它将系统按业务能力切分为若干
**有界上下文**，并通过包级隔离来保证模块间的低耦合。

## 模块概览

| 模块 | 顶层包 |
|---|---|
| 商品中心 | `com.eshop.catalog` |
| 订单中心 | `com.eshop.order` |
| 用户中心 | `com.eshop.user` |
| 共享内核 | `com.eshop.shared` |

每个模块内部仍采用 controller / service / repository 三层。

## 层间依赖规则

- 控制器层可以调用服务层。
- 服务层可以调用仓储层和领域层。
- 控制器层禁止直接调用仓储层。

## 包隔离规则

- com.eshop.catalog 包禁止访问 com.eshop.order 包。
- com.eshop.catalog 包禁止访问 com.eshop.user 包。
- com.eshop.order 包禁止访问 com.eshop.user 包。
- com.eshop.user 包禁止访问 com.eshop.order 包。
- com.eshop.shared 包可以被所有业务模块访问。

> 备注：`com.eshop.shared` 仅放置通用值对象与异常类型，不持有业务逻辑。

## 协议与传输

本节描述对外协议，**不属于**架构依赖规约：

- 对外协议使用 HTTP/JSON，内部模块间不直接通过 HTTP 调用。
- 异步事件通过 Kafka 发布订阅，主题命名形如 `eshop.<domain>.<event>`。

## 数据库策略

- 每个模块拥有独立的 schema：`catalog_db / order_db / user_db`。
- 禁止跨模块直接 JOIN，必须通过领域事件或 API 协作。

## 设计原则

1. 高内聚：所有领域逻辑收敛于 service 与 domain。
2. 低耦合：跨模块调用必须通过 API 或事件，**不**通过共享数据库。
3. 一致性：写入路径走单一聚合根。

## 附录：包结构

```
com.eshop
├── catalog
│   ├── controller
│   ├── service
│   ├── repository
│   └── domain
├── order   …同上
├── user    …同上
└── shared
```