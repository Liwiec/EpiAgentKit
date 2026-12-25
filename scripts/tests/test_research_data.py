"""整理数据的两份文件：供程序读取的 CSV 和供研究者审阅的 Excel。"""

import csv
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HAS_OPENPYXL = importlib.util.find_spec("openpyxl") is not None

R_CASE = """
source(commandArgs(TRUE)[1], encoding = "UTF-8")
data <- data.frame(hospital_no = c("90001", "90002"), wbc = c(8.5, NA), id = c("001", "002"), female = c(TRUE, FALSE),
  t0 = as.POSIXct(c("2024-01-01 08:30:00", "2024-01-02 00:00:00"), tz = "Asia/Shanghai"), after_drug = c("=甲,乙", NA))
dictionary <- data.frame(name = c("id", "hospital_no", "t0", "wbc", "female", "after_drug"),
  label = c("编号", "住院号", "起点", "白细胞", "女性", "用药"), group = c("标识", "标识", "标识", "检验", "人口学", "用药"),
  review_only = c(FALSE, TRUE, FALSE, FALSE, FALSE, FALSE), unit = c("", "", "", "10^9/L", "", ""), note = "", sheet = c("", "", "预测变量", "预测变量", "预测变量", "起点后"))
write_research_data(data, dictionary, commandArgs(TRUE)[2], c("id", "hospital_no"),
  extra = list(样本情况 = data.frame(指标 = "人数", 数值 = 2L)))
"""


def load(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(HAS_OPENPYXL, "openpyxl is unavailable")
class ResearchDataTests(unittest.TestCase):
    def check(self, stem):
        from openpyxl import load_workbook

        with open(f"{stem}.csv", encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        self.assertEqual(list(rows[0]), ["id", "t0", "wbc", "female", "after_drug"])
        self.assertEqual(list(rows[0].values()), ["001", "2024-01-01 08:30:00", "8.5", "1", "=甲,乙"])
        self.assertEqual((rows[1]["wbc"], rows[1]["after_drug"]), ("", ""))
        book = load_workbook(f"{stem}.xlsx")
        self.assertEqual(book.sheetnames, ["变量说明", "预测变量", "起点后", "样本情况"])
        self.assertEqual([[c.value for c in row] for row in book["样本情况"]], [["指标", "数值"], ["人数", 2]])
        sheet = book["预测变量"]
        self.assertEqual([c.value for c in sheet[2]], ["编号", "住院号", "起点", "白细胞\n（10^9/L）", "女性"])
        self.assertEqual((sheet["A3"].value, sheet["B3"].value, sheet["D4"].value), ("001", "90001", None))
        self.assertEqual((sheet.freeze_panes, sheet.auto_filter.ref), ("C3", "A2:E4"))
        self.assertEqual(len(sheet.conditional_formatting), 3)
        self.assertEqual((book["起点后"]["C3"].value, book["起点后"]["C3"].data_type), ("=甲,乙", "s"))
        self.assertEqual([c.value for c in book["变量说明"][6]][6:], [1, 0.5])
        self.assertEqual(book["变量说明"]["D3"].value, "不写入 CSV")

    def test_python_output(self):
        from datetime import datetime

        helper = load(ROOT / "skills/python-biostats/scripts/research_data.py")
        data = [
            {"hospital_no": "90001", "wbc": 8.5, "id": "001", "female": True, "t0": datetime(2024, 1, 1, 8, 30), "after_drug": "=甲,乙"},
            {"hospital_no": "90002", "wbc": float("nan"), "id": "002", "female": False, "t0": datetime(2024, 1, 2), "after_drug": None},
        ]
        dictionary = [
            {"name": "id", "label": "编号", "group": "标识"},
            {"name": "hospital_no", "label": "住院号", "group": "标识", "review_only": True},
            {"name": "t0", "label": "起点", "group": "标识", "sheet": "预测变量"},
            {"name": "wbc", "label": "白细胞", "group": "检验", "unit": "10^9/L", "sheet": "预测变量"},
            {"name": "female", "label": "女性", "group": "人口学", "sheet": "预测变量"},
            {"name": "after_drug", "label": "用药", "group": "用药", "sheet": "起点后"},
        ]
        with tempfile.TemporaryDirectory() as directory:
            helper.write_research_data(data, dictionary, Path(directory) / "sample_v1", ["id", "hospital_no"],
                                       extra={"样本情况": [{"指标": "人数", "数值": 2}]})
            self.check(Path(directory) / "sample_v1")
            with self.assertRaisesRegex(ValueError, "不一致"):
                helper.write_research_data(data, dictionary[:-1], Path(directory) / "bad", ["id"])

    def test_r_output(self):
        rscript = shutil.which("Rscript")
        if rscript is None:
            self.skipTest("Rscript is unavailable")
        if subprocess.run([rscript, "-e", "stopifnot(requireNamespace('openxlsx'))"], capture_output=True).returncode:
            self.skipTest("openxlsx is unavailable")
        environment = {k: v for k, v in os.environ.items() if not k.startswith("LC_") and k != "LANG"}
        with tempfile.TemporaryDirectory() as directory:
            case, stem = Path(directory) / "case.R", Path(directory) / "sample_v1"
            case.write_text(R_CASE, encoding="utf-8")
            helper = ROOT / "skills/r-biostats/scripts/research_data.R"
            result = subprocess.run([rscript, "--vanilla", "--encoding=UTF-8", str(case), helper.as_posix(), stem.as_posix()],
                                    capture_output=True, text=True, encoding="utf-8", errors="replace", env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.check(stem)

    def test_final_check_accepts_research_data_versions_only(self):
        sys.path.insert(0, str(ROOT / "hooks"))
        self.addCleanup(sys.path.remove, str(ROOT / "hooks"))
        pattern = load(ROOT / "hooks/final_project_check.py").RESEARCH_DATA_PATTERN
        self.assertTrue(pattern.match("results/derived/infection_episodes_v2.csv"))
        self.assertFalse(pattern.match("03_tables/Table1_baseline_v2.xlsx"))


if __name__ == "__main__":
    unittest.main()
