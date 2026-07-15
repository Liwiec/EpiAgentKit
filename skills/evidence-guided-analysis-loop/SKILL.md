---
name: evidence-guided-analysis-loop
description: 仅当用户明确要求启动 evidence-guided-analysis-loop、证据引导的长时分析、基于本地数据持续检索并验证分析方法，或要求在限定时长内循环尝试文献方法时使用。先询问数据、选题状态、运行时长与自主选择边界；有数据无选题时先做数据能力画像与研究缺口检索，再锁定候选问题；已有大致选题时在该数据和选题框架内循环。文献检索与来源核验委派给 evidence-research，统计原则与隔离试验受 biostat-principles 约束，实际 R 分析委派给 r-biostats。维护持久方法清单、证据链、期限和恢复状态，防止重复尝试；不用于单次分析、无本地数据的纯综述、自动修改主分析或绕过审批与平台限制。
---

# 证据引导的长时分析循环

把本地数据审查、研究缺口发现、文献方法提取、隔离复现、可靠性验证和方法汇总组织成可恢复的长任务。只把“达到期限”和“检索饱和”作为正常终止；权限、口径、网络或环境问题进入暂停或阻塞，不伪装为完成。

## 1. 先询问需求

在读取数据或启动 supervisor 前完成两轮对齐。支持结构化选择时优先使用选择控件，否则用简短文本询问。

第一轮确认：

1. 数据路径、数据来源、原始数据根和允许写入的输出位置；
2. 选题状态：`无选题`、`有大致方向`、`已有锁定研究问题`；
3. 运行时长：`1h`、`4h`、`10h`、`24h` 或自定义；
4. 无选题时的选择权：`候选后确认` 或 `按预设规则自动选择唯一首选项`。

第二轮确认会影响正确性的边界：目标人群、明确禁止的结局或暴露、时间范围、可用算力、允许安装的软件，以及是否允许启动外部 `codex exec` supervisor。读取 [requirements-and-topic-routing.md](references/requirements-and-topic-routing.md) 执行分流。

开工前明确：

```text
【口径】当前为选题发现或既定选题模式；已锁定和未锁定的 PECO/PICOS 项目是……
【输入】只读数据路径是……；依赖的项目规则、方案和现有代码是……
【输出】运行目录和方法清单是……
【验证】期限、检索饱和、方法晋级和恢复标准是……
```

无法填写的统计口径保持“未锁定”，不得静默假设。用户若授权自动选择，只能按已展示并获准的候选评价规则选择；多个候选仍无法区分时暂停并询问。

## 2. 判定项目模式

- 正式 EpiAgentKit 项目：检测项目级规则和标准骨架，使用 `09_backup/` 隔离探索；全部实际尝试同步 `09_backup/EXPERIMENTS.md`。探索结果不得进入主 `results.yaml`。
- 轻量或其他项目：不初始化七层目录，把全部状态集中到项目下 `.evidence-analysis-loop/<run_id>/`，保持输入只读。

原始数据不得修改、覆盖、移动或补值。先检查当前规则与 Git 状态；正式项目再读取 `BACKLOG.md`、`PROTOCOL.md`、`SAP.md` 和既有 `09_backup/EXPERIMENTS.md`。

## 3. 初始化持久运行状态

使用脚本初始化，`--topic` 为空时自动进入缺口选题模式：

```powershell
python <skill-dir>\scripts\run_state.py init --project <项目根> --data <只读数据路径> --duration 10h --gap-selection confirm_candidates
python <skill-dir>\scripts\run_state.py init --project <项目根> --data <只读数据路径> --duration 10h --topic "大致选题"
```

保存脚本输出的运行目录。恢复时先运行：

```powershell
python <skill-dir>\scripts\run_state.py status --run-dir <运行目录>
python <skill-dir>\scripts\run_state.py validate --run-dir <运行目录>
```

运行状态、方法登记和文件职责见 [state-schema.md](references/state-schema.md)。不要另建 `task_plan.md`、`findings.md` 或 `progress.md`。

## 4. 执行双入口工作流

### 4.1 有数据但无选题

1. 只读检查数据包含什么、数据结构、时间结构、关联键、缺失、事件数量和可支持的研究设计；不在此阶段建模。
2. 根据可测量构念、时间顺序和数据质量形成数据能力画像。
3. 调用 `evidence-research` 进行正式检索，重点寻找未充分验证、结果不一致、缺少外部验证或特定人群证据不足的问题。
4. 建立候选选题矩阵，比较证据缺口、数据匹配、可识别性、临床或公共卫生意义、偏倚风险和验证可行性。
5. `confirm_candidates` 模式把候选和取舍交给用户；`auto_top_one` 仅在存在唯一首选且未触及用户保留决策时自动锁定。
6. 锁定研究问题、终点、纳排、时间窗和基础评价设计后，才能进入方法循环。

### 4.2 有数据且已有大致选题

1. 把方向转成可核验的 PECO/PICOS 或预测目标；列出仍未锁定的终点、分组、纳排和时间窗。
2. 多个合理口径并存时先询问，不用文献替用户决定。
3. 将已确认的选题边界写入运行契约，后续检索和方法尝试不得静默扩题。
4. 进入方法循环。

详细门禁见 [analysis-loop-protocol.md](references/analysis-loop-protocol.md)。

## 5. 循环检索和验证方法

每轮只推进一个可审计闭环：

1. 检索一批来源并记录实际检索式；
2. 核验 DOI/PMID、主源、全文或摘要层级、更正和撤稿关系；
3. 提取方法、估计目标、变量要求、假设、数据切分和评价指标；
4. 判断本地数据映射和可迁移性；
5. 在看本地结果前登记方法；
6. 在独立实验目录写 `PLAN.md`，明确基线、唯一改动和晋级标准；
7. 先复现锁定基线，再在相同切分和指标下运行候选方法；
8. 实跑代码并全量扫描 `error|warning|traceback|failed|nan`；
9. 写 `FINDINGS.md`，保留失败、持平、阴性和不确定结果；
10. 更新方法状态、检索批次和下一步，再检查期限。

登记和启动方法：

```powershell
python <skill-dir>\scripts\run_state.py register-method --run-dir <运行目录> --name <方法名> --source-id <DOI或PMID> --estimand <估计目标> --data-mapping <本地映射>
python <skill-dir>\scripts\run_state.py start-method --run-dir <运行目录> --method-id <方法ID> --baseline <基线> --unique-change <唯一改动> --split-metric <切分与主指标> --advance-criterion <晋级标准>
python <skill-dir>\scripts\run_state.py update-method --run-dir <运行目录> --method-id <方法ID> --status feasible --summary <验证结论>
```

方法指纹由“方法名、估计目标和数据映射”生成。重复登记返回已有方法，不重跑。

## 6. 防止方法择优和数据泄漏

- 不按最高指标挑方法；先写晋级标准，再看结果。
- 全部方法复用相同分析人群、特征构造、分组交叉验证、bootstrap 和主指标。
- 最终测试集在方法选择冻结前不得反复查看；必要时使用嵌套交叉验证。
- 文献只能提供合理候选和假设，不能证明本地数据应得到相同结果。
- 使用本地数据验证论文方法时写“方法复现”或“迁移验证”，不得声称复现原研究发现。
- 未经用户确认，不修改主分析的终点、分组、纳排、模型、交叉验证或特征选择口径。

## 7. 时间和停止状态

每个原子步骤前运行 `check-stop`。到达期限后不启动新检索或实验，只保存当前状态并生成总结：

```powershell
python <skill-dir>\scripts\run_state.py check-stop --run-dir <运行目录>
python <skill-dir>\scripts\run_state.py summarize --run-dir <运行目录>
```

正常终止仅有：

- `deadline_reached`：达到用户设定期限；
- `search_saturated`：候选队列全部终结，且连续预设批次未发现新增合格方法。

权限、凭证、磁盘、网络、数据损坏、口径冲突或连续无进展使用 `paused` 或 `blocked`。这些不是完成。平台用量或速率限制不能被 skill 绕过。

## 8. 启动外部 supervisor

只有用户明确允许持续调用 Codex 时才启动。工作进程设置 `EVIDENCE_LOOP_WORKER=1`；检测到该变量时不得递归启动 supervisor，只完成一个检索或实验闭环并更新状态。

```powershell
python <skill-dir>\scripts\supervisor.py --run-dir <运行目录> --max-turn-seconds 1800
```

长时间后台运行时使用当前平台支持的隐藏后台进程，并向用户报告 PID、运行目录和日志目录。supervisor 使用 `codex exec --sandbox workspace-write`，不使用 `danger-full-access` 或已弃用的 `--full-auto`。非 Git 项目必须由用户明确允许 `--allow-non-git`。

## 9. 完成输出

最终总结至少区分：

- 已验证可行的方法及证据边界；
- 不可行、失败、持平和证据不足的方法；
- 未能完整复现的环节；
- 数据限制、偏倚与泛化限制；
- 建议进入人工确认或主流程门禁的方法；
- 正常终止原因或尚未解除的阻塞。

只有用户确认采用某个方法后，才按项目规则同步 `DECISIONS.md`、主流程代码、`results.yaml` 和 `SESSION_LOG.md`。
