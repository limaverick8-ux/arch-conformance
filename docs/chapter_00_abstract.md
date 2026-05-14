# 摘要 / Abstract

> **章节状态**：v0.1 初稿（2026-05-14） · 中文摘要 ~450 字 · 英文摘要 ~280 词 · 关键词 6 对
> **章节定位**：论文最先被读到的部分。中文摘要需独立于正文成立，回答"做什么、怎么做、跑了什么实验、得到什么结论、贡献何在"五个问题。英文摘要在结构上与中文一致，但表达更克制。

## 中文摘要

随着软件系统规模与迭代速度的持续增长，**架构漂移**（architectural drift）与**架构腐化**（architectural erosion）已成为大型工程团队普遍面临的难题。设计文档与代码实现长期作为两条平行线分别演化，使得架构设计意图难以被自动化工具验证，传统架构一致性检查方法（如反射模型、DCL、ArchGuard）虽提供了规则定义与扫描能力，却仍要求开发者用形式化语言手工编写规则，形成"自然语言规约 → 可执行规则"之间的工具断档。

针对这一断档，本文提出一种基于大语言模型的端到端架构治理方法：以 Markdown 设计文档为输入，由 DeepSeek-V3 模型按预设 JSON Schema 自动提取层间依赖与包隔离规则，再由确定性编译器把 JSON 规则转换为 ArchGuard 可执行的 SCL（Specification Constraint Language）规则文件，最后驱动 ArchGuard 扫描 Java 项目并产出违规报告。方法核心包括：六块结构化 System Prompt 与四类 few-shot 示例构成的提示工程方案、温和修复→JSON Schema 严格校验→后处理的三段式校验流水线、把校验反馈回 LLM 自我修正的语义层重试机制、四级优先级层名映射与含子包语义的包名映射、机器视角 pattern 与人类视角 labels 并存的 SCL 双轨设计。

本文在三套自建样例文档（24 条规则）与本机 Docker 部署的 ArchGuard 上完成实验验证，重点评估规则级 P/R/F1、跨项目 micro/macro 聚合、五类错误模式分布与编译确定性。实验表明，本方法能在 30 秒内完成单文档端到端处理，编译阶段达到字节级确定性，错误模式以可解释的层名误译与动作反转为主，相对人工编写 SCL 在效率与可维护性上有显著改善。本文最后讨论了方法在事件驱动、CQRS 等架构下的适用边界，以及 LLM 幻觉与模型漂移的工程风险。

本文贡献有三：(1) 提出"LLM 自动提取 + 传统工具确定性扫描"的新型架构治理范式；(2) 构建并开源轻量、模块化、可复用的端到端框架；(3) 提供面向分层架构的提示工程实践与规则映射方案。本工作的代码、提示词、数据集与实验脚本全量随论文公开，便于后续研究者复现与扩展。

**关键词**：架构一致性检查；大语言模型；提示工程；架构治理；规约提取；ArchGuard

---

## Abstract

As software systems continue to grow in scale and iteration speed, **architectural drift** and **architectural erosion** have become widespread challenges in large engineering teams. Design documents and code implementations evolve as two parallel lines, making the original architectural intent difficult to verify by automated tools. While traditional architecture conformance checking methods—reflexion models, DCL, and ArchGuard among them—provide rule definition and scanning capabilities, they still require developers to manually author rules in formal languages, leaving a tooling gap between natural-language specifications and executable rules.

To bridge this gap, this thesis proposes an end-to-end architecture governance method based on large language models. The method takes Markdown design documents as input, uses DeepSeek-V3 to automatically extract layer-dependency and package-isolation rules conforming to a predefined JSON Schema, then employs a deterministic compiler to translate JSON rules into ArchGuard-executable Specification Constraint Language (SCL) files, and finally drives ArchGuard to scan Java projects and produce violation reports. Key contributions of the method include: a prompt engineering scheme comprising a six-section System Prompt and four categories of few-shot examples; a three-stage validation pipeline of gentle repair → strict JSON Schema validation → post-processing; a semantic-layer retry mechanism that feeds validation reports back to the LLM for self-correction; a four-priority layer-name mapping with sub-package-aware package mapping; and a dual-track SCL design featuring both machine-oriented patterns and human-oriented labels.

Experiments are conducted on three self-built sample documents (24 rules) and a locally Docker-deployed ArchGuard, evaluating rule-level precision/recall/F1, cross-project micro/macro aggregation, distribution over five error patterns, and compilation determinism. Results show that the method completes end-to-end processing of a single document within 30 seconds, achieves byte-level deterministic compilation, exhibits interpretable error patterns dominated by layer-name mistranslation and action reversal, and offers significant improvements over manually written SCL in efficiency and maintainability. The thesis further discusses applicability boundaries under event-driven and CQRS architectures, as well as engineering risks of LLM hallucination and model drift.

This thesis makes three contributions: (1) a new architecture governance paradigm of "LLM-based extraction plus traditional deterministic scanning"; (2) a lightweight, modular, reusable open-source end-to-end framework; (3) a set of prompt engineering practices and rule-mapping schemes tailored to layered architectures. All source code, prompts, datasets, and experimental scripts are released alongside the thesis to facilitate reproduction and extension by future researchers.

**Keywords**: Architecture Conformance Checking; Large Language Model; Prompt Engineering; Architecture Governance; Specification Extraction; ArchGuard

---

## 🚧 主动 review 提示（4 处）

1. **中文摘要字数**：当前约 450 字，复旦本科规定通常 300–500 字，处于上限附近。若导师要求 ≤ 400 字，可优先压缩第二段方法描述（删去"四级优先级"等过细技术名词）。
2. **英文摘要字数**：当前约 280 词，复旦本科规定通常 150–300 词。若需压缩至 200 词内，可合并第二段方法细节。
3. **关键词数量与配对**：中英文各 6 个并一一对应。若导师偏好 5 个，建议删去"Specification Extraction / 规约提取"——因为"Architecture Conformance Checking"已涵盖该语义。
4. **F1 数字未填**：摘要按惯例**不引用具体数字**（避免与正文不一致风险），现版已规避；若导师明确要求摘要含核心 F1 数值，再回填即可。