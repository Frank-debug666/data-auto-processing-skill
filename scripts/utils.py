"""数据处理过程使用的通用函数。"""

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd


MISSING_TEXT_VALUES = {
    "",
    "none",
    "null",
    "nan",
    "na",
    "n/a",
    "<na>",
    "missing",
}


def detect_file_type(file_path: Path) -> str:
    """根据扩展名识别输入文件类型。"""
    suffix = file_path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix in {".xlsx", ".xls"}:
        return "excel"
    raise ValueError("不支持的文件类型。仅支持 CSV、XLSX 和 XLS 文件。")


def normalize_missing_values(data: pd.DataFrame) -> pd.DataFrame:
    """统一缺失值表示，并去除文本字段前后空格。"""
    normalized_data = data.copy(deep=True)

    for column in normalized_data.select_dtypes(include=["object", "string"]).columns:
        normalized_data[column] = normalized_data[column].map(_normalize_text_value)

    return normalized_data


def detect_and_convert_dates(
    data: pd.DataFrame,
    explicit_date_columns: list[str] | None = None,
    minimum_success_ratio: float = 0.8,
) -> tuple[pd.DataFrame, list[str], list[str]]:
    """识别并转换日期字段；只转换名称或配置明确提示的字段。"""
    converted_data = data.copy(deep=True)
    converted_columns: list[str] = []
    risks: list[str] = []
    date_name_hints = {"date", "time", "datetime", "timestamp", "日期", "时间"}
    explicit_columns = explicit_date_columns or []

    missing_explicit_columns = [
        column for column in explicit_columns if column not in converted_data.columns
    ]
    for column in missing_explicit_columns:
        risks.append(f"配置指定的日期列 `{column}` 不存在，已忽略。")

    for column in converted_data.select_dtypes(include=["object", "string"]).columns:
        normalized_name = str(column).strip().lower()
        has_date_hint = any(hint in normalized_name for hint in date_name_hints)
        if column not in explicit_columns and not has_date_hint:
            continue

        non_missing = converted_data[column].dropna()
        if non_missing.empty:
            continue

        parsed_values = pd.to_datetime(converted_data[column], errors="coerce")
        success_ratio = parsed_values.notna().sum() / len(non_missing)
        if success_ratio >= minimum_success_ratio:
            converted_data[column] = parsed_values
            converted_columns.append(str(column))
        else:
            risks.append(
                f"候选日期列 `{column}` 的解析成功率为 {success_ratio:.1%}，低于阈值，未转换。"
            )

    return converted_data, converted_columns, risks


def _normalize_text_value(value: Any) -> Any:
    """规范单个文本值；非文本值保持不变。"""
    if isinstance(value, str):
        stripped_value = value.strip()
        if stripped_value.lower() in MISSING_TEXT_VALUES:
            return pd.NA
        return stripped_value
    return value


def classify_text_columns(data: pd.DataFrame) -> tuple[list[str], list[str]]:
    """将字符串字段简单区分为类别列和文本列。"""
    category_columns: list[str] = []
    text_columns: list[str] = []
    text_name_hints = {
        "text",
        "comment",
        "comments",
        "description",
        "review",
        "message",
        "content",
        "note",
        "notes",
        "remark",
        "remarks",
    }

    for column in data.select_dtypes(include=["object", "string", "category"]).columns:
        unique_count = data[column].nunique(dropna=True)
        non_missing_count = data[column].notna().sum()
        unique_ratio = unique_count / max(non_missing_count, 1)

        if str(column).strip().lower() in text_name_hints:
            text_columns.append(column)
            continue

        # 唯一值较少或占比较低时，将字段视为类别字段。
        if unique_count <= 20 or unique_ratio <= 0.2:
            category_columns.append(column)
        else:
            text_columns.append(column)

    return category_columns, text_columns


def fill_missing_values(
    data: pd.DataFrame,
) -> tuple[pd.DataFrame, list[str], list[str]]:
    """按数值列、类别列和文本列分别填充缺失值。"""
    cleaned_data = data.copy(deep=True)
    actions: list[str] = []
    risks: list[str] = []

    numeric_columns = cleaned_data.select_dtypes(include=[np.number]).columns.tolist()
    category_columns, text_columns = classify_text_columns(cleaned_data)

    for column in numeric_columns:
        missing_count = int(cleaned_data[column].isna().sum())
        if missing_count == 0:
            continue

        median_value = cleaned_data[column].median()
        if pd.isna(median_value):
            risks.append(f"数值列 `{column}` 全部缺失，无法使用中位数填充。")
            continue

        cleaned_data[column] = cleaned_data[column].fillna(median_value)
        actions.append(
            f"数值列 `{column}` 的 {missing_count} 个缺失值使用中位数 {median_value} 填充。"
        )

    for column in category_columns:
        missing_count = int(cleaned_data[column].isna().sum())
        if missing_count == 0:
            continue

        modes = cleaned_data[column].mode(dropna=True)
        if modes.empty:
            risks.append(f"类别列 `{column}` 全部缺失，无法使用众数填充。")
            continue

        mode_value = modes.iloc[0]
        cleaned_data[column] = cleaned_data[column].fillna(mode_value)
        actions.append(
            f"类别列 `{column}` 的 {missing_count} 个缺失值使用众数 `{mode_value}` 填充。"
        )

    for column in text_columns:
        missing_count = int(cleaned_data[column].isna().sum())
        if missing_count == 0:
            continue
        cleaned_data[column] = cleaned_data[column].fillna("")
        actions.append(f"文本列 `{column}` 的 {missing_count} 个缺失值使用空字符串填充。")

    return cleaned_data, actions, risks


def detect_outliers_iqr(data: pd.DataFrame) -> dict[str, dict[str, Any]]:
    """使用 IQR 方法检测数值列异常值，只返回统计信息。"""
    results: dict[str, dict[str, Any]] = {}

    for column in data.select_dtypes(include=[np.number]).columns:
        values = data[column].dropna()
        if values.empty:
            continue

        q1 = float(values.quantile(0.25))
        q3 = float(values.quantile(0.75))
        iqr = q3 - q1
        lower_bound = q1 - 1.5 * iqr
        upper_bound = q3 + 1.5 * iqr
        outlier_mask = (values < lower_bound) | (values > upper_bound)

        results[column] = {
            "q1": q1,
            "q3": q3,
            "lower_bound": lower_bound,
            "upper_bound": upper_bound,
            "outlier_count": int(outlier_mask.sum()),
            "sample_values": values[outlier_mask].head(5).tolist(),
        }

    return results


def infer_target_column(data: pd.DataFrame) -> tuple[str | None, str]:
    """谨慎推断目标列；证据不足时返回 None。"""
    common_target_names = [
        "target",
        "label",
        "y",
        "class",
        "outcome",
        "result",
        "churn",
        "fraud",
        "price",
    ]
    normalized_names = {str(column).strip().lower(): str(column) for column in data.columns}

    for target_name in common_target_names:
        if target_name in normalized_names:
            column = normalized_names[target_name]
            return column, f"根据常见目标列名称 `{target_name}` 推断。"

    if len(data.columns) > 1:
        last_column = str(data.columns[-1])
        unique_count = data[last_column].nunique(dropna=True)
        if 2 <= unique_count <= 20:
            return last_column, "最后一列具有较低基数，因此将其作为候选目标列。"

    return None, "没有发现足够可靠的目标列线索，未强行推断目标列。"


def infer_task_type(data: pd.DataFrame, target_column: str | None) -> str:
    """根据目标列的数据类型和唯一值数量推断任务类型。"""
    if target_column is None:
        return "unknown"

    target = data[target_column].dropna()
    if target.empty:
        return "unknown"

    unique_count = target.nunique()
    unique_ratio = unique_count / len(target)

    if (
        pd.api.types.is_bool_dtype(target)
        or pd.api.types.is_object_dtype(target)
        or pd.api.types.is_string_dtype(target)
        or pd.api.types.is_categorical_dtype(target.dtype)
    ):
        return "classification"

    if pd.api.types.is_numeric_dtype(target) and (
        unique_count <= 20 or unique_ratio <= 0.05
    ):
        return "classification"

    if pd.api.types.is_numeric_dtype(target):
        return "regression"

    return "unknown"
