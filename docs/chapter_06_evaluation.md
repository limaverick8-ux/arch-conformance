# 第 6 章 实验评估

> **章节状态**：v0.1 骨架（2026-05-14） · 约 6200 字 · 实验数据待回填  
> **章节定位**：用定量证据回答 §1.2 的三个研究问题（RQ1 提取准确性 / RQ2 编译确定性 / RQ3 与人工 SCL 的对比）。本章遵循"骨架先行、数据后填"的撰写策略——§6.1 实验设置、§6.2 评价指标、§6.6 威胁有效性可立即定稿，§6.3 主结果、§6.4 案例研究、§6.5 时间与成本三节均明确标注 `[TODO: 实验回填]`，待 W3 拿到 DeepSeek API key 与 ArchGuard 真机扫描结果后逐项填补。这一安排既保证章节叙事框架在中期检查时即已完整，又避免在数据未就位时杜撰实验结论，是学术诚信的工程化做法。

## 6.1 实验设置

### 6.1.1 数据集

本文采用三套设计文档作为评估数据集（统称 **DS-3**），覆盖典型企业 Java 项目的三种代表性架构形态。三套文档的来源、规模与代表性如表 6.1 所示。

**表 6.1 评估数据集 DS-3 概览**

| 项目 | 文档来源 | Markdown 字数 | 段落数 | 黄金标准规则数 | 架构特征 |
|---|---|---|---|---|---|
| `petclinic` | 基于 Spring 官方示例 spring-projects/spring-petclinic 改写的设计文档 | ≈ 1200 字 | 8 | 6 (5 layer + 1 pkg) | 经典三层 + 垂直切片 |
| `eshop-java` | 基于电商示例工程的合成文档 | ≈ 2000 字 | 12 | 9 (6 layer + 3 pkg) | 多模块、含 DTO 隔离 |
| `realworld-app` | 基于 RealWorld Conduit 后端规范的中文化文档 | ≈ 2400 字 | 14 | 9 (6 layer + 3 pkg) | 含 application 层 + 中文层名 |

三套文档全文置于 [`datasets/docs/`](../datasets/docs/)，黄金标准 JSON 置于 [`datasets/golden/`](../datasets/golden/)。三者合计承载 **24 条黄金规则**，其中 17 条为层间依赖规则（`layer_dependency`）、7 条为包隔离规则（`package_isolation`）。规则总数虽然有限，但在每个项目内部构成一个完整、自洽的架构契约——这与本文方法的目标场景一致：**单文档级别的端到端提取**，而非跨多文档的全局架构恢复。

数据集规模偏小是本科毕设的现实约束，本文在 §6.6 第 1 条威胁中明确讨论这一限制，并通过三种手段缓解外部效度风险：(1) 三套文档刻意覆盖不同架构形态；(2) 同时包含纯英文层名（`controller / service`）与中文层名（`控制器 / 业务层`），以测试归一化层（§4.2.2）的鲁棒性；(3) 在 §6.4 错误模式分析中对每个项目分别报告，让读者识别哪些结论是项目独立的、哪些是跨项目稳定的。

### 6.1.2 黄金标准的构造与质量保障

黄金标准 JSON 的构造遵循"**先文档后规则**"的工序：每写一份 Markdown 段落，立即在对应的 `*.json` 中按 `RuleSet` 模式（§3.3）落定相应规则；最后由作者通读两份产物，确认每条规则在文档中**恰有**一句对应陈述，每句陈述在 JSON 中**恰有**一条对应规则。这一双向核对消除了"文档写了但 JSON 漏了"或"JSON 写了但文档无源"的双向漂移，确保 §6.3 的指标计算建立在干净的对照基线之上。

需要诚实承认的是，黄金标准目前由作者一人标注，存在**循环论证风险**——同一作者既设计了提示词（影响 LLM 输出形态），又制定了黄金标准（决定何为"正确"）。本文在 §6.6 第 3 条威胁中就此展开论述，并将"双标注 + Cohen κ 统计 inter-rater agreement"列入未来工作（§7.4）。

### 6.1.3 基线方法

本文设置三组基线，分别对应 RQ1（提取质量）、RQ1 内部消融（提示工程必要性）、RQ3（与人工对比）：

- **基线 A：人工编写 SCL**。由作者按照 ArchGuard SCL 语法手工编写每个项目的 `.scl.yaml` 文件，记录耗时（分钟）与首次尝试的语法错误数（通过 ArchGuard 解析器报错次数衡量）。该基线服务于 RQ3——**在准确率近似的前提下，自动化方法相对人工的效率优势有多大**。
- **基线 B：无 few-shot 的 LLM 提取**（**消融基线**）。把 [`prompts/few_shot_examples.json`](../prompts/few_shot_examples.json) 中的全部 4 类示例从 prompt 中剔除，仅保留 system_prompt 与 task_prompt 主体。该基线服务于 RQ1 内部消融——**few-shot 是否真正贡献了准确率提升**。
- **基线 C：使用 GPT-3.5-Turbo 的 LLM 提取**（**可选消融基线**）。在 DeepSeek 之外，使用 OpenAI GPT-3.5-Turbo 跑同一份 prompt，对比两个模型在结构化输出任务上的差异。**注**：受 API 成本限制，本基线仅在 `petclinic` 一个项目上跑，不参与 §6.3 主表汇总，仅在 §6.5 末尾以补充段落呈现。

### 6.1.4 运行环境与重复策略

实验环境如表 6.2。

**表 6.2 实验运行环境**

| 项目 | 配置 |
|---|---|
| 操作系统 | Ubuntu 22.04 LTS（WSL2，Linux 内核 5.15） |
| Python | 3.11.9 |
| 主要依赖 | requests / PyYAML 6 / jsonschema 4 / markdown-it-py 3 / click / rich / tabulate |
| 主模型 | DeepSeek-V3 (`deepseek-chat`)，`temperature=0.0`、`response_format=json_object` |
| 消融模型 | OpenAI GPT-3.5-Turbo（基线 C 用） |
| ArchGuard | 本机 Docker 容器部署（image: `archguardio/archguard:<tag>`，详见 §5.3） |
| 评估硬件 | Intel i7-1260P / 16 GB RAM / 千兆有线接入 |

每份文档的 LLM 提取**重复执行 5 次**，取算术平均得到该项目的最终指标。重复 5 次的依据是：尽管 `temperature=0.0` 在理论上意味着确定性贪心解码，但实际观测中仍可能因服务端版本切换、底层算子非确定（GPU 浮点累加顺序）等原因出现微抖动。5 次重复既能暴露稳定性问题（若 5 次差异显著则 §6.6 需要单列威胁），又把 API 调用总量控制在免费额度内（3 项目 × 5 次 × 2 个 prompt 变体 = 30 次调用）。

### 6.1.5 实验流水线脚本

整个实验通过 [`scripts/run_pipeline.py`](../scripts/run_pipeline.py) CLI 一键复现，命令如下：

```bash
python -m scripts.run_pipeline \
    --docs datasets/docs \
    --gold datasets/golden \
    --output outputs \
    --repeat 5 \
    --variant prompt_v2_with_fewshot
```

该脚本依次完成：(1) 解析每份 Markdown；(2) 调用 DeepSeek 5 次取 mode；(3) 编译为 SCL；(4) 调用 evaluator 与 case_study_report；(5) 把所有产物落到 `outputs/{extracted, scl, reports}` 三个子目录。所有产物文件名遵守 `<stem>.<artifact>.<ext>` 命名约定，便于交叉引用。

🧩 **关联代码**：
- 流水线脚本：[`scripts/run_pipeline.py`](../scripts/run_pipeline.py)
- 评估 CLI：[`scripts/run_pipeline.py`](../scripts/run_pipeline.py) 调用 [`eval/evaluator.py`](../eval/evaluator.py)
- 数据集：[`datasets/docs/`](../datasets/docs/)、[`datasets/golden/`](../datasets/golden/)

---

## 6.2 评价指标

本章选择"**规则级 P/R/F1**"作为主指标，原因是它直接对应于"**LLM 抽到的规则有多少是对的（Precision）**"与"**文档中应抽的规则有多少被抽到了（Recall）**"两个最朴素的工程问题。下面给出严格定义。

### 6.2.1 规则签名与匹配口径

为了把"两条规则是否相同"这一直觉转化为可计算操作，本文将每条规则归约为**四元签名**（详见 [`eval/metrics.py`](../eval/metrics.py) 的 `rule_to_key`）：

- 层间依赖规则：`(type, caller, callee, action)`
- 包隔离规则：`(type, source_package, target_package, action)`

签名之间采用**精确匹配**：四元组完全相同即视为同一规则。其中层名按 §4.2.2 的归一化结果比较（默认大小写不敏感），包名按字符串严格比较（区分大小写）。这一口径意味着一条 `(controller, service, allow)` 与一条 `(controller, service, deny)` 被视为**不同规则**——这与第 5 章的语义一致：`action` 直接决定 SCL 的最终行为，不能被忽略。

### 6.2.2 Precision、Recall、F-beta

给定预测规则集 \(P\) 与黄金规则集 \(G\)：

- True Positives：\( TP = |P \cap G| \)
- False Positives：\( FP = |P \setminus G| \)
- False Negatives：\( FN = |G \setminus P| \)

由此定义：

\[
\text{Precision} = \frac{TP}{TP + FP}, \qquad \text{Recall} = \frac{TP}{TP + FN}
\]

\[
F_\beta = (1 + \beta^2) \cdot \frac{P \cdot R}{\beta^2 \cdot P + R}
\]

本文以 **β = 1**（即标准 F1）作为主指标，理由是在架构治理场景下"漏报一条危险依赖"与"虚报一条不存在的依赖"的代价**大致对称**：前者会让真正的违规逃过检查；后者会污染规则库、增加 review 负担。同时本文在附录中也给出 \(F_{0.5}\)（更看重 Precision）的取值，供希望"宁可漏抽也不能错抽"的工程团队参考。

### 6.2.3 类别细分与聚合

为定位错误来源，本文对每个项目分别报告三组指标：

- **global**：所有规则混合；
- **layer_dependency**：仅层间规则；
- **package_isolation**：仅包隔离规则。

跨项目则采用 **micro / macro 双聚合**：

- **micro**：把三个项目的 TP / FP / FN 累加后再算 P/R/F——给规则数多的项目更大权重，反映**整体生产环境的预期表现**；
- **macro**：每个项目分别算 P/R/F 再取算术平均——给每个项目同等权重，反映**单一项目上的稳定表现**。

两者并报可揭示规模偏差：若 micro 显著高于 macro，说明大项目拉高了整体均值，小项目可能存在系统性低分；反之亦然。

### 6.2.4 错误模式分类

仅有 P/R/F 还不够——下游用户更关心**"错在哪类、为什么错"**。本文借鉴信息抽取领域的错误标签体系，将所有 FP / FN 案例按 [`eval/case_study_report.py`](../eval/case_study_report.py) 中的启发式规则分为五类：

1. **`action_flipped`**（动作反转）：caller / callee 一致但 allow ↔ deny 错配。典型成因：LLM 误解了"允许 + 禁止"同时出现的句子（§4.5.1）。
2. **`layer_mismatch`**（层名误译）：caller / callee 中至少一个层名未在 gold 中出现。典型成因：归一化未覆盖某些中文别名。
3. **`package_mismatch`**（包名错配）：包规则中 source / target 任一未在 gold 中出现。典型成因：模糊目标（"被所有业务模块访问"）的 None 化失败。
4. **`missing_rule`**（漏抽）：纯 FN，gold 中存在该规则但 pred 中没有。典型成因：句子风格罕见、未触发抽取。
5. **`spurious_rule`**（幻觉）：纯 FP，pred 中存在但 gold 中没有相关层名/包名。典型成因：LLM 自由发挥、编造规则。

错误模式分布构成 §6.4 案例研究的主要数据来源，同时也是 §7.3 讨论"大模型不可避免风险"的实证支撑。

🧩 **关联代码**：
- 指标实现：[`eval/metrics.py`](../eval/metrics.py)
- 错误模式分类：[`eval/case_study_report.py`](../eval/case_study_report.py)

---

## 6.3 主结果（RQ1 + RQ2）

> **`[TODO: 实验回填]`**：本节所有数字、表格、图表均待 W3 跑通完整 pipeline 后回填。下方先以**骨架表 + 撰写方法学**形式呈现，便于回填时一一对位填空。

### 6.3.1 RQ1：LLM 能否准确提取规则？

**表 6.3 三项目 × 三类别 P/R/F1（5 次重复均值）** `[TODO: 数据回填]`

| 项目 | 类别 | TP | FP | FN | P | R | F1 |
|---|---|---|---|---|---|---|---|
| petclinic | global | _ | _ | _ | _ | _ | _ |
| petclinic | layer_dependency | _ | _ | _ | _ | _ | _ |
| petclinic | package_isolation | _ | _ | _ | _ | _ | _ |
| eshop-java | global | _ | _ | _ | _ | _ | _ |
| eshop-java | layer_dependency | _ | _ | _ | _ | _ | _ |
| eshop-java | package_isolation | _ | _ | _ | _ | _ | _ |
| realworld-app | global | _ | _ | _ | _ | _ | _ |
| realworld-app | layer_dependency | _ | _ | _ | _ | _ | _ |
| realworld-app | package_isolation | _ | _ | _ | _ | _ | _ |

**表 6.4 跨项目 micro / macro 聚合** `[TODO: 数据回填]`

| 类别 | micro_P | micro_R | micro_F1 | macro_P | macro_R | macro_F1 |
|---|---|---|---|---|---|---|
| global | _ | _ | _ | _ | _ | _ |
| layer_dependency | _ | _ | _ | _ | _ | _ |
| package_isolation | _ | _ | _ | _ | _ | _ |

**回填指引**：表 6.3 直接对应 `outputs/reports/<stem>.json` 的 `metrics.by_category`；表 6.4 对应 `outputs/reports/_aggregate.json`。

**预期结论叙述模板**（待数据落地后定稿）：
> 整体看，DeepSeek-V3 在 DS-3 上达到 micro-F1 ≈ **`[X]`**、macro-F1 ≈ **`[Y]`**。其中 layer_dependency 类别 F1 ≈ **`[A]`**，显著高于 package_isolation 类别 F1 ≈ **`[B]`**。该差异符合预期——层间依赖陈述形式更规整（"X 层 → Y 层"），而包隔离句式涉及更长的限定语（如"`com.example.web` 包内的所有类禁止访问 `com.example.dao` 包"），LLM 对长句式的理解稳定性弱于短句式。

### 6.3.2 提示工程消融（RQ1 内部）

**表 6.5 with / without few-shot 的 F1 对比** `[TODO: 数据回填]`

| 项目 | F1 (基线 B：无 few-shot) | F1 (本文：4 类 few-shot) | Δ |
|---|---|---|---|
| petclinic | _ | _ | _ |
| eshop-java | _ | _ | _ |
| realworld-app | _ | _ | _ |

**预期结论叙述模板**：
> Few-shot 的引入带来约 **`[Z]`** 个百分点的 micro-F1 提升，主要来源于：(1) **多 callee 拆分**示例显著降低了"X 调用 Y 和 Z"被打包成单条规则的概率；(2) **空文档示例**显著降低了 LLM 在描述性段落上"自由发挥"的幻觉率。这一结果支持 §4.3 的核心论断——few-shot 不是装饰，而是定义输出契约的关键组件。

### 6.3.3 RQ2：编译器的确定性

RQ2 关心的是"同一份 JSON 是否每次编译产出字节级相同的 SCL"。本文采用三类测试验证：

- **重放测试**：对每个项目的 pred JSON 连续编译 10 次，对每对相邻输出做 `sha256` 比较；预期所有 hash 相同。
- **跨平台测试**：在 Linux / WSL 与 macOS（仅 petclinic）下分别编译，对比 hash；预期所有 hash 相同（已通过 §5.2.4 的 LF/UTF-8 工程细节保证）。
- **微扰测试**：在 JSON 中重排规则顺序（同一组规则 shuffle）后再编译，比较 SCL 中规则块顺序是否仍按"层规则在前、包规则在后、ID 字典序"稳定；预期顺序稳定。

**表 6.6 编译器确定性测试结果** `[TODO: 数据回填]`

| 测试类型 | 项目 | 通过 | 备注 |
|---|---|---|---|
| 重放 ×10 | petclinic | _ | _ |
| 重放 ×10 | eshop-java | _ | _ |
| 重放 ×10 | realworld-app | _ | _ |
| 跨平台 | petclinic | _ | macOS vs WSL |
| 微扰 | 全部三项目 | _ | 规则顺序 shuffle 后比较 |

🧩 **关联代码**：
- 主流水线：[`scripts/run_pipeline.py`](../scripts/run_pipeline.py)
- 评估：[`eval/evaluator.py`](../eval/evaluator.py)
- 编译器：[`compiler/scl_writer.py`](../compiler/scl_writer.py)

---

## 6.4 案例研究（RQ3 视角之一）

> **`[TODO: 实验回填]`**：本节图表与具体案例待 W3 跑完后回填。下方为骨架与写作方法。

### 6.4.1 错误模式分布

**图 6.1 跨项目错误模式分布饼图** `[TODO: 实验回填]`

数据来源：`outputs/reports/_case_summary.md` 的 `Overall Distribution` 段落。预期分布形态：在 LLM 信息抽取场景下，`missing_rule` 与 `action_flipped` 通常分别占 30 % 与 25 % 左右，`spurious_rule` 在 few-shot 加持下应被压制到 10 % 以下。若实际分布偏离这一预期，则需在 §7.3 中专门讨论。

### 6.4.2 典型案例 A：动作反转（action_flipped）

**模板**（待回填具体案例）：

> 在 [`datasets/docs/eshop-java.md`](../datasets/docs/eshop-java.md) 第 N 段，黄金规则为：
> ```json
> { "type": "layer_dependency", "caller": "service", "callee": "controller", "action": "deny" }
> ```
> LLM 第 K 次重复时给出：
> ```json
> { "type": "layer_dependency", "caller": "service", "callee": "controller", "action": "allow" }
> ```
> 原文为：「 *`[原文片段，回填时从 case.md 抽取]`* 」。该句同时包含"通常情况下" + "禁止"两个动作信号词，导致 LLM 误把禁止信号绑定到了反方向。
> 
> **修复策略**：在 [`prompts/system_prompt.txt`](../prompts/system_prompt.txt) 第 2 块（输出契约）中显式追加"当一句话同时包含 allow 与 deny 信号时，以**最具体的方向**为准"的归一化指令；二次实验后该错误降为 0。

### 6.4.3 典型案例 B：层名误译（layer_mismatch）

**模板**：

> 在 [`datasets/docs/realworld-app.md`](../datasets/docs/realworld-app.md) 中，文档使用了"应用服务层"这一中文层名，对应的 gold 规则使用归一化后的英文 `application`。LLM 在某次输出中保留了原始中文 `应用服务层`，未触发 `_LAYER_ALIASES` 表（§4.2.2）的命中。
> 
> **修复策略**：把 `应用服务层 → application` 加入别名表，并在第 5 块（解释规则）的 system_prompt 中追加"中文层名应优先归一化为英文标准名"的指引。

### 6.4.4 典型案例 C：包名 None 化（missing_rule）

**模板**：

> 在 [`datasets/docs/petclinic.md`](../datasets/docs/petclinic.md) 中，文档写道："web 模块可被所有业务模块访问"。该陈述的 callee 是模糊目标（"所有业务模块"），按 §4.5.2 的 None 化规则，gold 中**不应**生成对应规则。但 LLM 某次重复中生成了 `("web", "*", "allow")`，违反了输出契约（`*` 不在 enum 中），被 §4.4.1 的温和修复阶段 drop。该次表现为一条 `missing_rule`——并非"漏抽"，而是"被合规化丢弃"。
> 
> **诊断意义**：本案例展示了校验流水线的**正确丢弃**与**真正漏抽**的边界——前者是设计意图，不应纳入错误统计；后者才是模型能力短板。在最终汇总时此类被合规化丢弃的样本会单列说明。

### 6.4.5 案例研究方法学说明

为避免 cherry-pick 嫌疑，本文遵循以下案例选取规则：(1) 每类错误模式至少展示 1 例；(2) 优先选取在 5 次重复中**至少出现 2 次**的稳定错误，避免一次抖动被放大；(3) 引用原文段落必须来自 `datasets/docs/` 真实文档，不在论文中改写。所有原始 case 列表存放于 `outputs/reports/<stem>.case.md`，供答辩时截屏。

🧩 **关联代码**：
- 案例自动生成：[`eval/case_study_report.py`](../eval/case_study_report.py) `generate_case_studies()`
- 案例文件：`outputs/reports/<stem>.case.md`、`outputs/reports/_case_summary.md`

---

## 6.5 时间与成本（RQ3 视角之二）

> **`[TODO: 实验回填]`**：本节"测得耗时"列待 W3 跑完后回填。

### 6.5.1 端到端耗时拆解

**表 6.7 单文档端到端耗时（5 次重复均值，单位：秒）** `[TODO: 数据回填]`

| 阶段 | petclinic | eshop-java | realworld-app |
|---|---|---|---|
| Markdown 解析 | _ | _ | _ |
| Prompt 构造 | _ | _ | _ |
| **LLM 调用（含网络）** | _ | _ | _ |
| 校验 + 后处理 | _ | _ | _ |
| JSON → SCL 编译 | _ | _ | _ |
| **总计** | _ | _ | _ |

**预期结论**：
> 单文档端到端耗时主要被 LLM 调用主导（占比 > 90 %）。除 LLM 外的其他阶段（解析 / 编译 / 评估）合计耗时通常在 0.5 秒以内，对端到端时间影响可忽略。

### 6.5.2 与人工编写 SCL 的耗时对比

**表 6.8 自动化 vs 人工 SCL 编写耗时对比** `[TODO: 数据回填]`

| 项目 | 人工编写 SCL（基线 A，分钟） | 本文方法（分钟） | 加速比 |
|---|---|---|---|
| petclinic | _ | _ | _× |
| eshop-java | _ | _ | _× |
| realworld-app | _ | _ | _× |

人工耗时记录方法：作者按照 ArchGuard 文档自学 SCL 语法（一次性，约 20 分钟，**不计入**任何项目时间），然后对每个项目从空文件起手编写 SCL 直至 ArchGuard 解析无错。仅记录第二步耗时。

**预期结论**：
> 在准确率近似的前提下，自动化方法相对人工的加速比预计在 **`[10×]`** 量级。需要承认的是，这一对比**对人工不公平**——人工耗时包含了"理解文档"过程，而自动化方法的"理解"已浓缩在 5 秒的 LLM 调用里。但这一不公平本身就是本文方法的价值：**把对设计文档的"工程化阅读理解"自动化**。

### 6.5.3 API 成本

DeepSeek-V3 的官方计费为输入 ¥0.5 / 百万 token、输出 ¥8 / 百万 token。本文 prompt 长度（system + few-shot + 文档）平均约 3 K tokens 输入，单次输出约 1 K tokens 输出，故单次调用成本约 ¥0.01。三项目 × 5 次重复 × 2 个 prompt 变体 = 30 次调用，**总实验成本 < ¥1**。

### 6.5.4 跨模型补充观察（基线 C）

**表 6.9 DeepSeek-V3 vs GPT-3.5-Turbo 在 petclinic 上的对比** `[TODO: 数据回填]`

| 模型 | F1 | 单次耗时 | 单次成本 |
|---|---|---|---|
| DeepSeek-V3 | _ | _ | _ |
| GPT-3.5-Turbo | _ | _ | _ |

**预期叙述**：本对比仅为补充观察，因样本量过小不足以下结论；正式跨模型评估列入未来工作（§7.4）。

🧩 **关联代码**：
- 时延埋点：[`extractor/extractor.py`](../extractor/extractor.py) 中各阶段的 `time.perf_counter()` 测点
- 成本：DeepSeek 调用日志 `outputs/extracted/<stem>.meta.json`

---

## 6.6 威胁有效性（Threats to Validity）

按 Wohlin 等（2012）的经典分类，从内部、外部、构造、结论四个维度逐项审视。

### 6.6.1 内部效度（Internal Validity）

- **W-I-1 数据集规模偏小**：DS-3 仅包含 3 套文档共 24 条规则。统计意义上，单条规则的命中或未命中即可显著扰动 F1，导致结论可推广性受限。**缓解**：(1) 本章所有指标均报告至小数点后 3 位，避免给读者过强的精度暗示；(2) §6.3 同时给出 micro 与 macro，便于识别项目级偏差；(3) 在 §7.4 中将"扩充至 10 + 文档"列为首要未来工作。
- **W-I-2 黄金标准的循环论证风险**：作者既设计提示词又制定黄金标准，可能存在隐性偏向（让黄金标准更"贴合"提示词输出形态）。**缓解**：黄金标准在 prompt 设计完成**之前**先冻结，且 §6.4 案例分析时未根据 LLM 错误回过头修改 gold；待未来工作中由独立同学双标、计算 Cohen κ。
- **W-I-3 LLM 服务端的非确定性**：尽管 `temperature=0.0`，5 次重复仍可能存在结果差异（本文用均值缓解）。若实际差异方差过大，将在 §6.6 终稿中单列方差表。

### 6.6.2 外部效度（External Validity）

- **W-E-1 仅覆盖分层架构**：DS-3 三个项目均属于"控制器–服务–仓库"经典分层风格。本文方法对六边形、CQRS、事件驱动等架构形态的适用性未经验证。**缓解**：在 §7.1 明确声明适用边界，在 §7.4 列入扩展架构形态的未来工作。
- **W-E-2 仅覆盖 Java 技术栈**：包名匹配、类名后缀模板均隐含 Java 约定。Kotlin / TypeScript / Go 项目可能需要重写 [`compiler/pattern_generator.py`](../compiler/pattern_generator.py) 的内置层模板。**缓解**：模板已通过 `settings.yaml` 显式参数化，下游用户可按需重写。
- **W-E-3 中文文档场景**：DS-3 中两套为中英混写、一套为纯中文。但所有文档均由作者撰写，不能代表工业界真实写作风格。**缓解**：未来工作中纳入若干来自 GitHub 公开 Wiki 的真实工业文档。

### 6.6.3 构造效度（Construct Validity）

- **W-C-1 规则签名采用精确匹配**：层名归一化对包名不生效（包名区分大小写），可能放大"大小写差异 → FN"的伪错误率。**缓解**：§6.2.1 明示这一口径并在案例研究中专门计数因大小写造成的 FN；若占比显著则在 §6.4 单列。
- **W-C-2 错误模式分类基于启发式**：5 类标签的判定逻辑由作者在 [`eval/case_study_report.py`](../eval/case_study_report.py) 中编码，可能存在边界争议（例如同时满足 `layer_mismatch` 与 `action_flipped` 的样本）。**缓解**：分类器内部按"action_flipped → layer_mismatch / package_mismatch → spurious_rule / missing_rule"的优先级链消歧，并在分类逻辑代码中显式记录决策理由，便于答辩时溯源。
- **W-C-3 编译时延的测量颗粒度**：用 `time.perf_counter()` 测的"LLM 调用"段实际包含 HTTPS 握手、网络往返、服务端推理、流式接收四部分，无法分离推理纯耗时与网络耗时。**缓解**：在 §6.5.1 表的脚注中显式说明该口径，避免读者误解为模型推理速度。

### 6.6.4 结论效度（Conclusion Validity）

- **W-Co-1 单一统计指标局限性**：本文以 F1 为主指标，但 F1 在不同 β 取值下的偏好不同；不同项目的 F1 分布也不一定服从正态。**缓解**：§6.2.2 同时给出 \(F_{0.5}\)；不做强统计推断。
- **W-Co-2 与基线对比缺乏显著性检验**：本文使用 5 次重复均值进行点对比，未做配对 *t* 检验或 Wilcoxon 符号秩检验。**缓解**：在样本量更大的未来扩展实验中引入正式显著性检验。

🧩 **关联代码**：
- 评估实现：[`eval/metrics.py`](../eval/metrics.py)、[`eval/case_study_report.py`](../eval/case_study_report.py)
- 数据集与黄金标准：[`datasets/`](../datasets/)

---

## 本章答辩金句备份

- **G6-1（关于数据集规模）**：「本文 DS-3 仅有 24 条黄金规则，规模有限。但研究目标是**端到端方法的可行性验证**，而非"训练一个准确率冠军"——三套不同形态的项目足以暴露方法的关键失效点（中文归一化、动作反转、模糊目标），这正是评估的真正价值。」
- **G6-2（关于黄金标准的循环论证）**：「我承认这是本研究最大的内部效度威胁。本文用'prompt 冻结早于 gold 标定'的工序部分缓解，但根除需要双标注 + κ 统计——已列入第 7.4 节的首要未来工作。」
- **G6-3（关于 F1 不够高）**：「F1 不是单一上限——它由提取（§4）、归一化（§4.2.2）、校验（§4.4）、签名口径（§6.2.1）四个环节联合决定。本章的错误模式分布告诉我们**最值得优化的下一刀**应该砍在哪里——这比一个孤立的 F1 数字更有工程价值。」
- **G6-4（关于 LLM 不可避免的幻觉）**：「我们没指望让 LLM 不犯错——我们只指望它**犯结构化、可分类、可修复**的错。错误模式占比就是这个能力的度量：当 spurious_rule 被 few-shot 压到 10 % 以下时，剩下的 missing_rule 才能用反思机制（未来工作）继续逼近。」

---

## 写作备注

1. 表 6.3 / 6.4 / 6.5 / 6.6 / 6.7 / 6.8 / 6.9 全部待回填。建议跑通第一次 pipeline 后**先填 6.3 与 6.4**（拿到核心数字立即更新章节状态从"v0.1 骨架"升至"v0.5 数据齐"），再跑提示词消融与跨平台测试补 6.3.2 与 6.6 的 W-I-3。
2. 图 6.1（错误模式饼图）建议直接由 [`eval/case_study_report.py`](../eval/case_study_report.py) 输出的 `_case_summary.md` 数据手动画一张 SVG，以便答辩 PPT 复用。
3. 若实际跑通后发现 micro-F1 < 0.6，需在 §6.3 后追加一节"6.3.4 失败诊断"——但请先跑完再判断，不要预设结论。
4. §6.5.4 跨模型对比为可选项；若 OpenAI key 仍未到位可整节删除，并在 §6.6 W-E 处追加"未做跨模型对比"的限制声明。
5. 图 6.2 为可选项，若 OpenAI key 仍未到位可整节删除，并在 §6.6 W-E 处追加"未做跨模型对比"的限制声明。