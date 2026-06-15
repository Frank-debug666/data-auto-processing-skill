"""核心工具函数的基础测试。"""

import sys
import unittest
from pathlib import Path

import pandas as pd

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from utils import detect_and_convert_dates, detect_outliers_iqr, infer_target_column


class UtilsTests(unittest.TestCase):
    def test_infer_target_column_by_common_name(self) -> None:
        data = pd.DataFrame({"feature": [1, 2], "label": ["yes", "no"]})
        target, _ = infer_target_column(data)
        self.assertEqual(target, "label")

    def test_detect_outlier_iqr(self) -> None:
        data = pd.DataFrame({"value": [10, 11, 12, 13, 1000]})
        results = detect_outliers_iqr(data)
        self.assertEqual(results["value"]["outlier_count"], 1)

    def test_detect_and_convert_date_column(self) -> None:
        data = pd.DataFrame({"created_date": ["2026-01-01", "2026-01-02"]})
        converted, columns, risks = detect_and_convert_dates(data)
        self.assertEqual(columns, ["created_date"])
        self.assertFalse(risks)
        self.assertTrue(pd.api.types.is_datetime64_any_dtype(converted["created_date"]))


if __name__ == "__main__":
    unittest.main()
