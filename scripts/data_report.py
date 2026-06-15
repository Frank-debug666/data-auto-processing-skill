"""生成 Markdown 数据处理报告。"""

from pathlib import Path
from typing import Any

import markdown
import pandas as pd


def build_data_summary(data: pd.DataFrame) -> dict[str, Any]:
    """生成一个数据集的基础统计摘要。"""
    return {
        "rows": len(data),
        "columns": len(data.columns),
        "column_names": [str(column) for column in data.columns],
        "dtypes": {str(column): str(dtype) for column, dtype in data.dtypes.items()},
        "missing": {str(column): int(count) for column, count in data.isna().sum().items()},
        "duplicate_rows": int(data.duplicated().sum()),
        "unique_counts": {
            str(column): int(data[column].nunique(dropna=True)) for column in data.columns
        },
    }


def _markdown_table(headers: list[str], rows: list[list[Any]]) -> str:
    """将简单二维数据转换为 Markdown 表格。"""
    table_lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        safe_values = [str(value).replace("|", "\\|").replace("\n", " ") for value in row]
        table_lines.append("| " + " | ".join(safe_values) + " |")
    return "\n".join(table_lines)


def generate_report(
    report_path: Path,
    input_path: Path,
    original_summary: dict[str, Any],
    cleaned_summary: dict[str, Any],
    outlier_results: dict[str, dict[str, Any]],
    split_info: dict[str, Any],
    actions: list[str],
    risks: list[str],
    target_column: str | None,
    target_reason: str,
    task_type: str,
    html_report_path: Path | None = None,
) -> None:
    """生成完整的 Markdown 数据处理报告。"""
    dtype_rows = [
        [
            column,
            original_summary["dtypes"][column],
            cleaned_summary["dtypes"].get(column, "不存在"),
            original_summary["unique_counts"][column],
            cleaned_summary["unique_counts"].get(column, 0),
        ]
        for column in original_summary["column_names"]
    ]
    missing_rows = [
        [
            column,
            original_summary["missing"][column],
            cleaned_summary["missing"].get(column, 0),
        ]
        for column in original_summary["column_names"]
    ]
    outlier_rows = [
        [
            column,
            result["outlier_count"],
            f'{result["lower_bound"]:.4g}',
            f'{result["upper_bound"]:.4g}',
            result["sample_values"] or "无",
        ]
        for column, result in outlier_results.items()
    ]

    report_lines = [
        "# 数据处理报告",
        "",
        f"- 原始文件：`{input_path}`",
        "- 原始文件未被修改或覆盖。",
        "",
        "## 1. 原始数据概况",
        "",
        f"- 行数：{original_summary['rows']}",
        f"- 列数：{original_summary['columns']}",
        f"- 字段名：{', '.join(original_summary['column_names'])}",
        f"- 完全重复行：{original_summary['duplicate_rows']}",
        "",
        "## 2. 清洗后数据概况",
        "",
        f"- 行数：{cleaned_summary['rows']}",
        f"- 列数：{cleaned_summary['columns']}",
        f"- 完全重复行：{cleaned_summary['duplicate_rows']}",
        f"- 删除行数：{original_summary['rows'] - cleaned_summary['rows']}",
        "- 删除字段数：0",
        "",
        "## 3. 缺失值统计",
        "",
        _markdown_table(["字段", "原始缺失值", "清洗后缺失值"], missing_rows),
        "",
        "## 4. 重复值统计",
        "",
        f"- 原始完全重复行数量：{original_summary['duplicate_rows']}",
        f"- 清洗后完全重复行数量：{cleaned_summary['duplicate_rows']}",
        "",
        "## 5. 字段类型和唯一值统计",
        "",
        _markdown_table(
            ["字段", "原始类型", "清洗后类型", "原始唯一值数", "清洗后唯一值数"],
            dtype_rows,
        ),
        "",
        "## 6. 异常值检测结果",
        "",
        "异常值使用 IQR 方法检测，仅记录，没有自动删除。",
        "",
        _markdown_table(
            ["数值字段", "异常值数量", "下界", "上界", "异常值示例"],
            outlier_rows,
        )
        if outlier_rows
        else "没有可检测的数值字段。",
        "",
        "## 7. 目标列和数据划分结果",
        "",
        f"- 目标列：`{target_column}`" if target_column else "- 目标列：未识别",
        f"- 识别说明：{target_reason}",
        f"- 任务类型：{task_type}",
        f"- 是否使用分层划分：{'是' if split_info['stratified'] else '否'}",
        f"- 训练集：{split_info['train_rows']} 行",
        f"- 验证集：{split_info['val_rows']} 行",
        f"- 测试集：{split_info['test_rows']} 行",
        "",
        "## 8. 自动处理动作记录",
        "",
    ]

    report_lines.extend([f"{index}. {action}" for index, action in enumerate(actions, 1)])
    if not actions:
        report_lines.append("- 没有需要执行的清洗动作。")

    report_lines.extend(["", "## 9. 风险提示", ""])
    report_lines.extend([f"- {risk}" for risk in risks] or ["- 未发现额外高风险问题。"])

    report_lines.extend(
        [
            "",
            "## 10. 下一步建议",
            "",
            "- 结合业务含义检查 IQR 标记的异常值，不要仅凭统计规则删除。",
            "- 在建模前确认目标列是否正确，并检查类别分布是否平衡。",
            "- 检查标识符、时间字段和可能造成数据泄漏的字段。",
            "- 根据模型需要进行类别编码、特征缩放和特征工程。",
            "",
        ]
    )

    report_text = "\n".join(report_lines)
    report_path.write_text(report_text, encoding="utf-8")

    if html_report_path:
        body = markdown.markdown(report_text, extensions=["tables"])
        html = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>数据处理报告</title>
<style>
body {{ max-width: 1100px; margin: 40px auto; padding: 0 24px; font: 16px/1.7 Arial, sans-serif; color: #1f2937; }}
h1, h2 {{ color: #0f172a; }}
table {{ border-collapse: collapse; width: 100%; margin: 16px 0; }}
th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: left; }}
th {{ background: #f1f5f9; }}
code {{ background: #f1f5f9; padding: 2px 5px; border-radius: 4px; }}
</style>
</head>
<body>{body}</body>
</html>
"""
        html_report_path.write_text(html, encoding="utf-8")
