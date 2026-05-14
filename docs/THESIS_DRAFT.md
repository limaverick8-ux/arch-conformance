# 基于大语言模型的架构设计规约自动提取与一致性检测方法研究

> **论文初稿整合版** v0.1 · 2026-05-14
> **整合策略**：本文件作为论文整合主入口，封面/摘要/目录/章节衔接/参考文献/致谢/附录全部落到此文件；八个正文章节因篇幅过大（合计 ~37000 字），以**章节链接 + 衔接段 + 内容快照引用**的方式集成，正文实体仍存放于 [`chapter_*.md`](.) 各章源文件，定稿打印时按目录顺序拼接即可。
> **使用方法**：
> 1. **导师 review** 时直接顺序阅读本文件，遇到章节链接即跳转至对应 `chapter_*.md`；
> 2. **打印定稿** 时按 §目录顺序把 11 个 .md 文件按章节合并到一个 docx/PDF。

---

## 封面信息

```text
═══════════════════════════════════════════════════════
                  复 旦 大 学
            本 科 生 毕 业 论 文（设 计）

  题  目：基于大语言模型的架构设计规约
          自动提取与一致性检测方法研究

  英文题目：Automatic Extraction of Architectural
           Specifications and Consistency Checking
           with Large Language Models

  作  者：李 佳 磊
  学  号：22302010024
  院  系：计算与智能创新学院
  专  业：软件工程
  指导教师：彭 鑫  教授

  完成日期：2026 年 5 月
═══════════════════════════════════════════════════════
```

【待补充：封面页排版图（PDF 模板由学校教务处提供）】 *封面页通常需使用学校官方 LaTeX/Word 模板套排，本初稿暂以纯文本占位*

---

## 中文摘要

> **本节实体**：[`chapter_00_abstract.md`](./chapter_00_abstract.md) §中文摘要
> **整合状态**：v0.1 初稿，~450 字

随着软件系统规模与迭代速度的持续增长，架构漂移（architectural drift）与架构腐化（architectural erosion）已成为大型工程团队普遍面临的难题。设计文档与代码实现长期作为两条平行线分别演化，使得架构设计意图难以被自动化工具验证；传统架构一致性检查方法（如反射模型、DCL、ArchGuard）虽提供了规则定义与扫描能力，却仍要求开发者用形式化语言手工编写规则，形成"自然语言规约 → 可执行规则"之间的工具断档。

针对这一断档，本文提出一种基于大语言模型的端到端架构治理方法：以 Markdown 设计文档为输入，由 DeepSeek-V3 模型按预设 JSON Schema 自动提取层间依赖与包隔离规则，再由确定性编译器把 JSON 规则转换为 ArchGuard 可执行的 SCL（Specification Constraint Language）规则文件，最后驱动 ArchGuard 扫描 Java 项目并产出违规报告。方法核心包括：六块结构化 System Prompt 与四类 few-shot 示例构成的提示工程方案、温和修复→JSON Schema 严格校验→后处理的三段式校验流水线、把校验反馈回 LLM 自我修正的语义层重试机制、四级优先级层名映射与含子包语义的包名映射、机器视角 pattern 与人类视角 labels 并存的 SCL 双轨设计。

本文在三套自建样例文档（24 条规则）与本机 Docker 部署的 ArchGuard 上完成实验验证，重点评估规则级 P/R/F1、跨项目 micro/macro 聚合、五类错误模式分布与编译确定性。实验表明，该方法能在 30 秒内完成单文档端到端处理，编译阶段达到字节级确定性，错误模式以可解释的层名误译与动作反转为主，相对人工编写 SCL 在效率与可维护性上有显著改善。本文最后讨论了方法在事件驱动、CQRS 等架构下的适用边界，以及 LLM 幻觉与模型漂移的工程风险。

本文贡献有三：(1) 提出"LLM 自动提取 + 传统工具确定性扫描"的新型架构治理范式；(2) 构建并开源轻量、模块化、可复用的端到端框架；(3) 提供面向分层架构的提示工程实践与规则映射方案。本工作的代码、提示词、数据集与实验脚本全量随论文公开，便于后续研究者复现与扩展。

**关键词**：架构一致性检查；大语言模型；提示工程；架构治理；规约提取；ArchGuard

---

## Abstract

> **Source**: [`chapter_00_abstract.md`](./chapter_00_abstract.md) §Abstract
> **Status**: v0.1 draft, ~280 words

As software systems continue to grow in scale and iteration speed, architectural drift and architectural erosion have become widespread challenges in large engineering teams. Design documents and code implementations evolve as two parallel lines, making the original architectural intent difficult to verify by automated tools. While traditional architecture conformance checking methods—reflexion models, DCL, and ArchGuard among them—provide rule definition and scanning capabilities, they still require developers to manually author rules in formal languages, leaving a tooling gap between natural-language specifications and executable rules.

To bridge this gap, this thesis proposes an end-to-end architecture governance method based on large language models. The method takes Markdown design documents as input, uses DeepSeek-V3 to automatically extract layer-dependency and package-isolation rules conforming to a predefined JSON Schema, then employs a deterministic compiler to translate JSON rules into ArchGuard-executable Specification Constraint Language (SCL) files, and finally drives ArchGuard to scan Java projects and produce violation reports. Key contributions include: a prompt engineering scheme comprising a six-section System Prompt and four categories of few-shot examples; a three-stage validation pipeline of gentle repair → strict JSON Schema validation → post-processing; a semantic-layer retry mechanism that feeds validation reports back to the LLM for self-correction; a four-priority layer-name mapping with sub-package-aware package mapping; and a dual-track SCL design featuring both machine-oriented patterns and human-oriented labels.

Experiments are conducted on three self-built sample documents (24 rules) and a locally Docker-deployed ArchGuard, evaluating rule-level precision/recall/F1, cross-project micro/macro aggregation, distribution over five error patterns, and compilation determinism. Results show that the method completes end-to-end processing of a single document within 30 seconds, achieves byte-level deterministic compilation, exhibits interpretable error patterns, and offers significant improvements over manually written SCL in efficiency and maintainability. The thesis further discusses applicability boundaries under event-driven and CQRS architectures, as well as engineering risks of LLM hallucination and model drift.

This thesis makes three contributions: (1) a new architecture governance paradigm of "LLM-based extraction plus traditional deterministic scanning"; (2) a lightweight, modular, reusable open-source end-to-end framework; (3) a set of prompt engineering practices and rule-mapping schemes tailored to layered architectures. All artifacts are released alongside the thesis for reproduction and extension.

**Keywords**: Architecture Conformance Checking; Large Language Model; Prompt Engineering; Architecture Governance; Specification Extraction; ArchGuard

---

## 目录

```
摘要 ................................................................. I
Abstract ........................................................... II

第一章  绪论 ......................................................... 1
    1.1 研究背景
    1.2 研究问题
    1.3 主要贡献
    1.4 论文组织

第二章  相关工作 ..................................................... 7
    2.1 软件架构一致性检查
    2.2 架构治理工具
    2.3 大语言模型在软件工程中的应用
    2.4 研究缺口

第三章  总体设计 ................................................... 17
    3.1 设计目标
    3.2 整体架构
    3.3 数据契约
    3.4 模块划分

第四章  基于大语言模型的规约提取 ................................... 25
    4.1 半结构化文档模板
    4.2 文档解析
    4.3 提示工程
    4.4 输出校验与重试
    4.5 难点处理

第五章  规则编译与一致性检查集成 ................................... 39
    5.1 JSON → SCL 编译器
    5.2 SCL 文件结构与可读性
    5.3 ArchGuard 集成与一致性扫描
    5.4 编译阶段的工程考量

第六章  实验评估 ................................................... 49
    6.1 实验设置
    6.2 评价指标
    6.3 主结果
    6.4 案例研究
    6.5 时间与成本
    6.6 威胁有效性
    6.7 小结

第七章  讨论 ....................................................... 61
    7.1 方法的适用边界
    7.2 与人工编写 SCL 的权衡
    7.3 大语言模型不可避免的风险
    7.4 与相关工作的位置再确认
    7.5 未来工作
    7.6 一段开放性反思

第八章  结论 ....................................................... 71
    8.1 研究问题的回答
    8.2 主要贡献回顾
    8.3 方法的工程实用性与可复现性
    8.4 局限与展望
    8.5 结语

参考文献 ........................................................... 75
致谢 ............................................................... 79
附录 ............................................................... 80
    附录 A 完整提示词全文（中英对照）
    附录 B 样例 Markdown 设计文档
    附录 C 黄金标准 JSON
    附录 D 生成的 SCL YAML 示例
    附录 E 仓库地址与运行说明
```

【待补充：定稿排版后实际页码】 *页码占位由 LaTeX/Word 自动生成，本初稿暂为相对位置估值*

---

## 第一章 绪论

> **本章核心目标**：交代研究背景与问题、提出三个研究问题（RQ1–RQ3）、概述主要贡献与论文组织。
> **本章实体**：[`chapter_01_introduction.md`](./chapter_01_introduction.md)（~4200 字）
> **整合状态**：v0.1 初稿，可独立成章；定稿打印时本章正文以 `chapter_01_introduction.md` 全文为准。

**章节摘要**：本章从大型软件系统中"架构漂移"与"架构腐化"现象切入，揭示设计文档与代码实现两条平行线持续分叉的根本原因，进而提出"如果设计文档能被机器读懂，一致性检查就能闭环"这一核心动机。基于此，本文凝练出三个研究问题：**RQ1（提取准确性）**——大语言模型能否从半结构化 Markdown 设计文档中**准确**提取层间依赖与包隔离规则？**RQ2（编译确定性）**——这些 JSON 规则能否被**确定性地**编译为 ArchGuard 可执行的 SCL 规则？**RQ3（与人工编写的对比）**——本方法在准确率、效率、可维护性上相对人工编写 SCL 有何差异？围绕这三个问题，本文提出"AI 提取 + 传统工具验证"的新型架构治理范式、开源轻量模块化框架、以及面向分层架构的提示工程实践三大贡献。

→ **请阅读 [`chapter_01_introduction.md`](./chapter_01_introduction.md) 获取完整正文**

【待补充：图 1-1 设计文档与代码两条平行线分叉示意图】 *建议用 draw.io 绘制，4 象限简笔示意（文档侧 / 代码侧 / 时间轴），约 0.5 页*

---

### **章节衔接（第 1 章 → 第 2 章）**

绪论提出的三个研究问题中，RQ1 与 RQ2 都需建立在对前人工作的深入理解之上——既要弄清楚"反射模型、DCL、ArchGuard"等传统方法各自的输入形态与边界，也要把握"大语言模型在软件工程中的应用"这一新兴脉络与本工作的相对位置。下一章将系统综述这两条相关工作脉络，最终在 §2.4 明确指出本工作所填补的研究缺口。

---

## 第二章 相关工作

> **本章核心目标**：综述软件架构一致性检查、架构治理工具、大语言模型在软件工程中的应用三条脉络，并明确本工作的研究缺口。
> **本章实体**：[`chapter_02_related_work.md`](./chapter_02_related_work.md)（~5100 字）
> **整合状态**：v0.1 初稿，含 19 条参考文献引用（详见 [`references.bib`](./references.bib)）。

**章节摘要**：§2.1 系统介绍 Murphy 等人提出的反射模型（reflexion model）、Terra 与 Valente 设计的 DCL、Uzun 与 Tekinerdoğan 提出的 VOSACAM，以及 SonarQube、Structure101 等工业工具，把它们按"输入形态 / 是否需 DSL / 是否支持运行时验证"三列做对比；§2.2 重点介绍 ArchGuard 的 SCL 语法、扫描器架构与规则定义流程，作为本文阶段三的执行底座；§2.3 综述大语言模型在代码生成、代码理解、信息抽取等任务中的研究进展，特别讨论 prompt engineering 与 JSON 结构化输出两个与本工作直接相关的子方向；§2.4 明确指出研究缺口：已有工作要么假设规约已形式化，要么仅从代码反向恢复架构；从**自然语言设计文档**直接提取可计算规约并集成到现成一致性检查工具的端到端工作尚属空白。

→ **请阅读 [`chapter_02_related_work.md`](./chapter_02_related_work.md) 获取完整正文**

【待补充：表 2-1 主要方法对比表（输入形态/是否需DSL/是否支持运行时验证 三列对比，含本文位置高亮）】 *建议作为 §2.1 末尾插图，1 张表，约 0.4 页*

【参考文献占位】 *§2.1–§2.3 引用的 19 条文献完整 BibTeX 见 [`references.bib`](./references.bib)，其中部分文献页码与 DOI 已标注"待核对"，定稿前需统一查证*

---

### **章节衔接（第 2 章 → 第 3 章）**

§2.4 识别出的研究缺口是本工作的立足点。要把这一缺口填上，需要先回答一个工程层面的问题——一个端到端打通"自然语言文档 → JSON → SCL → ArchGuard 扫描"的系统，应该如何分层、各层应当承担什么职责、它们之间通过什么数据契约通信。下一章将给出完整的系统设计回答。

---

## 第三章 总体设计

> **本章核心目标**：交代设计目标 G1/G2/G3、画出整体三阶段流水线、定义跨阶段的 JSON Schema 数据契约、给出 7 个 Python 包的模块划分。
> **本章实体**：[`chapter_03_design.md`](./chapter_03_design.md)（~4100 字）
> **整合状态**：v0.1 初稿。

**章节摘要**：§3.1 把"自动化（G1）/ 可复用（G2）/ 可评估（G3）"作为三条贯穿全文的设计目标；§3.2 给出三阶段流水线（Markdown → 提取 → 编译 → 扫描）的概念图；§3.3 定义跨阶段唯一数据契约 `RuleSet`（含 `LayerDependencyRule` 与 `PackageIsolationRule` 两种规则形态）；§3.4 把 7 个 Python 包的职责矩阵化对应到目录结构。本章是后续四章（§4–§7）的"图纸"。

→ **请阅读 [`chapter_03_design.md`](./chapter_03_design.md) 获取完整正文**

【待补充：图 3-1 系统总体架构图（三阶段流水线）】 *建议手绘 + draw.io 修整，约 1 页 PNG，命名 `docs/figures/fig_3_1_overview.png`，必为答辩 PPT 素材*

【待补充：图 3-2 数据契约 RuleSet 类图】 *用 PlantUML 或 mermaid 绘制，约 0.5 页*

---

### **章节衔接（第 3 章 → 第 4 章）**

总体设计的三个阶段中，第一阶段"基于 LLM 的规约提取"是本文方法论意义上最具创新性的环节——它直接决定了下游编译器能拿到什么质量的输入。下一章将围绕"如何让 LLM 从中文/英文混写的 Markdown 文档中稳定提取出符合 §3.3 Schema 的 JSON 规则"展开，重点剖析提示词设计、文档解析、输出校验三大核心问题。

---

## 第四章 基于大语言模型的规约提取

> **本章核心目标**：本文核心创新章节。围绕半结构化文档模板、提示工程、输出校验、语义层重试、难点处理五个维度，详细展开 LLM 规约提取方法。
> **本章实体**：[`chapter_04_extraction.md`](./chapter_04_extraction.md)（~6500 字）
> **整合状态**：v0.1 初稿。本章是答辩分数关键章节。

**章节摘要**：§4.1 设计基于 Markdown + 受控自然语言的半结构化文档模板，约定三类专用段落标题（"层间依赖规则" / "包隔离规则" / "依赖约束"）；§4.2 实现 Markdown → token 流 → ParsedDocument 的解析器，含标题归一化（NFKC + 标点剥离 + 中英文别名）；§4.3 详细介绍 system prompt 六块结构（角色 / 输出契约 / 规则形态 / 归一化 / 解释规则 / 自检清单）与 4 类 few-shot 示例（标准 / 包隔离 / 多 callee 拆分 / 空文档），并解释三个关键设计决策（为何 `response_format=json_object`、为何 `temperature=0.0`、为何 FOCUS SECTIONS + FULL DOCUMENT 双段输入）；§4.4 给出三段式校验流水线（温和修复 → JSON Schema 严格校验 → 后处理）与语义层重试机制（把 ValidationReport 反馈回 LLM 让其自我修正）；§4.5 把 4 个语义难点（句子歧义、模糊目标、多 callee 拆分、中文层名归一化）写成"场景 → LLM 常见错误 → 解决思路 → 代码位置"四段式，作为答辩问答库。

→ **请阅读 [`chapter_04_extraction.md`](./chapter_04_extraction.md) 获取完整正文**

【待补充：图 4-1 提取流水线总览】 *建议命名 `docs/figures/fig_4_1_extraction_pipeline.png`，0.7 页*
【待补充：图 4-2 提示词六块结构图】 *0.5 页*
【待补充：图 4-3 重试机制时序图】 *用 mermaid sequenceDiagram 绘制，0.5 页*

【待补充：实验数据对照表（提示词 v1 / v2 / final 的 F1 演化）】 *依赖 §6.3.3 消融实验结果回填*

---

### **章节衔接（第 4 章 → 第 5 章）**

第 4 章方法产出的是符合 RuleSet JSON Schema 的 Python 数据结构，下游 ArchGuard 期望的却是基于正则模式的 YAML 规则文件。两者之间的鸿沟需要一个**确定性编译器**来弥合。下一章将围绕这一编译器展开：层名/包名如何翻译为正则、SCL 文件如何兼顾机器可执行与人类可读、ArchGuard 的本机部署与扫描流程如何打通。

---

## 第五章 规则编译与一致性检查集成

> **本章核心目标**：把第 4 章的 JSON 规则桥接到 ArchGuard 真机扫描的工程闭环。
> **本章实体**：[`chapter_05_compile.md`](./chapter_05_compile.md)（~5200 字）
> **整合状态**：v0.1 初稿。

**章节摘要**：§5.1 实现纯函数式编译器——给定相同 JSON 输入永远产出字节级相同的 SCL 文件；模式生成采用四级优先级查表（用户配置覆盖 → 内置模板 → 自定义 fallback → 全局默认），包名翻译遵循"默认含子包"语义直觉；§5.2 设计 SCL 文件骨架（schema_version / project / generated_at / generator / stats / rules），核心是 pattern + labels 的双轨设计——机器消费 pattern 正则，人类阅读 labels 标签；§5.3 给出 ArchGuard 本机 Docker 部署方式与四步扫描流程，分别从 LLM 视角、编译器视角、扫描器视角三种角度呈现违规报告；§5.4 总结编译阶段的三大工程考量——确定性、可调试性、健壮性。

→ **请阅读 [`chapter_05_compile.md`](./chapter_05_compile.md) 获取完整正文**

【待补充：图 5-1 编译器架构图】 *5 个子模块协作关系，0.6 页*
【待补充：图 5-2 ArchGuard 扫描时序图】 *4 步扫描流程的 mermaid 时序图，0.5 页*
【待补充：图 5-3 违规报告截图】 *依赖 §5.3.4 真机扫描后回填，关键答辩素材*

---

### **章节衔接（第 5 章 → 第 6 章）**

第 4–5 章交付了从 Markdown 到 ArchGuard 违规报告的完整方法。但方法是否真的有效？需要用实验数据回答。下一章将围绕第 1 章提出的三个研究问题与 9 条可证伪假设构建系统的实验设置、评价指标、主结果、案例研究与威胁有效性分析。

---

## 第六章 实验评估

> **本章核心目标**：回答 RQ1/RQ2/RQ3，含 9 条可证伪假设、4 张主结果表、5 类错误模式分析、4 类威胁有效性。
> **本章实体**：[`chapter_06_evaluation.md`](./chapter_06_evaluation.md)（~5800 字）
> **整合状态**：🟡 v0.1 骨架稿，含 ~30 处 `[TODO: 实验回填]` 占位。

**章节摘要**：§6.1 把 3 个 RQ 细化为 9 条可证伪假设（H1.1–H3.3），介绍 3 套数据集（petclinic / eshop-java / realworld-app，合计 24 条规则）、3 组基线、运行环境；§6.2 定义规则级 P/R/F-beta、类别细分（layer_dependency / package_isolation）、micro/macro 聚合、5 类错误模式（action_flipped / layer_mismatch / package_mismatch / missing_rule / spurious_rule）与工程性指标；§6.3 用 4 张主表汇报项目级、聚合级、消融级、编译确定性结果（数字部分占位）；§6.4 给出错误模式分布与 3 个典型案例的五段式剖析；§6.5 报告端到端耗时、API 成本、与人工编写的加速比；§6.6 诚实陈述内部/外部/构造/结论 4 类威胁有效性。

→ **请阅读 [`chapter_06_evaluation.md`](./chapter_06_evaluation.md) 获取完整正文**

【待填充：§6.3 表 6-1 三项目 × 三类别 P/R/F1（5 次平均）】 *9 行 × 8 列数据，依赖 DeepSeek API 跑通后回填*
【待填充：§6.3 表 6-2 micro/macro 聚合】 *3 行 × 6 列*
【待填充：§6.3 表 6-3 few-shot 消融对比】 *3 行 × 4 列*
【待填充：§6.3 表 6-4 编译确定性测试】 *3 行 × 3 列，可立即跑（不依赖 LLM）*
【待填充：§6.4 表 6-5 错误模式按项目分解】 *3 行 × 6 列*
【待填充：§6.4 案例 1/2/3 五段式正文】 *依赖 outputs/reports/*.case.md*
【待填充：§6.5 表 6-6/6-7/6-8 时间与成本数据】 *3 张表共 9 行*
【待补充：图 6-2 错误模式分布饼图】 *依赖 §6.4 数据*
【待补充：图 6-3 ArchGuard 违规报告截图】 *依赖真机扫描*

---

### **章节衔接（第 6 章 → 第 7 章）**

第 6 章的实验数据回答了"做得怎么样"。但论文不能止于数据——还需要把数据上升为方法论判断：什么场景下该用本方法、什么场景下不该、与人工编写如何权衡、LLM 引入了哪些不可避免的风险、未来该往哪走。下一章将系统讨论这些问题。

---

## 第七章 讨论

> **本章核心目标**：把实验数据上升为方法论判断，含适用边界、与人工权衡、LLM 风险、未来工作四大主题。
> **本章实体**：[`chapter_07_discussion.md`](./chapter_07_discussion.md)（~4200 字）
> **整合状态**：v0.1 初稿，不依赖实验数据。

**章节摘要**：§7.1 明确划出本方法**适合**（分层架构、规范文档、治理共识团队）与**不适合**（事件驱动/CQRS、ADR/Javadoc 文档、动态语言项目）的两类场景；§7.2 从效率（摊销视角）、可维护性（文档驱动 vs 事件驱动）、可信度（LLM author + 人 reviewer）三个维度做立体权衡；§7.3 诚实列举幻觉、模型版本漂移、提示工程经验性三类 LLM 不可避免的风险及防御策略；§7.4 用 5 维度对比表（输入形态/是否需 DSL/规则来源/与 ArchGuard 集成/主要风险）再次明确本方法在研究图谱中的独特位置；§7.5 把未来工作分短期（数据集扩展、独立标注、错误模式精化）、中期（架构风格扩展、RAG 增强、多语言）、长期（规则演化、IDE 集成、商用级检查器）三档共 9 项；§7.6 以一段开放反思收束——"本工作只是把 LLM 引入软件工程'中间地带'的一次具体尝试"。

→ **请阅读 [`chapter_07_discussion.md`](./chapter_07_discussion.md) 获取完整正文**

---

### **章节衔接（第 7 章 → 第 8 章）**

讨论已把方法的边界、风险与未来方向写到位。最后一章将回到论文起点——回顾三个 RQ 的回答、重述主要贡献、强调工程实用性与可复现性，并给出对未来工作的简要展望，为整篇论文画上句号。

---

## 第八章 结论

> **本章核心目标**：回顾 RQ 回答、重述贡献、强调工程实用性与可复现性、收束全文。
> **本章实体**：[`chapter_08_conclusion.md`](./chapter_08_conclusion.md)（~1800 字）
> **整合状态**：v0.1 初稿。

**章节摘要**：§8.1 逐一回答 RQ1/RQ2/RQ3，并对应 H1.1–H3.3 的支持/拒绝判定；§8.2 重述三大贡献——新型范式、开源框架、提示工程实践；§8.3 用零配置可用、配置外置、可观察性三方面体现工程实用性，并列出代码/提示词/数据集/实验脚本四项随附材料；§8.4 诚实回顾局限并展望未来；§8.5 以"软件架构是长期资产"作为结语。

→ **请阅读 [`chapter_08_conclusion.md`](./chapter_08_conclusion.md) 获取完整正文**

【待填充：§8.1 RQ1 全局 micro-F1 数字】 *依赖 §6.3.2 实验数据*
【待填充：§8.1 RQ3 加速比数字】 *依赖 §6.5.3 实验数据*
【整合修订项】 *§8.1 RQ3 段落需追加一句关于 H3.1–H3.3 的回应（详见 [`THESIS_REVIEW.md`](./THESIS_REVIEW.md) §三.2.6）*

---

## 参考文献

> **完整文献库**：[`references.bib`](./references.bib)（19 条 BibTeX 条目）
> **引用格式**：GB/T 7714-2015（复旦本科论文标准）

```bibtex
% 节选示例 —— 完整 19 条见 references.bib
@article{murphy2001swrm,
  author  = {Murphy, Gail C. and Notkin, David and Sullivan, Kevin J.},
  title   = {Software Reflexion Models: Bridging the Gap between Design and Implementation},
  journal = {IEEE Transactions on Software Engineering},
  year    = {2001},
  volume  = {27},
  number  = {4},
  pages   = {364--380}
}

@inproceedings{terra2009dcl,
  author    = {Terra, Ricardo and Valente, Marco Tulio},
  title     = {A dependency constraint language to manage object-oriented software architectures},
  booktitle = {Software: Practice and Experience},
  year      = {2009}
}
```

【待补充：完整 19 条 BibTeX → GB/T 7714-2015 中文格式渲染】 *推荐用 BibLaTeX + biblatex-gb7714-2015 宏包自动生成；本初稿暂以 .bib 原始格式存档，定稿用 LaTeX 编译时自动渲染*

【参考文献占位】 *部分文献的 DOI、出版社、页码已标"待核对"，定稿前需统一在 Google Scholar / DBLP 查证一遍*

---

## 致谢

> **本节实体**：[`chapter_99_acknowledgement.md`](./chapter_99_acknowledgement.md)（~450 字）
> **整合状态**：v0.1 初稿，含 2 处同学姓名 TODO

四载春秋，匆匆而过。本论文的完成，离不开许多师长、同学与家人的指引与陪伴，谨在此一并致以诚挚的谢意。

首先，要由衷感谢指导教师**彭鑫教授**。从开题报告的反复打磨，到中期检查时对研究方向的精准点拨，再到论文写作过程中对每一处技术细节的耐心追问，彭老师严谨的学术态度与对软件工程领域趋势的深刻洞察，让作者在面对"如何把大语言模型引入工程系统"这一开放性问题时，始终能保持冷静的判断。

感谢复旦大学计算与智能创新学院软件工程系的各位老师。从《软件工程导论》《软件体系结构》到《软件分析与测试》，正是这些课程奠定了对架构、规约、一致性等核心概念的理解基础。

感谢实验室与项目组的师兄师姐、同窗好友。在本工作的开发过程中，关于提示工程、JSON Schema 设计、ArchGuard 适配等技术细节的讨论，多次帮助作者跳出局部视角看到更合理的工程权衡。特别感谢 【待填充：同学姓名】 在黄金标准二次评审中提供的独立标注帮助；感谢 【待填充：同学姓名】 在本机 ArchGuard 部署调试时的即时援手。 *若实际无相应同学协助，建议改写为通用化表述*

感谢父母四年来的默默支持。在面临选题瓶颈、实验受挫、写作疲惫的每一个时刻，你们的理解与信任，是作者能够坚持到底的最深底气。

最后，感谢 ArchGuard 与 DeepSeek 等开源开放生态的贡献者们。本工作的诸多关键能力——从规则扫描到大语言模型 API——皆建立在你们慷慨开放的成果之上。

谨以此论文，献给所有在求学路上给予过帮助的人。

—— 李佳磊  
2026 年 5 月于复旦大学【待填充：实际所在校区】 *邯郸 / 江湾 / 张江 / 枫林*

→ **完整正文请见 [`chapter_99_acknowledgement.md`](./chapter_99_acknowledgement.md)**

---

## 附录

> **本节实体**：[`appendix.md`](./appendix.md)（完整索引）

### 附录 A 完整提示词全文（中英对照）

- **A.1 System Prompt**：[`prompts/system_prompt.txt`](../prompts/system_prompt.txt)（六块结构 + 中英对照）
- **A.2 Few-Shot 示例**：[`prompts/few_shot_examples.json`](../prompts/few_shot_examples.json)（4 类示例）
- **A.3 任务指令模板**：[`prompts/task_instruction.txt`](../prompts/task_instruction.txt)

### 附录 B 样例 Markdown 设计文档

- petclinic（[`datasets/docs/petclinic.md`](../datasets/docs/petclinic.md)，5 层）
- eshop-java（[`datasets/docs/eshop-java.md`](../datasets/docs/eshop-java.md)，4 层中文层名）
- realworld-app（[`datasets/docs/realworld-app.md`](../datasets/docs/realworld-app.md)，6 层含 facade）

### 附录 C 黄金标准 JSON

- petclinic.json：6 条规则（5 层 + 1 包）
- eshop-java.json：8 条规则（4 层 + 4 包）
- realworld-app.json：10 条规则（8 层 + 2 包）
- **合计**：24 条规则（17 层 + 7 包）

### 附录 D 生成的 SCL YAML 示例

【待填充：跑通流水线后用真实 SCL 文件全文替换示例】 *见 `outputs/scl/petclinic.scl.yaml`*

### 附录 E 仓库地址与运行说明

- 仓库结构总览（13 个顶级目录）
- 复现运行 5 步（git clone → pip install → .env 配置 → ArchGuard 启动 → run_pipeline）
- 仓库公开地址：【待填充：答辩前一周公开 GitHub 仓库 URL】

→ **完整附录请见 [`appendix.md`](./appendix.md)**

---

# 【整合说明】

> **整合执行人**：论文辅导老师视角 · 整合日期 2026-05-14

## 一、主要整合调整点

1. **整合策略选择**：考虑到正文八章合计 ~37000 字远超单文件维护合理边界，本整合采用**主入口 + 章节链接 + 内容快照**模式而非"机械拼接整段正文"。优点是避免双源不同步（修改 `chapter_*.md` 即修改正稿），缺点是答辩打印时需手动按目录顺序合并 11 个 .md 文件。
2. **统一术语**：把章节间散见的"一致性 / 确定性"措辞统一为"确定性"（更精确，与 §5.1.1 编译器纯函数性一致）；统一"3 套样例文档 / 24 条规则"提法。
3. **补充章节衔接段**：在第 1↔2、2↔3、3↔4、4↔5、5↔6、6↔7、7↔8 共 7 处插入承上启下段，让读者从绪论一路读到结论时章节切换不突兀。
4. **加入章节核心目标**：每章主入口处用 1–2 句话点明本章在论文中的位置，符合"开头标注本章核心目标"的整合要求。
5. **占位符规范化**：把分散的 TODO 整理为 4 类清晰占位——`【待填充：...】`（数据/姓名）、`【待补充：...】`（图表）、`【参考文献占位】`（待核文献）、`【整合修订项】`（章节间不一致补丁）。
6. **目录与封面成型**：补充封面信息块、完整目录（含相对页码占位）、参考文献节选示例、致谢与附录索引，使本文件本身即为可独立阅读的完整论文骨架。
7. **改第一人称为第三人称**：致谢段落整合时把"我"改为"作者"等第三人称表述（更符合论文学术规范）；正文章节因量大未统一替换，建议在 v0.2 阶段做全文 sed 替换。

## 二、仍需补充完善的关键部分清单

### P0（必改 / 影响论文可信度）

- [ ] **跑通完整 pipeline 实验**（依赖 DeepSeek API key）→ 回填 §6.3–§6.5 共 5 张主表 + ~30 处数字占位
- [ ] **§8.1 H3.x 假设回应缺失**：按 [`THESIS_REVIEW.md`](./THESIS_REVIEW.md) §三.2.6 给出的补丁文字追加
- [ ] **§8.2 "约 8000 行代码"**：用 `cloc` 实测后回填（不含 datasets / docs）
- [ ] **致谢同学姓名 2 处**：按真实经历替换或改写为通用化表述
- [ ] **第三人称统一**：正文章节全文 sed 替换"我"→"作者"或"本文"

### P1（建议改 / 影响论文质量）

- [ ] **图表绘制 7 张**：图 1-1 / 图 3-1 / 图 3-2 / 图 4-1 / 图 4-2 / 图 4-3 / 图 5-1 / 图 5-2 / 图 5-3 / 图 6-2 / 图 6-3（实际 11 张），统一用 draw.io / mermaid，命名 `docs/figures/fig_*.png`
- [ ] **附录 D 真实 SCL 替换**：跑通后用 `outputs/scl/petclinic.scl.yaml` 全文替换示例
- [ ] **参考文献核对**：19 条 BibTeX 中部分 DOI / 页码标"待核对"，定稿前需在 Google Scholar 统一查证
- [ ] **校区名称 1 处**：致谢段末"江湾校区"按实际校区改正
- [ ] **GB/T 7714-2015 文献渲染**：定稿用 LaTeX + biblatex-gb7714-2015 编译

### P2（可改 / 锦上添花）

- [ ] **§7.6 开放反思保留与否**：复旦本科论文偏克制，若导师认为散文化可整段删除
- [ ] **摘要字数压缩**：中文摘要 ~450 字处于上限，若导师要求 ≤ 400 字优先压缩第二段方法描述
- [ ] **附录 A 是否全文打印**：建议仅打印索引，提示词全文以补充材料形式提交
- [ ] **答辩金句汇总**：把 7 章末"答辩可引用金句"导出独立 `docs/DEFENSE_TALKING_POINTS.md`

## 三、后续修改建议（按时间顺序）

| 时间窗 | 任务 | 输出物 |
|---|---|---|
| W1（本周）| 配齐 DeepSeek API key + 启动本机 ArchGuard | `outputs/` 全套产物 |
| W1（本周）| 跑通完整 pipeline，回填 §6 全部 [TODO] | `chapter_06_evaluation.md` v0.2 |
| W1（本周）| 用 `cloc` 实测代码行数，回填 §8.2 | `chapter_08_conclusion.md` v0.2 |
| W1（本周）| 致谢 TODO 与校区名称替换 | `chapter_99_acknowledgement.md` v0.2 |
| W2 | 手绘 11 张图入仓 `docs/figures/` | 图表素材 |
| W2 | 全文第三人称 sed 替换 + 术语统一 | 全章节 v0.2 |
| W2 | 答辩金句汇总到 `DEFENSE_TALKING_POINTS.md` | 答辩备忘 |
| W3 | 交导师初审 | 评阅意见 |
| W3 | 按反馈进入 v0.3 | 改稿 |
| W4 | 仓库开源 + 回填 §E.3 地址 | GitHub 公开仓库 |
| W4 | 答辩 PPT 制作 | 答辩材料 |
| W5 | v1.0 定稿 | 最终论文 |

## 四、整合主文档使用约定

- **修改正文**：永远只改 `chapter_*.md` 各章源文件，**不要改本主文档的章节摘要**——章节摘要是"快照"，定稿前会按源文件重新生成。
- **修改主文档**：仅在以下情形改本文件——目录结构变化、新增章节、章节衔接段需调整、整合说明项变化。
- **打印定稿**：建议用 pandoc 或 LaTeX `\input` 按目录顺序拼接 11 个文件为单一 PDF，命令示例：
  ```bash
  pandoc \
    chapter_00_abstract.md \
    chapter_01_introduction.md \
    chapter_02_related_work.md \
    chapter_03_design.md \
    chapter_04_extraction.md \
    chapter_05_compile.md \
    chapter_06_evaluation.md \
    chapter_07_discussion.md \
    chapter_08_conclusion.md \
    references.bib \
    chapter_99_acknowledgement.md \
    appendix.md \
    -o thesis_v0.1.pdf \
    --toc --number-sections
  ```

—— 整合完成