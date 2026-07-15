#!/usr/bin/env python3
"""Offline tests for the evidence-guided analysis loop state machine."""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import sys


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import run_state  # noqa: E402


class RunStateTests(unittest.TestCase):
    def init_run(self, root: Path, *, topic: str | None = None) -> Path:
        data = root / "data.csv"
        data.write_text("id,y\n1,0\n", encoding="utf-8")
        args = argparse.Namespace(
            project=str(root),
            data=[str(data)],
            duration=3600,
            topic=topic,
            gap_selection="confirm_candidates",
            constraints="只读测试数据",
            output_root=str(root / "runs"),
            saturation_window=2,
        )
        with patch("builtins.print") as output:
            run_state.init_command(args)
        payload = json.loads(output.call_args.args[0])
        return Path(payload["run_dir"])

    def test_init_routes_topic_modes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            gap_run = self.init_run(root)
            topic_run = self.init_run(root, topic="队列结局预测")
            self.assertEqual(run_state.load_state(gap_run)["topic_mode"], "gap_discovery")
            self.assertEqual(run_state.load_state(topic_run)["topic_mode"], "topic_bound")

    def test_method_deduplication_and_experiment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run_dir = self.init_run(root, topic="队列结局预测")
            register = argparse.Namespace(
                run_dir=str(run_dir),
                name="Cox regression",
                method_family="survival",
                source_id="10.1000/example",
                estimand="hazard ratio",
                data_mapping="time + event + exposure",
                required_variable=["time", "event"],
                evidence_status="full_text_verified",
                notes="",
            )
            with patch("builtins.print") as first:
                run_state.register_method_command(register)
            method_id = json.loads(first.call_args.args[0])["method_id"]
            with patch("builtins.print") as second:
                run_state.register_method_command(register)
            self.assertTrue(json.loads(second.call_args.args[0])["duplicate"])
            state = run_state.load_state(run_dir)
            self.assertEqual(len(state["methods"]), 1)

            start = argparse.Namespace(
                run_dir=str(run_dir),
                method_id=method_id,
                baseline="锁定基线",
                unique_change="候选模型",
                split_metric="grouped CV + calibration",
                advance_criterion="校准不恶化且区分度稳定",
            )
            run_state.start_method_command(start)
            self.assertTrue((run_dir / "attempts" / method_id / "PLAN.md").is_file())

            update = argparse.Namespace(
                run_dir=str(run_dir),
                method_id=method_id,
                status="feasible",
                summary="在预设验证下可行",
            )
            with self.assertRaises(FileNotFoundError):
                run_state.update_method_command(update)
            (run_dir / "attempts" / method_id / "FINDINGS.md").write_text(
                "# 方法实验发现\n\n基线与候选方法已按预设完成比较。\n",
                encoding="utf-8",
            )
            run_state.update_method_command(update)
            state = run_state.load_state(run_dir)
            self.assertEqual(state["methods"][0]["status"], "feasible")

    def test_saturation_requires_empty_queue_and_zero_method_batches(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run_dir = self.init_run(root, topic="队列结局预测")
            for index in range(2):
                batch = argparse.Namespace(
                    run_dir=str(run_dir),
                    query_summary=f"batch {index}",
                    new_sources=1,
                    new_methods=0,
                    decision_changed="no",
                    notes="",
                )
                run_state.search_batch_command(batch)
            close = argparse.Namespace(run_dir=str(run_dir), rationale="证据层已覆盖且未发现新方法")
            run_state.close_saturated_command(close)
            state = run_state.load_state(run_dir)
            self.assertEqual(state["status"], "search_saturated")

    def test_validate_detects_clean_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run_dir = self.init_run(root)
            self.assertEqual(run_state.validate_state(run_dir, run_state.load_state(run_dir)), [])

    def test_deadline_is_a_normal_stop(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run_dir = self.init_run(root)
            state = run_state.load_state(run_dir)
            state["deadline_at"] = run_state.iso_time(run_state.utc_now() - timedelta(seconds=1))
            run_state.atomic_write_json(run_dir / "run_state.json", state)
            self.assertTrue(run_state.apply_deadline(run_dir, run_state.load_state(run_dir)))
            state = run_state.load_state(run_dir)
            self.assertEqual(state["normal_stop_reason"], "deadline_reached")
            pause = argparse.Namespace(
                run_dir=str(run_dir),
                reason="不应覆盖正常终止",
                next_action="",
                blocked=False,
            )
            with self.assertRaises(ValueError):
                run_state.pause_command(pause)

    def test_data_fingerprint_changes_with_file_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run_dir = self.init_run(root)
            data = root / "data.csv"
            before = run_state.load_state(run_dir)["data_fingerprint"]
            data.write_text("id,y\n1,0\n2,1\n", encoding="utf-8")
            _, after = run_state.collect_data_manifest([data], root)
            self.assertNotEqual(before, after)
            problems = run_state.validate_state(run_dir, run_state.load_state(run_dir))
            self.assertTrue(any("data fingerprint changed" in item for item in problems))

    def test_formal_project_attempt_updates_global_index(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ("01_data", "02_code", "09_backup"):
                (root / name).mkdir()
            (root / "CLAUDE.md").write_text("# 测试项目规则\n", encoding="utf-8")
            index = root / "09_backup" / "EXPERIMENTS.md"
            index.write_text(
                "# 探索实验索引\n\n"
                "| 实验ID | 日期 | 问题 / 假设 | 主线基线 | 唯一改动 | 数据切分与主指标 | 预设晋级标准 | 状态 | 目录 |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n",
                encoding="utf-8",
            )
            run_dir = self.init_run(root, topic="既定主题")
            register = argparse.Namespace(
                run_dir=str(run_dir),
                name="Poisson regression",
                method_family="count",
                source_id="PMID:123",
                estimand="rate ratio",
                data_mapping="count + offset + exposure",
                required_variable=["count", "offset"],
                evidence_status="abstract_verified",
                notes="",
            )
            with patch("builtins.print") as output:
                run_state.register_method_command(register)
            method_id = json.loads(output.call_args.args[0])["method_id"]
            start = argparse.Namespace(
                run_dir=str(run_dir),
                method_id=method_id,
                baseline="锁定基线",
                unique_change="计数分布",
                split_metric="相同切分与偏差指标",
                advance_criterion="诊断通过",
            )
            run_state.start_method_command(start)
            self.assertIn(f"| {method_id} |", index.read_text(encoding="utf-8"))
            self.assertEqual(run_state.validate_state(run_dir, run_state.load_state(run_dir)), [])


if __name__ == "__main__":
    unittest.main()
