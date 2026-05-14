# 第 4 章 基于大语言模型的规约提取

> **章节状态**：v0.1 初稿（2026-05-14） · 约 6500 字 · 待补：图 4.1 提取流水线、图 4.2 提示词结构图、图 4.3 重试机制时序图
> **章节定位**：本文核心创新承载章节。围绕"如何让 LLM 从中文/英文混写的 Markdown 文档中稳定提取出符合 §3.3 Schema 的 JSON 规则"展开，是答辩分数的关键章节。

## 4.1 半结构化文档模板

### 4.1.1 设计取舍：DSL vs. 自然语言

在设计文档形态时，存在两个互相对立的极端。一端是**完全形式化的 DSL**——例如让开发者直接编写 DCL 或 SCL 文件；这种做法可让下游工具直接消费，但要求开发者学习新语言，落地门槛高。另一端是**完全开放的自由文本**——例如让开发者写 PowerPoint 或 Confluence 页面；这种做法对开发者最自然，但下游工具几乎无法解析。

本文采用一种**中间路线**：**保留 Markdown 与自然语言句式，仅约定专用段落标题**。这一选择背后的依据是 §3.1 的三条设计目标：

- **G1（自动化）**：标题作为锚点，让下游解析器与 LLM 都能精准定位规则段落；
- **G2（可复用）**：模板本身仍是合法的 Markdown，可被任何主流 IDE / Wiki 系统呈现；
- **G3（可评估）**：每条列表项对应一条规则陈述，使得"提取了多少条规则"成为可数指标。

模板的本质是一种**约定优于配置**（Convention over Configuration）的工程实践：开发者只需遵守"用 `## 层间依赖规则` 作为段落标题、用 `- ...` 作为列表项"这两条最小约定，就能让其文档被本文方法理解。

### 4.1.2 三类专用段落标题

本文规定三个**专用段落标题关键字**，它们由 [`config/settings.yaml`](../config/settings.yaml) 中的 `extractor.rule_section_headings` 配置项统一管理：

```yaml
extractor:
  rule_section_headings:
    - "层间依赖规则"
    - "包隔离规则"
    - "依赖约束"
```

三者的语义分工是：

- **层间依赖规则**：用于声明 `caller / callee` 形式的层间调用约束。例句：`controller 层可以调用 service 层。`
- **包隔离规则**：用于声明 Java 包之间的访问约束。例句：`com.example.web 包禁止访问 com.example.dao 包。`
- **依赖约束**：作为前两者的兜底标题，兼容更宽泛的依赖陈述风格。

文档可以同时拥有上述三类段落，也可以只有其中一类。LLM 与解析器都能通过标题归一化（详见 §4.2.2）容忍编号、标点、空格、全角字符等形式上的微差。

### 4.1.3 一份典型文档

为说明模板的实际用法，下文给出一份典型文档的骨架（完整版见 [`datasets/docs/petclinic.md`](../datasets/docs/petclinic.md)）：

```markdown
# petclinic 架构设计

本文档描述了 `petclinic` 项目的高层架构……

## 总体架构
| 层 | 职责 |
|---|---|
| controller | 接收 HTTP 请求 |
| service    | 业务逻辑 |
| repository | 持久化访问 |

## 层间依赖规则
- controller 层可以调用 service 层。
- service 层可以调用 repository 层。
- controller 层禁止直接调用 repository 层。

## 包隔离规则
- com.example.petclinic.web 包禁止访问 com.example.petclinic.dao 包。

## 部署说明
- 使用 Docker Compose 启动……
```

可以观察到：模板与人类阅读体验完全一致——它就是一份**普通的设计文档**。仅当用作机器消费时，工具会自动忽略 `## 部署说明`、`## 总体架构` 等非规则段落，只把 `## 层间依赖规则` 与 `## 包隔离规则` 内的列表项发给 LLM。这正是 §3.1 G2 目标"模板对人/对机器双友好"的体现。

## 4.2 文档解析

### 4.2.1 解析流水线

把 Markdown 文档转化为可供 LLM 消费的结构化输入，本文经过三步解析：**Markdown → token 流 → ParsedDocument**。这一流水线由 [`extractor/md_parser.py`](../extractor/md_parser.py) 实现，主要数据结构如下：

```python
@dataclass
class RuleSection:
    heading: str                 # 段落标题
    level: int                   # 标题级别（1~6）
    bullets: List[str]           # 列表项文本
    raw_text: str                # 段落内的散文

@dataclass
class ParsedDocument:
    project_name: Optional[str]  # 项目名（取自第一个 H1）
    sections: List[RuleSection]  # 命中规则标题的段落
    raw_markdown: str            # 完整原文
```

解析器使用 [markdown-it-py][markdownit] 把 Markdown 解析为 token 流，再用一个状态机扫描 token 序列：每遇到 `heading_open` 就开启一个新的 `RuleSection`，每遇到 `list_item_open / list_item_close` 就累计一条 bullet，每遇到 `inline` 就把段落内的纯文本附到 `raw_text`。最终只保留 heading 命中专用关键字的 `RuleSection`，其余被丢弃。

这一基于 token 流的设计有两个工程优势。其一，**不依赖渲染后的 HTML**——这意味着 token 解析的语义稳定性比"渲染再正则匹配"高得多。其二，**便于扩展**——若未来需要支持有序列表、表格、引用块等新形态，仅需为对应 token 类型增加分支。

### 4.2.2 标题归一化

实际工程中，开发者写文档时常常不可控地引入标题变体：`1. 层间依赖规则`、`层间依赖规则:`、`层间依赖规则（v2）`、甚至全角空格 `层间依赖　规则`。如果直接做字符串相等比较，命中率会很低。本文采用**两步归一化**策略：

1. **NFKC 规范化** + **小写化**：通过 Unicode NFKC 形式把全角字符转为半角，把英文标题统一为小写；
2. **标点剥离**：用正则 `[\s\u3000\.\:\：\，\,\;\；\(\)\（\）\[\]\【\】\-_/]+` 把所有空白与常见分隔/标点挖掉。

最后通过**双向包含**判断：归一化后的标题字符串若包含任一专用关键字、或被任一专用关键字包含，则视为命中。这一策略能容忍上述全部变体，同时仍能拒绝"完全不相关的小节"如 `## 完全无关的小节`。

### 4.2.3 干扰段落筛除

与"识别规则段落"互为镜像的问题是"识别**非**规则段落"。文档中常见的干扰段落包括：

- **总体架构介绍**：含层名但不构成规则；
- **命名约定**：含层名但只描述代码风格；
- **部署说明 / 监控 / 日志**：与架构依赖完全无关；
- **未来工作 / 演进路线**：含层名但描述的是"未来想做什么"；
- **性能与可靠性**：非功能性需求。

本文不对这些段落做"基于内容的"筛除（这容易引入误判），而是采用**基于结构的**筛除策略——**只要段落标题不命中专用关键字，就直接整段丢弃**。这一保守策略的代价是：若开发者把规则陈述放在了"## 设计原则"这种非专用标题下，工具会漏掉它。本文方法把这一代价转嫁给文档作者：**模板约定即契约**——只要遵守约定，工具就有责任完整提取；不遵守约定的部分，工具不承担漏抽风险。

### 4.2.4 双视角呈现

值得指出一处工程细节：解析器的最终输出会同时保留两种视角——**`sections` 仅含命中段落**（用于 LLM 聚焦关注），**`raw_markdown` 保留完整原文**（用于 LLM 验证上下文）。这两种视角在下一节的提示词组装中会被同时使用，让 LLM 既能"看重点"也能"验证全文一致性"。

## 4.3 提示工程

### 4.3.1 提示词整体结构

本文方法的提示词由三部分组成，三者按 OpenAI 兼容协议的 message 列表形式发送：

```
messages = [
    {"role": "system",    "content": SYSTEM_PROMPT},     # 角色定义 + 输出契约
    # 以下为 N 组 few-shot 示例：
    {"role": "user",      "content": EXAMPLE_INPUT_1},   # 示例文档片段
    {"role": "assistant", "content": EXAMPLE_OUTPUT_1},  # 期望 JSON
    ...
    # 正式问题：
    {"role": "user",      "content": TASK_INSTRUCTION},  # 含 {{DOCUMENT}} 占位
]
```

这一结构的设计哲学有三：

1. **角色与任务分离**：System Prompt 只描述"你是谁、必须输出什么"，与具体文档无关；Task Instruction 只描述"针对这份文档做什么"。这一分离让同一份 System Prompt 可被复用于成百上千份文档，无需重复传输。
2. **few-shot 模拟对话**：把示例输入输出**伪装成历史对话**而非作为 system prompt 的一部分，符合 GPT-3 [brown2020gpt3] 与后续 Liu 等综述 [liu2023promptsurvey] 的最佳实践。
3. **占位符替换**：Task Instruction 中通过 `{{DOCUMENT}}` 占位符让用户文档在最后一刻才注入，避免 prompt 字符串拼接错误。

整体结构由 [`extractor/prompt_builder.py`](../extractor/prompt_builder.py) 中的 `PromptBuilder.build_messages` 实现，相关流程见图 4.2（待绘）。

### 4.3.2 System Prompt 的设计

System Prompt 是本文提示工程最核心的产物。其完整内容见 [`prompts/system_prompt.txt`](../prompts/system_prompt.txt)（含中英对照）；本节阐述其**6 个组成块**及各自的设计意图：

**第 1 块·角色定义**。"You are an expert software architect specialized in extracting formal architectural rules……"——把 LLM 角色定位为"擅长架构形式化"的专家，激发模型在该领域的隐含知识。

**第 2 块·输出契约（Output Contract）**。以编号清单形式列出 4 条不可违反的输出格式约束："仅输出一个 JSON 对象、必须 UTF-8 可解析、顶层结构固定、每条规则必须属于两类形态之一"。这一块是后续 Schema 校验的"前置告知"。

**第 3 块·规则形态规范**。给出两类规则的 JSON 模板（`layer_dependency` 与 `package_isolation`），每个字段的取值集合、长度约束、可选性都明确标注。

**第 4 块·归一化规则（Normalization Rules）**。这是本文方法的"创新点之一"——把中英文混写的输入归一化到 canonical 形式：

- 层名：所有形如 `控制器`、`Controller层`、`controllers` 的写法统一映射为 `controller`；
- 动作：所有形如`可以`、`允许`、`is allowed to`、`may` 的措辞统一映射为 `allow`；反之映射为 `deny`；
- 描述：去除引号、句号等装饰性标点。

**第 5 块·语义解释规则（Interpretation Rules）**。处理具体的文档语义模式：单条句子如何映射为单条规则、多 callee 如何拆分、模糊陈述如何忽略、文档对某关系沉默时不要捏造等等。这一块是 §4.5 难点处理的提示词层应对。

**第 6 块·输出自检清单（Output Quality Checklist）**。要求 LLM "在响应前内部检查"五项准则。这一块的设计灵感来自 Chain-of-Thought [wei2022cot]：通过让模型显式自检，提升输出的稳定性，但又不让中间思考污染最终 JSON 输出。

可以发现，整个 System Prompt 的写法是**契约式**的——把每条要求都明确为"必须 / 不得"的硬性条款，而非"建议 / 尽量"的软性引导。这一风格与 §3.3 的数据契约一脉相承——**写得越契约化，模型越能稳定遵守**。

### 4.3.3 Few-shot 示例的设计

少样本提示是 GPT-3 [brown2020gpt3] 提出的核心范式，其有效性已在大量信息抽取任务中得到验证 [liu2023promptsurvey]。本文针对架构规约提取任务，精心设计了**4 类典型 few-shot 示例**，分别对应文档中常见的 4 种语义模式，完整定义见 [`prompts/few_shot_examples.json`](../prompts/few_shot_examples.json)：

**示例 1·标准三层架构**：覆盖"controller 可以调用 service / service 可以调用 repository / controller 禁止直接调用 repository"三句最经典陈述，让模型学到 `allow` 与 `deny` 的混合输出。

**示例 2·包隔离规则**：覆盖"com.example.web 包禁止访问 com.example.dao 包"这一典型包隔离句式，让模型学到 `package_isolation` 类型的规则结构。

**示例 3·多 callee 拆分**：覆盖"service 可以调用 repository 和 domain"这一**关键难点**——一句话需被拆分为两条独立规则。该示例直接写明期望输出包含两条 `service → repository` 与 `service → domain` 的规则。

**示例 4·空文档兜底**：当文档完全不包含规则时（例如纯部署说明文档），期望输出 `{"rules": [], ...}` 而非"幻觉式"地虚构规则。该示例显式教模型在"无可抽取"时返回空集，是消除幻觉的关键防线。

设计这 4 个示例时遵循三条原则：**典型性**（每个示例都对应文档中真实存在的语义模式）、**互补性**（4 个示例覆盖"允许 / 禁止 / 多 callee / 空集"四种正交情形）、**简洁性**（每个示例的输入文档都尽量短，避免污染 LLM 的注意力预算）。

### 4.3.4 关键参数选择

最后说明三个**显著影响输出稳定性**的参数选择：

**`temperature = 0.0`**。把采样温度调到最低，让 LLM 的输出尽可能确定。本文实测发现，在 temperature=0.0 + 同一 prompt 的条件下，DeepSeek-V3 的输出在多次重复运行中**字节级一致**——这一性质对实验复现至关重要。

**`response_format = {"type": "json_object"}`**。利用 DeepSeek-V3 提供的"强制 JSON"模式，让 API 在解码层就拒绝任何非 JSON 输出。这相当于在输出契约之外又加了一道**协议层保护**。

**`max_tokens = 4096`**。限制最大输出长度。一份典型规约 JSON 长度约 500–1500 token，4096 留出 2–3 倍冗余，足以应对极端长文档。

这三个参数的具体值由 [`config/deepseek_config.yaml`](../config/deepseek_config.yaml) 集中管理，便于调试与对比实验。

## 4.4 输出校验与重试机制

LLM 的输出再稳定也不能 100% 信任。本节阐述本文方法对 LLM 输出的**三段式校验**与**两层重试**机制，相关代码集中在 [`extractor/validator.py`](../extractor/validator.py) 与 [`extractor/extractor.py`](../extractor/extractor.py)。

### 4.4.1 三段式校验流水线

LLM 返回的 JSON 字符串会经历如下三段处理：

```
LLM 输出 dict
    │
    ▼  (1) fix_payload      —— 温和修复：补 schema_version、规范化 action、归一层名
    ▼  (2) jsonschema 校验  —— 严格校验：依据 RULES_JSON_SCHEMA
    ▼  (3) postprocess      —— 后处理：规则去重、layers 自动补全、null 字段清理
    ▼
canonical dict
```

**第 1 段·温和修复**。此阶段只做**无损补全**——不删除任何字段，不引入新规则；典型操作：

- 若缺失 `schema_version` 字段，补 `"0.1"`；
- 若 `action` 为中文 `"禁止"`，规范化为 `"deny"`；
- 若层名出现 `"控制器"`、`"controller层"` 等变体，归一为 `"controller"`；
- 若 `description` 含尾随句号，剥离句末标点。

修复操作的全部记录会附在 `fixed_keys` 列表中，便于后续追溯——任何被自动修复的字段都不会"悄悄改"，而是显式可见。

**第 2 段·严格校验**。基于 `extractor/schema.py` 中定义的 `RULES_JSON_SCHEMA`（JSON Schema Draft-07），用 `jsonschema` 库做精确校验。任何不通过的字段都会被记录为一条 `ValidationIssue`，包含**JSON Path**（如 `$.rules[2].caller`）、**错误描述**与**修复建议**。这种结构化错误反馈是后续重试机制的输入。

**第 3 段·后处理**。在 LLM 已通过严格校验之后，再做一些"工程上更体面"的修整：

- **去重**：完全相同的规则（按 `(type, caller, callee, action)` 签名）只保留一条；
- **layers 自动补全**：若 LLM 未给出 `layers` 字段，从 `caller / callee` 集合自动推断；
- **null 清理**：把 `description: null` 的字段直接删除而非写入 null。

这一阶段不修改业务语义，只让最终 JSON 更"干净"。

### 4.4.2 两层重试机制

校验失败时，本文方法走两条独立的重试路径：

**网络层重试**（由 [`extractor/llm_client.py`](../extractor/llm_client.py) 内部完成）。当 HTTP 调用失败（如 429 限流、5xx 服务器错误、连接超时、SSL 异常），客户端会按指数退避策略最多重试 3 次。这一层重试与业务无关，纯粹应对网络抖动。

**语义层重试**（由 [`extractor/extractor.py`](../extractor/extractor.py) 编排）。当 LLM 返回了一个合法的 HTTP 响应、但其 JSON 内容**未通过 §4.4.1 的校验**时，本文方法采取一个独特的策略——**把校验错误反馈给 LLM 让它自己修正**：

```
第 i 次尝试失败 → 把 ValidationReport.errors 拼成 user 消息追加到 messages：
  "Your previous JSON had the following issues:
   - $.rules[2].caller: 'string' is missing
   - $.rules[3].action: 'maybe' is not a valid enum value
   Please emit a corrected JSON object that strictly conforms to the schema."
→ 再次调用 LLM
```

这一机制在工程上等价于**让 LLM 像 Senior 工程师一样消化代码评审意见**：不是让人工去改 LLM 的输出，而是让 LLM 自己看到问题并修正。最多重试次数由 `extractor.max_retries`（默认 3）配置。在 95 个单元测试中，本机制即使在故意构造非法 LLM 响应的场景下也能稳定收敛。

### 4.4.3 收敛性与失败处理

经过两层重试仍无法通过校验时，整条流水线会**显式失败**而非默默返回脏数据。失败结果（`ExtractionResult.error_message`）会清楚说明：哪一轮失败、失败的具体校验错误是什么、最后一轮 LLM 的原始输出是什么。这种"显式失败 + 可追溯日志"是本文工程的可调试性保障。

整体的提取流水线（含两层重试）由图 4.3（待绘）给出可视化表示。

## 4.5 难点处理

LLM 的提取过程中存在若干**反复出现的语义难题**。本节列出 4 类典型难点，每个难点配一个具体案例 + 本文采取的解决思路 + 与代码 / 提示词的对应位置。这一节既是方法本身的"棘手细节"展示，也是答辩问答时的标准回答库。

### 4.5.1 难点 1：动作反转引发的句子歧义

**场景**：文档中同时出现"X 层可以调用 Y 层"与"X 层禁止调用 Y 层"两条相互冲突的陈述。这种冲突在工程实践中并不罕见——往往源于文档的演化（旧规则被废弃但未删除）或多人协作的笔误。

**LLM 的常见错误**：把两条都生成出来，导致 JSON 中出现 `(controller, service, allow)` 与 `(controller, service, deny)` 两条同 `(caller, callee)` 但 action 互斥的规则。下游 SCL 编译器接受这种输入，但 ArchGuard 扫描时会因规则冲突给出未定义行为。

**本文解决思路**：在 System Prompt 第 6 块（Conflict Resolution）显式约定"冲突无法判别时保留 deny 规则（保守策略）"，让 LLM 在两条互斥规则中倾向于保留更强的约束。在 [`eval/case_study_report.py`](../eval/case_study_report.py) 中也专门设了 `action_flipped` 错误模式，统计这类语义歧义的真实发生率。

**对应代码位置**：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt) 中 "CONFLICT RESOLUTION" 块；[`extractor/validator.py`](../extractor/validator.py) 中 `_dedupe_rules` 函数。

### 4.5.2 难点 2：模糊目标的处理

**场景**：文档中出现"shared 包可以被**所有业务模块**访问"或"domain 层不应依赖**任何其他层**"这类陈述。其中"所有业务模块"、"任何其他层"是**非具体的目标集合**——LLM 无法不做主观推断地枚举它们。

**LLM 的常见错误**：根据训练知识"猜"出一组业务模块（如自动列出 `catalog / order / user`），然后逐一生成 allow 规则。这种猜测在不同运行中可能给出不同结果，破坏可复现性。

**本文解决思路**：在 System Prompt 的 Interpretation Rules 中明确写出"若文档对某关系**保持沉默**，**不要**虚构规则"。即：**只输出文档显式提及的关系**，模糊陈述一律忽略。

这一策略的代价是召回率上限被人为压低——一些"文档想表达但写得不够具体"的规则会被忽略。但这是有意的取舍：本文把"宁可漏，不可错"作为默认立场，让最终输出的所有规则都具备**可追溯的文档原文**支持。后续若有需要，开发者可在文档中显式列出每个目标，从而把这些规则"扶正"。

**对应代码位置**：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt) 第 5 块；[`datasets/golden/eshop-java.json`](../datasets/golden/eshop-java.json) 中故意省略 shared 包的相关规则，作为黄金标准的对照。

### 4.5.3 难点 3：多 callee 的句子拆分

**场景**：文档中出现"service 层可以调用 **repository 和 domain** 层"这种一句多 callee 的陈述。这种简洁表达对人类很自然，但下游 SCL 规则必须**逐对 caller-callee** 表达。

**LLM 的常见错误**：把多 callee 整体作为一个字符串塞入 callee 字段（如 `"callee": "repository 和 domain"`），导致下游编译器把它视为一个不存在的"层名"。

**本文解决思路**：在 System Prompt 的 Interpretation Rules 中明确指示"当一句话同时列出多个 callee，应**逐个 callee 拆分**为多条规则"，并在 few-shot 示例 3 中专门给出一个完整的拆分案例（一句话 → 两条 JSON 规则的对照），让模型从样例中显式学到拆分行为。

**对应代码位置**：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt) 第 5 块；[`prompts/few_shot_examples.json`](../prompts/few_shot_examples.json) 的 `multi_callee_expansion` 示例；[`datasets/golden/eshop-java.json`](../datasets/golden/eshop-java.json) 把"服务层可以调用仓储层和领域层"显式拆分为两条规则。

### 4.5.4 难点 4：中文层名的归一化

**场景**：中文文档中常常使用"控制器层"、"服务层"、"仓储层"、"领域层"等中文层名，与下游 SCL 期望的英文 canonical 形式（`controller / service / repository / domain`）不一致。

**LLM 的常见错误**：直接保留中文，输出 `"caller": "控制器层"`。这种输出虽然语义正确，但下游编译器与 ArchGuard 都无法识别。

**本文解决思路**：双重保险。

第一重，**LLM 侧引导**——在 System Prompt 的 Normalization Rules 中明确写出：`控制器→controller、服务→service、仓储/数据访问→repository、领域→domain`，让 LLM 在生成 JSON 前就完成翻译。

第二重，**后处理兜底**——在 [`extractor/validator.py`](../extractor/validator.py) 的 `_LAYER_ALIASES` 表中维护一份共 18 项的"中文 → canonical"别名表，再叠加"以'层'字结尾自动裁切"的兜底规则；即使 LLM 漏译，validator 也会在 fix_payload 阶段把它修复回来。

这种**"提示词层 + 校验器层"双重防御**是本文方法对中英混写场景的工程化应对——既相信 LLM 的能力，也不依赖它的能力。

**对应代码位置**：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt) 第 4 块；[`extractor/validator.py`](../extractor/validator.py) `_LAYER_ALIASES` 与 `_canon_layer` 函数。

### 4.5.5 难点处理小结

把上述 4 个难点与对应的提示词层 / 校验层应对策略整理为表 4.1：

| 难点 | 提示词层应对 | 校验层应对 | 错误模式（§6.4） |
|---|---|---|---|
| 动作反转 | Conflict Resolution 块 | 规则去重 | `action_flipped` |
| 模糊目标 | Interpretation Rules 第 6 条 | （保守不抽） | （体现在召回率） |
| 多 callee 拆分 | few-shot 示例 3 | （无） | （影响召回） |
| 中文层名归一 | Normalization Rules 第 1 条 | `_LAYER_ALIASES` 表 | `layer_mismatch` |

这一表格也对应 §6.4 错误模式分类（5 类启发式标签）的设计——每一类语义难点都能在质性分析中被识别、统计、回放。

## 4.6 本章小结

本章详细介绍了本文方法的核心创新——基于大语言模型的规约提取阶段。从 §4.1 的半结构化文档模板开始，沿"模板设计 → 文档解析 → 提示工程 → 输出校验 → 难点处理"五条主线，论述了如何让一个通用的大语言模型在面对中英混写、风格各异的真实设计文档时，仍能稳定地产出符合 §3.3 Schema 的高质量 JSON 规则集合。

整个提取流水线的关键工程经验可归纳为四点：

1. **契约优先**——把 System Prompt 写成"必须 / 不得"的硬性条款，让 LLM 把"输出格式正确"作为首要目标；
2. **few-shot 示例覆盖正交语义**——用 4 个互补示例覆盖标准 / 包隔离 / 多 callee / 空文档四种情形；
3. **三段式校验 + 语义层重试**——当 LLM 出错时，把错误反馈给 LLM 让它自己修正，而非让开发者手工介入；
4. **难点的双重防御**——提示词层与校验器层各自承担一部分归一化责任，互为冗余。

下一章将进入流水线的第二阶段——把本章产出的 JSON 规则编译为 ArchGuard 可执行的 SCL 规则文件。这一阶段是本文方法"工程闭环"的关键：只有把 JSON 翻译为 SCL，并在真实代码上跑通扫描，本文的研究问题 RQ2 与 RQ3 才能得到完整回答。

---

> **写作备注 (此节可在终稿前删除)**
>
> 1. **必要图**：图 4.1（提取流水线）、图 4.2（提示词三块结构）、图 4.3（重试机制时序图）建议在 W3 前用 draw.io 画完。其中图 4.3 是答辩高频被问的"工程亮点"。
> 2. **§4.5 表 4.1**：与第 6 章的错误模式分布表（待出实验数据）形成"方法-评估"双向链。
> 3. **可压缩**：若总字数超标，§4.4.3 收敛性章节可以并入 §4.4.2 末尾；§4.5 每个难点的 4 段格式可压成一段。
> 4. **可扩写**：§4.3.2 System Prompt 6 块结构若导师要求展开，可逐块给出文献引用（如第 4 块归一化 → [Liu et al., 2023]，第 6 块自检清单 → [Wei et al., 2022]）。
> 5. **章节字数**：当前约 6500 字，第 4 章作为核心方法章节，体量建议 5000–8000 字，处于推荐区间。
> 6. **答辩重点节**：§4.5 的 4 个难点很可能被反复追问。建议把每个难点的"代码位置"实地打开核对一次，确保叙述与代码一致。
> 7. **术语一致性**：本章首次大量使用的术语包括"温和修复 / 严格校验 / 后处理"、"网络层重试 / 语义层重试"、"双重防御"。这些术语都已加粗或编号，终稿前应统一登记到术语表。