#!/usr/bin/env python3
"""Persistent state and method registry for evidence-guided analysis loops."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path


SCHEMA_VERSION = 1
RUN_STATUSES = {
    "initialized",
    "running",
    "paused",
    "blocked",
    "deadline_reached",
    "search_saturated",
}
NORMAL_STOP_REASONS = {"deadline_reached", "search_saturated"}
METHOD_STATUSES = {
    "discovered",
    "screened_out",
    "queued",
    "running",
    "feasible",
    "not_feasible",
    "failed",
    "inconclusive",
}
TERMINAL_METHOD_STATUSES = {
    "screened_out",
    "feasible",
    "not_feasible",
    "failed",
    "inconclusive",
}
TRANSITIONS = {
    "discovered": {"queued", "screened_out"},
    "queued": {"running", "screened_out"},
    "running": {"feasible", "not_feasible", "failed", "inconclusive"},
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_duration(value: str) -> int:
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smhd])\s*", value.lower())
    if not match:
        raise argparse.ArgumentTypeError("duration must look like 90m, 10h, or 1d")
    amount = float(match.group(1))
    if amount <= 0:
        raise argparse.ArgumentTypeError("duration must be positive")
    multiplier = {"s": 1, "m": 60, "h": 3600, "d": 86400}[match.group(2)]
    seconds = int(amount * multiplier)
    if seconds < 60:
        raise argparse.ArgumentTypeError("duration must be at least 60 seconds")
    return seconds


def normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).lower().split())


def method_fingerprint(name: str, estimand: str, data_mapping: str) -> str:
    payload = "|".join(normalize(item) for item in (name, estimand, data_mapping))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def project_relative(path: Path, project_root: Path) -> str:
    try:
        return path.resolve().relative_to(project_root.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def resolve_project_path(value: str, project_root: Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (project_root / path).resolve()


def collect_data_manifest(paths: list[Path], project_root: Path) -> tuple[list[dict], str]:
    manifest: list[dict] = []
    for root in paths:
        candidates = [root]
        if root.is_dir():
            candidates = sorted(path for path in root.rglob("*") if path.is_file())
        for path in candidates:
            if not path.is_file():
                continue
            stat = path.stat()
            manifest.append(
                {
                    "path": project_relative(path, project_root),
                    "size": stat.st_size,
                    "mtime_ns": stat.st_mtime_ns,
                }
            )
    payload = json.dumps(manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return manifest, hashlib.sha256(payload.encode("utf-8")).hexdigest()


def atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def load_state(run_dir: Path) -> dict:
    state_path = run_dir / "run_state.json"
    if not state_path.is_file():
        raise FileNotFoundError(f"missing run state: {state_path}")
    state = json.loads(state_path.read_text(encoding="utf-8-sig"))
    if not isinstance(state, dict):
        raise ValueError("run_state.json root must be an object")
    return state


def save_state(run_dir: Path, state: dict) -> None:
    state["updated_at"] = iso_time(utc_now())
    state["revision"] = int(state.get("revision", 0)) + 1
    atomic_write_json(run_dir / "run_state.json", state)
    render_registry(run_dir, state)
    render_contract(run_dir, state)


def formal_project(project_root: Path) -> bool:
    has_rules = (project_root / "CLAUDE.md").is_file() or (project_root / "AGENTS.md").is_file()
    return has_rules and all(
        (project_root / name).exists()
        for name in ("01_data", "02_code", "09_backup")
    )


def default_run_dir(project_root: Path, run_id: str, started: datetime) -> Path:
    if formal_project(project_root):
        stamp = started.astimezone().strftime("%Y-%m-%d_%H%M")
        return project_root / "09_backup" / f"{stamp}_evidence_analysis_{run_id[-8:]}"
    return project_root / ".evidence-analysis-loop" / run_id


def safe_cell(value: object) -> str:
    return str(value or "").replace("|", "/").replace("\r", " ").replace("\n", " ").strip()


def render_contract(run_dir: Path, state: dict) -> None:
    topic = state.get("topic") or "未锁定，先执行数据能力画像与缺口选题"
    data_lines = "\n".join(f"- `{path}`" for path in state["data_paths"])
    text = f"""# 长时分析运行契约

- 运行 ID：`{state['run_id']}`
- 项目模式：`{state['project_mode']}`
- 选题模式：`{state['topic_mode']}`
- 当前选题：{topic}
- 缺口选题权：`{state['gap_selection']}`
- 启动时间（UTC）：`{state['started_at']}`
- 截止时间（UTC）：`{state['deadline_at']}`
- 正常终止：`deadline_reached` 或 `search_saturated`

## 只读数据

{data_lines}

## 研究边界

{state.get('constraints') or '待需求询问后补充。'}

## 下一步

{state.get('next_action') or '完成需求对齐并开始只读数据审查。'}
"""
    (run_dir / "RUN_CONTRACT.md").write_text(text, encoding="utf-8")


def render_registry(run_dir: Path, state: dict) -> None:
    lines = [
        "# 方法清单",
        "",
        "该文件由 `run_state.json` 派生。不要手工修改；失败、排除和阴性结果同样保留。",
        "",
        "| 方法ID | 方法 | 来源 | 估计目标 | 数据映射 | 状态 | 结论或原因 | 实验目录 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for method in state.get("methods", []):
        lines.append(
            "| "
            + " | ".join(
                safe_cell(method.get(key))
                for key in (
                    "method_id",
                    "name",
                    "source_id",
                    "estimand",
                    "data_mapping",
                    "status",
                    "summary",
                    "experiment_dir",
                )
            )
            + " |"
        )
    (run_dir / "METHOD_REGISTRY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_templates(run_dir: Path, saturation_window: int) -> None:
    (run_dir / "attempts").mkdir(parents=True, exist_ok=True)
    (run_dir / "logs").mkdir(parents=True, exist_ok=True)
    (run_dir / "SEARCH_PROTOCOL.md").write_text(
        f"""# 检索协议

## 决策问题

- 构念：
- 研究对象与场景：
- 数据结构：
- 候选方法或研究缺口：
- 决策标准：

## 检索范围与检索式

| 来源 | 检索式 | 过滤器 | 命中数 | 运行时间 |
| --- | --- | --- | --- | --- |

## 纳排条件

### 纳入

- 来源身份可核验；
- 能提取方法、主要结论、假设与限制；
- 与问题、数据结构或候选方法存在可解释映射。

### 排除

- 仅二手转述且主源不可核验；
- 已撤稿或来源身份冲突；
- 数据生成机制不可映射。

## 停止条件

- 候选队列全部终结；
- 连续 {saturation_window} 个检索批次没有新增合格方法；
- 指南或权威定义、奠基方法、近年验证与反例已覆盖或记录为缺口；
- 新检索不再改变候选矩阵的主要判断。
""",
        encoding="utf-8",
    )
    (run_dir / "EVIDENCE_MATRIX.md").write_text(
        "# 证据矩阵\n\n"
        "| evidence_id | 决策问题 | 候选方案 | 证据类型 | 研究对象 | 直接性 | 来源标识 | 核验状态 | 主要结论 | 关键假设 | 限制 | 当前项目映射 | 论断强度 |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |\n",
        encoding="utf-8",
    )
    (run_dir / "CHECKPOINTS.md").write_text(
        "# 检查点\n\n| 时间（UTC） | 阶段 | 摘要 | 下一步 |\n| --- | --- | --- | --- |\n",
        encoding="utf-8",
    )


def update_checkpoint_file(run_dir: Path, checkpoint: dict) -> None:
    path = run_dir / "CHECKPOINTS.md"
    row = "| " + " | ".join(
        safe_cell(checkpoint[key]) for key in ("time", "phase", "summary", "next_action")
    ) + " |\n"
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write(row)


def find_method(state: dict, method_id: str) -> dict:
    for method in state.get("methods", []):
        if method["method_id"] == method_id:
            return method
    raise KeyError(f"unknown method id: {method_id}")


def experiments_index(project_root: Path) -> Path | None:
    path = project_root / "09_backup" / "EXPERIMENTS.md"
    return path if path.is_file() else None


def append_experiment_index(run_dir: Path, state: dict, method: dict) -> None:
    project_root = Path(state["project_root"])
    index = experiments_index(project_root)
    if index is None:
        return
    text = index.read_text(encoding="utf-8-sig")
    if f"| {method['method_id']} |" in text:
        return
    row = "| " + " | ".join(
        safe_cell(value)
        for value in (
            method["method_id"],
            utc_now().date().isoformat(),
            f"{method['name']} / {method['estimand']}",
            method.get("baseline"),
            method.get("unique_change"),
            method.get("split_metric"),
            method.get("advance_criterion"),
            method["status"],
            project_relative(run_dir / method["experiment_dir"], project_root),
        )
    ) + " |\n"
    with index.open("a", encoding="utf-8", newline="") as handle:
        handle.write(row)


def update_experiment_index_status(state: dict, method: dict) -> None:
    index = experiments_index(Path(state["project_root"]))
    if index is None:
        return
    lines = index.read_text(encoding="utf-8-sig").splitlines()
    changed = False
    for position, line in enumerate(lines):
        if f"| {method['method_id']} |" not in line:
            continue
        cells = line.split("|")
        if len(cells) >= 11:
            cells[8] = f" {method['status']} "
            lines[position] = "|".join(cells)
            changed = True
    if changed:
        index.write_text("\n".join(lines) + "\n", encoding="utf-8")


def deadline_reached(state: dict, now: datetime | None = None) -> bool:
    current = now or utc_now()
    return current >= datetime.fromisoformat(state["deadline_at"])


def apply_deadline(run_dir: Path, state: dict) -> bool:
    if state["status"] in NORMAL_STOP_REASONS:
        return True
    if not deadline_reached(state):
        return False
    state["status"] = "deadline_reached"
    state["normal_stop_reason"] = "deadline_reached"
    state["next_action"] = "生成最终总结，不再启动新检索或实验。"
    save_state(run_dir, state)
    return True


def init_command(args: argparse.Namespace) -> None:
    project_root = Path(args.project).expanduser().resolve()
    if not project_root.is_dir():
        raise FileNotFoundError(f"project directory not found: {project_root}")
    data_paths = [Path(value).expanduser().resolve() for value in args.data]
    missing = [str(path) for path in data_paths if not path.exists()]
    if missing:
        raise FileNotFoundError("data path not found: " + ", ".join(missing))
    started = utc_now()
    data_manifest, data_fingerprint = collect_data_manifest(data_paths, project_root)
    run_id = "run-" + started.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    run_dir = (
        Path(args.output_root).expanduser().resolve() / run_id
        if args.output_root
        else default_run_dir(project_root, run_id, started)
    )
    if run_dir.exists():
        raise FileExistsError(f"run directory already exists: {run_dir}")
    topic_mode = "topic_bound" if args.topic else "gap_discovery"
    state = {
        "schema": SCHEMA_VERSION,
        "run_id": run_id,
        "project_root": str(project_root),
        "project_mode": "formal" if formal_project(project_root) else "lightweight",
        "data_paths": [project_relative(path, project_root) for path in data_paths],
        "data_manifest": data_manifest,
        "data_fingerprint": data_fingerprint,
        "topic_mode": topic_mode,
        "topic": args.topic or None,
        "gap_selection": args.gap_selection,
        "constraints": args.constraints or "",
        "duration_seconds": args.duration,
        "started_at": iso_time(started),
        "deadline_at": iso_time(started + timedelta(seconds=args.duration)),
        "status": "initialized",
        "phase": "requirements" if topic_mode == "gap_discovery" else "topic_lock",
        "normal_stop_reason": None,
        "saturation_window": args.saturation_window,
        "methods": [],
        "search_batches": [],
        "checkpoints": [],
        "next_action": (
            "完成需求询问和只读数据能力画像，再检索研究缺口。"
            if topic_mode == "gap_discovery"
            else "把大致选题转为锁定问题卡并确认剩余口径。"
        ),
        "revision": 0,
        "created_at": iso_time(started),
        "updated_at": iso_time(started),
    }
    run_dir.mkdir(parents=True)
    write_templates(run_dir, args.saturation_window)
    save_state(run_dir, state)
    print(json.dumps({"run_dir": str(run_dir), "run_id": run_id}, ensure_ascii=False))


def status_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    apply_deadline(run_dir, state)
    state = load_state(run_dir)
    summary = {
        "run_id": state["run_id"],
        "status": state["status"],
        "phase": state["phase"],
        "topic_mode": state["topic_mode"],
        "topic": state.get("topic"),
        "deadline_at": state["deadline_at"],
        "methods": len(state.get("methods", [])),
        "next_action": state.get("next_action"),
        "revision": state.get("revision", 0),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def register_method_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if apply_deadline(run_dir, state):
        raise RuntimeError("deadline reached; do not register a new method")
    fingerprint = method_fingerprint(args.name, args.estimand, args.data_mapping)
    for existing in state["methods"]:
        if existing["fingerprint"] == fingerprint:
            print(json.dumps({"duplicate": True, "method_id": existing["method_id"]}))
            return
    now = iso_time(utc_now())
    method = {
        "method_id": "M-" + fingerprint[:12],
        "fingerprint": fingerprint,
        "name": args.name,
        "method_family": args.method_family or "",
        "source_id": args.source_id,
        "estimand": args.estimand,
        "data_mapping": args.data_mapping,
        "required_variables": args.required_variable or [],
        "evidence_status": args.evidence_status,
        "status": "discovered",
        "summary": args.notes or "",
        "experiment_dir": "",
        "created_at": now,
        "updated_at": now,
    }
    state["methods"].append(method)
    state["status"] = "running"
    state["phase"] = "method_screening"
    state["next_action"] = f"筛选方法 {method['method_id']} 的本地适用性；可行时先登记实验计划。"
    save_state(run_dir, state)
    print(json.dumps({"duplicate": False, "method_id": method["method_id"]}))


def queue_method_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    method = find_method(state, args.method_id)
    if method["status"] != "discovered":
        raise ValueError(f"method must be discovered before queueing: {method['status']}")
    method["status"] = "queued"
    method["updated_at"] = iso_time(utc_now())
    method["summary"] = args.reason or method["summary"]
    state["next_action"] = f"启动已排队方法 {method['method_id']} 的预登记实验。"
    save_state(run_dir, state)


def start_method_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if apply_deadline(run_dir, state):
        raise RuntimeError("deadline reached; do not start a new method")
    method = find_method(state, args.method_id)
    if method["status"] == "discovered":
        method["status"] = "queued"
    if method["status"] != "queued":
        raise ValueError(f"method is not queueable: {method['status']}")
    experiment_dir = Path("attempts") / method["method_id"]
    absolute = run_dir / experiment_dir
    absolute.mkdir(parents=True, exist_ok=False)
    method.update(
        {
            "status": "running",
            "baseline": args.baseline,
            "unique_change": args.unique_change,
            "split_metric": args.split_metric,
            "advance_criterion": args.advance_criterion,
            "experiment_dir": experiment_dir.as_posix(),
            "updated_at": iso_time(utc_now()),
        }
    )
    plan = f"""# 方法实验计划

- 方法 ID：`{method['method_id']}`
- 方法：{method['name']}
- 来源：{method['source_id']}
- 估计目标：{method['estimand']}
- 本地数据映射：{method['data_mapping']}
- 证据核验状态：{method['evidence_status']}
- 主线或锁定基线：{args.baseline}
- 唯一改动：{args.unique_change}
- 数据切分与主指标：{args.split_metric}
- 预设晋级标准：{args.advance_criterion}

## 运行前核对

- [ ] 原始数据只读；
- [ ] 分析人群、预处理、随机种子和评价口径与基线一致；
- [ ] 最终测试集未因本次方法选择而提前查看；
- [ ] 代码和日志输出均限定在本实验目录或项目许可的派生目录。
"""
    (absolute / "PLAN.md").write_text(plan, encoding="utf-8")
    state["status"] = "running"
    state["phase"] = "experiment"
    state["next_action"] = f"实跑并验证 {method['method_id']}，完成后写 FINDINGS.md 并更新状态。"
    append_experiment_index(run_dir, state, method)
    save_state(run_dir, state)
    print(str(absolute))


def update_method_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    method = find_method(state, args.method_id)
    current = method["status"]
    allowed = TRANSITIONS.get(current, set())
    if args.status not in allowed:
        raise ValueError(f"invalid method transition: {current} -> {args.status}")
    if args.status in TERMINAL_METHOD_STATUSES and not args.summary:
        raise ValueError("terminal method status requires --summary")
    if method.get("experiment_dir") and args.status in TERMINAL_METHOD_STATUSES:
        findings = run_dir / method["experiment_dir"] / "FINDINGS.md"
        if not findings.is_file():
            raise FileNotFoundError(f"write FINDINGS.md before closing the method: {findings}")
    method["status"] = args.status
    method["summary"] = args.summary or method["summary"]
    method["updated_at"] = iso_time(utc_now())
    update_experiment_index_status(state, method)
    state["phase"] = "literature_search"
    state["next_action"] = "检查期限；未到期时记录本轮检索并继续寻找新的非重复方法。"
    save_state(run_dir, state)


def search_batch_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if apply_deadline(run_dir, state):
        raise RuntimeError("deadline reached; do not start another search batch")
    if args.new_sources < 0 or args.new_methods < 0:
        raise ValueError("search batch counts must be non-negative")
    batch = {
        "batch_id": len(state["search_batches"]) + 1,
        "time": iso_time(utc_now()),
        "query_summary": args.query_summary,
        "new_sources": args.new_sources,
        "new_methods": args.new_methods,
        "decision_changed": args.decision_changed,
        "notes": args.notes or "",
    }
    state["search_batches"].append(batch)
    state["status"] = "running"
    state["phase"] = "literature_search"
    state["next_action"] = (
        "筛选并登记本批新增方法。"
        if args.new_methods > 0
        else "检查是否达到检索饱和；未饱和时改变检索角度继续。"
    )
    save_state(run_dir, state)


def checkpoint_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    checkpoint = {
        "time": iso_time(utc_now()),
        "phase": args.phase or state["phase"],
        "summary": args.summary,
        "next_action": args.next_action,
    }
    state["checkpoints"].append(checkpoint)
    state["next_action"] = args.next_action
    update_checkpoint_file(run_dir, checkpoint)
    save_state(run_dir, state)


def check_stop_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    stopped = apply_deadline(run_dir, state)
    state = load_state(run_dir)
    print(json.dumps({"stop": stopped or state["status"] in NORMAL_STOP_REASONS, "status": state["status"]}))


def close_saturated_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if apply_deadline(run_dir, state):
        raise RuntimeError("deadline already reached; preserve deadline_reached as the stop reason")
    active = [method["method_id"] for method in state["methods"] if method["status"] not in TERMINAL_METHOD_STATUSES]
    if active:
        raise RuntimeError("methods are not terminal: " + ", ".join(active))
    window = int(state["saturation_window"])
    batches = state["search_batches"][-window:]
    if len(batches) < window or any(batch["new_methods"] > 0 for batch in batches):
        raise RuntimeError(f"need {window} consecutive search batches with zero new methods")
    if not args.rationale.strip():
        raise ValueError("--rationale is required")
    state["status"] = "search_saturated"
    state["normal_stop_reason"] = "search_saturated"
    state["phase"] = "synthesis"
    state["next_action"] = "生成最终总结并明确证据层缺口。"
    state["saturation_rationale"] = args.rationale
    save_state(run_dir, state)


def pause_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if state["status"] in NORMAL_STOP_REASONS:
        raise ValueError(f"terminal run cannot be paused: {state['status']}")
    state["status"] = "blocked" if args.blocked else "paused"
    state["pause_reason"] = args.reason
    state["next_action"] = args.next_action or "解除阻塞后验证状态并恢复。"
    save_state(run_dir, state)


def resume_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    if state["status"] not in {"paused", "blocked", "initialized"}:
        raise ValueError(f"run cannot be resumed from {state['status']}")
    if apply_deadline(run_dir, state):
        return
    state["status"] = "running"
    state.pop("pause_reason", None)
    save_state(run_dir, state)


def validate_state(run_dir: Path, state: dict) -> list[str]:
    problems: list[str] = []
    required = {
        "schema",
        "run_id",
        "project_root",
        "data_paths",
        "data_manifest",
        "data_fingerprint",
        "topic_mode",
        "duration_seconds",
        "started_at",
        "deadline_at",
        "status",
        "phase",
        "methods",
        "search_batches",
        "revision",
    }
    missing = sorted(required - state.keys())
    if missing:
        problems.append("missing state keys: " + ", ".join(missing))
    if state.get("schema") != SCHEMA_VERSION:
        problems.append(f"unsupported schema: {state.get('schema')}")
    if state.get("status") not in RUN_STATUSES:
        problems.append(f"invalid run status: {state.get('status')}")
    try:
        if datetime.fromisoformat(state["deadline_at"]) <= datetime.fromisoformat(state["started_at"]):
            problems.append("deadline must be later than start time")
    except (KeyError, TypeError, ValueError):
        problems.append("invalid start or deadline timestamp")
    project_root = Path(state.get("project_root", "."))
    try:
        current_paths = [resolve_project_path(value, project_root) for value in state.get("data_paths", [])]
        missing_data = [str(path) for path in current_paths if not path.exists()]
        if missing_data:
            problems.append("data path missing: " + ", ".join(missing_data))
        else:
            _manifest, current_fingerprint = collect_data_manifest(current_paths, project_root)
            if current_fingerprint != state.get("data_fingerprint"):
                problems.append("data fingerprint changed; pause and reconfirm the run contract")
    except OSError as error:
        problems.append(f"data fingerprint check failed: {error}")
    ids: set[str] = set()
    fingerprints: set[str] = set()
    for method in state.get("methods", []):
        method_id = method.get("method_id")
        fingerprint = method.get("fingerprint")
        if method_id in ids:
            problems.append(f"duplicate method id: {method_id}")
        if fingerprint in fingerprints:
            problems.append(f"duplicate method fingerprint: {method_id}")
        ids.add(method_id)
        fingerprints.add(fingerprint)
        if method.get("status") not in METHOD_STATUSES:
            problems.append(f"invalid method status: {method_id}")
        experiment_dir = method.get("experiment_dir")
        if method.get("status") == "running" and not experiment_dir:
            problems.append(f"running method has no experiment directory: {method_id}")
        if experiment_dir and not (run_dir / experiment_dir / "PLAN.md").is_file():
            problems.append(f"experiment plan missing: {method_id}")
    if state.get("status") in NORMAL_STOP_REASONS and state.get("normal_stop_reason") != state.get("status"):
        problems.append("normal stop reason does not match terminal status")
    if state.get("project_mode") == "formal":
        index = experiments_index(Path(state["project_root"]))
        if index is None:
            problems.append("formal project is missing 09_backup/EXPERIMENTS.md")
        else:
            index_text = index.read_text(encoding="utf-8-sig")
            for method in state.get("methods", []):
                if method.get("experiment_dir") and f"| {method['method_id']} |" not in index_text:
                    problems.append(f"method missing from EXPERIMENTS.md: {method['method_id']}")
    for filename in (
        "RUN_CONTRACT.md",
        "SEARCH_PROTOCOL.md",
        "EVIDENCE_MATRIX.md",
        "METHOD_REGISTRY.md",
        "CHECKPOINTS.md",
    ):
        if not (run_dir / filename).is_file():
            problems.append(f"missing runtime file: {filename}")
    return problems


def validate_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    problems = validate_state(run_dir, state)
    if problems:
        for problem in problems:
            print(f"ERROR: {problem}")
        raise SystemExit(1)
    print("VALID")


def summarize_command(args: argparse.Namespace) -> None:
    run_dir = Path(args.run_dir).expanduser().resolve()
    state = load_state(run_dir)
    counts = {status: 0 for status in METHOD_STATUSES}
    for method in state["methods"]:
        counts[method["status"]] += 1
    lines = [
        "# 长时分析总结",
        "",
        f"- 运行 ID：`{state['run_id']}`",
        f"- 状态：`{state['status']}`",
        f"- 正常终止原因：`{state.get('normal_stop_reason') or '无，当前可能为暂停或阻塞'}`",
        f"- 选题模式：`{state['topic_mode']}`",
        f"- 当前选题：{state.get('topic') or '未锁定'}",
        f"- 方法总数：{len(state['methods'])}",
        "",
        "## 方法状态计数",
        "",
    ]
    lines.extend(f"- `{status}`：{counts[status]}" for status in sorted(counts) if counts[status])
    lines.extend(
        [
            "",
            "## 方法结论",
            "",
            "| 方法ID | 方法 | 状态 | 证据边界或失败原因 |",
            "| --- | --- | --- | --- |",
        ]
    )
    for method in state["methods"]:
        lines.append(
            "| "
            + " | ".join(
                safe_cell(value)
                for value in (
                    method["method_id"],
                    method["name"],
                    method["status"],
                    method.get("summary"),
                )
            )
            + " |"
        )
    lines.extend(
        [
            "",
            "## 解释边界",
            "",
            "- `feasible` 只表示在预设验证下可行，不等于已经成为主分析。",
            "- 未核验全文、间接迁移、数据缺失和无法检查的假设必须在正式结论中保留。",
            "- 主方法合并仍需用户确认并按项目规则同步方法决策与结果单源。",
        ]
    )
    (run_dir / "FINAL_SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(str(run_dir / "FINAL_SUMMARY.md"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init")
    init_parser.add_argument("--project", required=True)
    init_parser.add_argument("--data", action="append", required=True)
    init_parser.add_argument("--duration", type=parse_duration, required=True)
    init_parser.add_argument("--topic")
    init_parser.add_argument(
        "--gap-selection",
        choices=("confirm_candidates", "auto_top_one"),
        default="confirm_candidates",
    )
    init_parser.add_argument("--constraints")
    init_parser.add_argument("--output-root")
    init_parser.add_argument("--saturation-window", type=int, default=3)
    init_parser.set_defaults(func=init_command)

    for name, function in (
        ("status", status_command),
        ("check-stop", check_stop_command),
        ("validate", validate_command),
        ("summarize", summarize_command),
        ("resume", resume_command),
    ):
        command = subparsers.add_parser(name)
        command.add_argument("--run-dir", required=True)
        command.set_defaults(func=function)

    register = subparsers.add_parser("register-method")
    register.add_argument("--run-dir", required=True)
    register.add_argument("--name", required=True)
    register.add_argument("--method-family")
    register.add_argument("--source-id", required=True)
    register.add_argument("--estimand", required=True)
    register.add_argument("--data-mapping", required=True)
    register.add_argument("--required-variable", action="append")
    register.add_argument(
        "--evidence-status",
        choices=("full_text_verified", "abstract_verified", "unverified"),
        default="unverified",
    )
    register.add_argument("--notes")
    register.set_defaults(func=register_method_command)

    queue = subparsers.add_parser("queue-method")
    queue.add_argument("--run-dir", required=True)
    queue.add_argument("--method-id", required=True)
    queue.add_argument("--reason")
    queue.set_defaults(func=queue_method_command)

    start = subparsers.add_parser("start-method")
    start.add_argument("--run-dir", required=True)
    start.add_argument("--method-id", required=True)
    start.add_argument("--baseline", required=True)
    start.add_argument("--unique-change", required=True)
    start.add_argument("--split-metric", required=True)
    start.add_argument("--advance-criterion", required=True)
    start.set_defaults(func=start_method_command)

    update = subparsers.add_parser("update-method")
    update.add_argument("--run-dir", required=True)
    update.add_argument("--method-id", required=True)
    update.add_argument("--status", choices=sorted(METHOD_STATUSES - {"discovered", "running"}), required=True)
    update.add_argument("--summary")
    update.set_defaults(func=update_method_command)

    batch = subparsers.add_parser("search-batch")
    batch.add_argument("--run-dir", required=True)
    batch.add_argument("--query-summary", required=True)
    batch.add_argument("--new-sources", type=int, required=True)
    batch.add_argument("--new-methods", type=int, required=True)
    batch.add_argument("--decision-changed", choices=("yes", "no"), required=True)
    batch.add_argument("--notes")
    batch.set_defaults(func=search_batch_command)

    checkpoint = subparsers.add_parser("checkpoint")
    checkpoint.add_argument("--run-dir", required=True)
    checkpoint.add_argument("--phase")
    checkpoint.add_argument("--summary", required=True)
    checkpoint.add_argument("--next-action", required=True)
    checkpoint.set_defaults(func=checkpoint_command)

    saturated = subparsers.add_parser("close-saturated")
    saturated.add_argument("--run-dir", required=True)
    saturated.add_argument("--rationale", required=True)
    saturated.set_defaults(func=close_saturated_command)

    pause = subparsers.add_parser("pause")
    pause.add_argument("--run-dir", required=True)
    pause.add_argument("--reason", required=True)
    pause.add_argument("--next-action")
    pause.add_argument("--blocked", action="store_true")
    pause.set_defaults(func=pause_command)
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    if getattr(args, "saturation_window", 1) < 1:
        parser.error("--saturation-window must be at least 1")
    args.func(args)


if __name__ == "__main__":
    main()
