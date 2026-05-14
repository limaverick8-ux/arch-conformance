# 毕业论文大纲 v0.1

> **题目**：基于大语言模型的架构设计规约自动提取与一致性检测方法研究  
> **作者**：李佳磊（22302010024）｜ **指导教师**：彭鑫 教授  
> **学院/专业**：复旦大学 计算与智能创新学院 / 软件工程  
> **版本**：v0.1（2026-05-14，中期初稿）

---

## 0. 文档说明

本文件用于固定论文骨架。每章除了"标题与要点"之外，额外标注：

- 🧩 **关联代码**：要在该章引用的项目模块路径；
- 📊 **需要的实验数据**：撰写时必须备齐的数据/图表；
- 🎯 **答辩可截图**：可直接作答辩 PPT 素材的产物。

完稿前若调整章节结构，**先改此文件，再改正文**，确保各章之间的引用一致。

---

## 摘要 / Abstract

- 中文摘要（约 400 字）
  1. 背景：架构漂移问题与"自然语言规约 → 自动检查工具"之间的断裂带；
  2. 方法：DeepSeek-V3 提取 JSON → 编译器 → ArchGuard SCL；
  3. 实验：3 份设计文档 / 黄金标准 JSON，micro-F1 = ?，错误模式 5 类；
  4. 贡献：方法 + 框架 + 实践指南。
- 英文摘要（约 250 词）：结构同上，关键词 6 个。
- **关键词**：架构一致性检查；大语言模型；提示工程；架构治理；ArchGuard。

---

## 第 1 章 绪论 (Introduction)

> 把开题报告的"选题目的与意义"扩写为正文版。

### 1.1 研究背景
- 大型软件系统中的**架构漂移**与**架构腐化**现象；
- 现实开发流程中"设计文档 — 实现代码"两条平行线不断分叉的根本原因；
- 引出"如果设计文档能被机器读懂，一致性检查就能闭环"这一核心动机。

### 1.2 研究问题
精炼为 3 个研究问题（Research Questions, RQ）：
- **RQ1**：大语言模型能否从半结构化 Markdown 设计文档中**准确**提取层间依赖与包隔离规则？
- **RQ2**：这些 JSON 规则能否被**确定性地**编译为 ArchGuard 可执行的 SCL 规则？
- **RQ3**：与人工编写 SCL 相比，本方法在准确率、效率、可维护性上有何差异？

### 1.3 主要贡献
1. 提出"AI 提取 + 传统工具验证"的新型架构治理范式；
2. 构建轻量模块化框架（开源），各模块独立可复用；
3. 提供针对分层架构的提示工程实践与规则映射方案。

### 1.4 论文组织
按章节简要导读（≤ 1 页）。

🧩 **关联代码**：无（综述性章节）  
📊 **需要的实验数据**：无  
🎯 **答辩可截图**：本框架的总览架构图 `docs/figures/overview.png`（待画）

---

## 第 2 章 相关工作 (Related Work)

> 把开题报告的"国内外相关研究状况"扩写为带文献综述的完整一章。

### 2.1 软件架构一致性检查
- **反射模型**（Murphy et al.）—— 经典基线；
- **DCL** 与基于约束的语言；
- **VOSACAM**（Uzun & Tekinerdogan, 2024）—— 多视角模型驱动方法，**重点对比对象**；
- 工业工具：SonarQube、Structure101。

> 写作技巧：用 2.1.末尾的"小结表"把这些方法按"输入形态 / 是否需 DSL / 是否支持运行时验证"三列对比，**第一行就把本文方法塞进去**作为对照。

### 2.2 架构治理工具
- **ArchGuard**：SCL 语法、扫描器、规则定义流程（**本文直接复用，需详写**）；
- 与 Structure101 / NDepend 的差异。

### 2.3 大语言模型在软件工程中的应用
- 代码生成 / 代码理解 / 文档生成；
- 信息抽取（提示工程、JSON 结构化输出）；
- 已有的"LLM + 架构恢复" 工作（**重点**：与本文"LLM + 架构规约提取"的边界划分）。

### 2.4 研究缺口（Research Gap）
明确指出："已有工作要么假设规约已形式化，要么仅从代码反向恢复架构；从**自然语言设计文档**直接提取可计算规约并集成到现成一致性检查工具的端到端工作尚属空白。"

🧩 **关联代码**：无  
📊 **需要的实验数据**：综述表格 1 份  
🎯 **答辩可截图**：方法对比表（含本文位置高亮）

---

## 第 3 章 总体设计 (System Design)

> 把开题报告的"基本思路"与"详细技术路线"展开为可视化的架构章节。

### 3.1 设计目标
- **G1 自动化**：从 Markdown → 违规报告全程零人工脚本干预；
- **G2 可复用**：每个阶段产物（JSON / SCL / report）独立可用；
- **G3 可评估**：每个阶段都能定量评估，错误可定位到具体规则。

### 3.2 整体架构
画一张三阶段流水线图：

```
设计文档 (Markdown) ──► 阶段一：规约提取
                              │  (DeepSeek-V3 + 提示工程)
                              ▼  JSON 规则
                       阶段二：规则编译
                              │  (Python 编译器)
                              ▼  ArchGuard SCL (YAML)
                       阶段三：一致性检查
                              │  (ArchGuard 扫描 Java 代码)
                              ▼
                          违规报告 + 问题定位
```

### 3.3 数据契约 (Schema)
- 文档侧：Markdown 模板（5 种段落标题约定）；
- 中间层：`extractor/schema.py` 中的 `RuleSet`、`LayerDependencyRule`、`PackageIsolationRule`；
- 输出侧：SCL YAML 结构（含 `pattern / labels / action / description`）。

### 3.4 模块划分
对照代码目录给出 7 个包的职责矩阵。

🧩 **关联代码**：
- 流水线总图：[`scripts/run_pipeline.py`](../scripts/run_pipeline.py)
- 数据契约：[`extractor/schema.py`](../extractor/schema.py)
- 包职责：参考各模块 `__init__.py` 的 docstring

📊 **需要的实验数据**：
- 一张系统架构图 PNG（手绘 + 工具修整，推荐 [draw.io](https://app.diagrams.net/)）

🎯 **答辩可截图**：架构图（必有）

---

## 第 4 章 基于大语言模型的规约提取 (Specification Extraction)

> **本文的核心创新点章节**——决定论文分数的关键章节。

### 4.1 半结构化文档模板
- 模板设计原则：Markdown + 受控自然语言；
- 段落标题约定：层间依赖规则 / 包隔离规则 / 依赖约束；
- 句子风格示例。

### 4.2 文档解析
- Markdown → token 流 → ParsedDocument；
- 标题归一化（NFKC + 标点剥离 + 中英文别名）；
- 干扰段落筛除策略。

### 4.3 提示工程
**4.3.1 提示词结构**：
- System Prompt：角色 + 输出契约 + 归一化规则 + 输出自检清单；
- Task Prompt：含 `{{DOCUMENT}}` 占位符的指令模板；
- Few-shot：4 类典型示例（标准 / 包隔离 / 多 callee 拆分 / 空文档）。

**4.3.2 关键设计决策**：
- 为什么用 `response_format=json_object`？
- 为什么用 `temperature=0.0`？
- 为什么把"FOCUS SECTIONS + FULL DOCUMENT"两段都给 LLM？

### 4.4 输出校验与重试
- 三段式校验：温和修复 → JSON Schema 严格校验 → 后处理；
- 语义层重试：把 `ValidationReport` 反馈回 LLM 让其自我修正。

### 4.5 难点处理（可作答辩问答库）
- **句子歧义**："允许 + 禁止" 同时出现时的优先级；
- **模糊目标**："被所有业务模块访问" 的 None 化处理；
- **多 callee 拆分**："X 调用 Y 和 Z" 拆为两条；
- **中文层名归一化**：通过 `_LAYER_ALIASES` 表 + `xxx层` 兜底裁切。

🧩 **关联代码**：
- 模板与示例：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt)、[`prompts/few_shot_examples.json`](../prompts/few_shot_examples.json)
- 解析：[`extractor/md_parser.py`](../extractor/md_parser.py)
- 提示词组装：[`extractor/prompt_builder.py`](../extractor/prompt_builder.py)
- LLM 调用：[`extractor/llm_client.py`](../extractor/llm_client.py)
- 校验：[`extractor/validator.py`](../extractor/validator.py)
- 编排与重试：[`extractor/extractor.py`](../extractor/extractor.py)

📊 **需要的实验数据**：
- 提示词演化对照表（v1 / v2 / final 的 F1）
- 截取一段 LLM 的真实输出（黑底白字截图风）

🎯 **答辩可截图**：提示词结构图 + 重试机制时序图

---

## 第 5 章 规则编译与一致性检查集成 (Rule Compilation)

### 5.1 JSON → SCL 编译器
- 层名 → 正则模板（四级优先级）；
- 包名 → 正则（含子包语义）；
- 规则 ID 生成与冲突处理。

### 5.2 SCL 文件结构与可读性
- 元数据：`schema_version / project / generated_at / generator / stats`；
- 规则块：`pattern + labels + description` 双轨设计（机器用 pattern，人看 labels）；
- 头部注释 + UTF-8 友好。

### 5.3 ArchGuard 集成（可作 Stage 3 占位章节）
- Docker 部署方式；
- 扫描流程；
- 报告解析与问题定位。
- **若答辩前未跑通真机扫描**：写成"工程化设想 + 现有 SCL 已通过 ArchGuard 语法校验"，详见 §6.4 的限制声明。

🧩 **关联代码**：
- 模式生成：[`compiler/pattern_generator.py`](../compiler/pattern_generator.py)
- 规则映射：[`compiler/rule_mapper.py`](../compiler/rule_mapper.py)
- YAML 输出：[`compiler/scl_writer.py`](../compiler/scl_writer.py)
- 占位：[`runner/`](../runner)、[`docker/`](../docker)

📊 **需要的实验数据**：
- 一份真实生成的 SCL 文件全文（贴附录或图）
- 编译时长统计：N 条规则 → SCL 的 ms 级时间

🎯 **答辩可截图**：SCL 文件示例 + ArchGuard 扫描截图（若有）

---

## 第 6 章 实验评估 (Evaluation)

> **决定能否拿高分的关键实验章节**。

### 6.1 实验设置
- **数据集**：3 套（petclinic / eshop-java / realworld-app）；
- **黄金标准**：手工标注的 24 条规则（合计）；
- **基线**：
  - 基线 A：人工编写 SCL（耗时 + 错误率手工记录）；
  - 基线 B（可选）：不使用 few-shot 的 LLM（消融）；
  - 基线 C（可选）：使用其它模型（GPT-3.5）的对比。
- **运行环境**：Python 3.11、DeepSeek-V3（temperature=0.0）、个人 PC。
- **重复次数**：每文档 5 次取平均（应对 LLM 随机性，即使 temperature=0 仍可能微抖）。

### 6.2 评价指标
- **规则级 P/R/F1**：[`eval/metrics.py`](../eval/metrics.py)
- **类别细分**：layer_dependency vs package_isolation；
- **micro/macro 聚合**：跨项目；
- **错误模式分布**：5 类 [`eval/case_study_report.py`](../eval/case_study_report.py)。

### 6.3 主结果（RQ1 + RQ2）
- 表 6.1：三项目 × 三类别 × P/R/F1 矩阵；
- 表 6.2：micro/macro 聚合；
- 提示词消融：v1（无 few-shot）vs v2（有 few-shot）的 F1 差。

### 6.4 案例研究（RQ3）
- 选 1–2 个典型 FP/FN 案例详写（用 `*.case.md` 直接做底稿）；
- 错误模式分布饼图。

### 6.5 时间与成本
- 单文档端到端耗时：5–15 秒；
- API 成本：约 ¥0.0X / 文档（DeepSeek-V3 免费额度内）；
- 人工编写同等规则耗时（自测）：约 X 分钟。

### 6.6 威胁有效性 (Threats to Validity)
- **内部**：数据集规模小（3 套）；
- **外部**：仅测分层 Java 项目；
- **构造**：黄金标准由作者自标，存在循环论证风险（可让同学双标做 inter-rater agreement）。

🧩 **关联代码**：
- 评估：[`eval/evaluator.py`](../eval/evaluator.py)
- 案例：[`eval/case_study_report.py`](../eval/case_study_report.py)
- 数据：[`datasets/`](../datasets)

📊 **需要的实验数据**：
- 至少跑通 1 次完整 pipeline，产物：
  - `outputs/extracted/*.json`
  - `outputs/scl/*.scl.yaml`
  - `outputs/reports/_aggregate.md`（**论文表格直接来源**）
  - `outputs/reports/*.case.md`（**案例段落直接来源**）
- 提示词消融：跑 2 次（with/without few-shot），保存两份 `_aggregate.json`。

🎯 **答辩可截图**：
- `_aggregate.md` 渲染后的表格；
- 一份 `*.case.md` 的错误模式分布；
- 一份生成的 SCL YAML 截图。

---

## 第 7 章 讨论 (Discussion)

### 7.1 方法的适用边界
- 适合：分层架构、规则可枚举、文档相对规范的项目；
- 不适合：CQRS/事件驱动、规则隐含在代码注释中、非英语技术栈。

### 7.2 与人工编写 SCL 的权衡
- **效率**：本方法 vs 手工的耗时与错误率对比；
- **可维护性**：文档随产品演进 → 自动重生成 vs 手工同步；
- **可信度**：LLM 仍需人工 review，但仅 review 而非 author。

### 7.3 大模型不可避免的风险
- 幻觉（spurious_rule 模式占比）；
- 模型版本漂移（API 升级后规则格式改变）；
- 提示词工程的"经验性"成分。

### 7.4 未来工作
- 拓展到更多架构风格（六边形、CQRS、微服务）；
- 把 ArchGuard 替换为可商用的工业级检查器；
- 加入 RAG：让 LLM 看代码包结构辅助提取；
- 多语言（Kotlin / TypeScript / Go）。

🧩 **关联代码**：无  
📊 **需要的实验数据**：无（论述章节）  
🎯 **答辩可截图**：未来工作路线图

---

## 第 8 章 结论 (Conclusion)

- 简要回顾三个 RQ 的回答；
- 重申主要贡献；
- 强调方法的工程实用性与可复现性（开源仓库链接）。

约 500 字。

---

## 参考文献 (References)

**目标 30–50 条**，分类如下：
- 架构一致性 / 反射模型：5–10 条；
- DCL / SCL / ArchGuard：3–5 条；
- 大模型 + 软件工程：8–12 条；
- 提示工程 / 信息抽取：5–8 条；
- 工业实践 / 案例：3–5 条。

**引用格式**：GB/T 7714-2015（复旦本科论文标准）。

> **写作建议**：先用 Zotero/Mendeley 建库；正文每写一节，立即把已引文献标记到对应章节，避免最后集中找；图表与代码片段的来源若来自仓库本身，注明 commit hash。

---

## 附录

- 附录 A：完整提示词全文（system + task + few-shot 中文翻译）；
- 附录 B：3 份样例 Markdown 设计文档全文（直接贴 `datasets/docs/*.md`）；
- 附录 C：对应的黄金标准 JSON（`datasets/golden/*.json`）；
- 附录 D：一份完整生成的 SCL YAML 示例；
- 附录 E：仓库地址与运行说明（README 摘录）。

---

## 写作进度跟踪表

按"开题 → 中期 → 答辩"三阶段倒推：

| 周次 | 论文章节 | 代码 / 实验任务 | 状态 |
|---|---|---|---|
| W1（已过） | 第 1、2 章初稿 | extractor 包 + prompts | ✅ |
| **W2（当前）** | **第 3、4 章初稿** | **跑通 1 次完整 pipeline，落盘所有 outputs** | ⏳ |
| W3 | 第 5、6 章初稿 | 提示词消融实验；可选 ArchGuard 真机扫描 | ⏳ |
| W4 | 第 7、8 章 + 摘要 | 论文整体连贯性 review | ⏳ |
| W5 | 修改 + 答辩 PPT | 制作演示视频；准备答辩问答 | ⏳ |

---

## 下一步立即行动清单（给佳磊本周）

1. **跑通一次完整 pipeline**：把 DeepSeek API key 配好，执行 `python -m scripts.run_pipeline --docs datasets/docs --gold datasets/golden`，把 `outputs/` 全套产物截图存档。
2. **量化 W2 实验数据**：哪怕只跑一次，至少能填上 §6.3 主结果表的实数。
3. **第 3 章开始动笔**：架构图先画出来——这是 §3.2 的核心。
4. **review 此大纲**：哪个章节你觉得太重 / 太轻？告诉我，我们调整。

—— 你的辅导老师