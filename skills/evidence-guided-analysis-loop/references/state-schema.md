# 运行状态与文件职责

## 目录

1. 运行目录
2. `run_state.json`
3. 方法状态
4. 文件单源
5. 恢复规则

## 1. 运行目录

正式项目默认：

```text
09_backup/YYYY-MM-DD_HHMM_evidence_analysis_<run-id>/
```

其他项目默认：

```text
.evidence-analysis-loop/<run-id>/
```

目录包含：

```text
run_state.json
RUN_CONTRACT.md
SEARCH_PROTOCOL.md
EVIDENCE_MATRIX.md
METHOD_REGISTRY.md
CHECKPOINTS.md
attempts/<method-id>/
logs/
FINAL_SUMMARY.md
```

## 2. `run_state.json`

机器状态至少包括：

- `run_id`、`project_root`、`data_paths`；
- `data_manifest` 与 `data_fingerprint`：基于文件相对路径、大小和修改时间的轻量变更指纹，不读取或回显数据内容；
- `topic_mode`、`topic`、`gap_selection`；
- `started_at`、`deadline_at`、`duration_seconds`；
- `status`、`phase`、`normal_stop_reason`；
- `methods`、`search_batches`、`checkpoints`；
- `revision`，用于 supervisor 检测无进展轮次。

使用原子替换写入 JSON。不得手工编辑后跳过 `validate`。

## 3. 方法状态

允许状态：

```text
discovered -> queued -> running -> feasible
                               -> not_feasible
                               -> failed
                               -> inconclusive
discovered -> screened_out
```

`feasible` 只表示在预设验证下可行，不等于自动成为主分析。

## 4. 文件单源

| 内容 | 单源 |
| --- | --- |
| 期限、当前阶段、方法机器状态 | `run_state.json` |
| 方法人读清单 | 由状态派生的 `METHOD_REGISTRY.md` |
| 文献证据 | `EVIDENCE_MATRIX.md` |
| 单次实验预设 | `attempts/<method-id>/PLAN.md` |
| 单次实验结果 | `attempts/<method-id>/FINDINGS.md` |
| 正式项目全部实际尝试索引 | `09_backup/EXPERIMENTS.md` |
| 主分析结果 | 仍为 `07_paper/results.yaml`，探索不得写入 |

## 5. 恢复规则

恢复时依次：

1. 读取项目规则和 Git 状态；
2. 运行 `status` 和 `validate`；
3. 读取 `RUN_CONTRACT.md`、`METHOD_REGISTRY.md` 和最后检查点；
4. 若有 `running` 方法，先核对实验目录和日志，不另起重复尝试；
5. 检查期限；
6. 从状态中的 `next_action` 继续。

如果数据指纹或项目锁定口径发生变化，暂停运行并重新确认，不沿用旧比较结果。
