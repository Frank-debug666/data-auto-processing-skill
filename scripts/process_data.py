"""CSV / Excel 数据一键处理主程序。"""

import argparse
import json
import sys
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.model_selection import train_test_split

from data_report import build_data_summary, generate_report
from utils import (
    detect_file_type,
    detect_and_convert_dates,
    detect_outliers_iqr,
    fill_missing_values,
    infer_target_column,
    infer_task_type,
    normalize_missing_values,
)


OUTPUT_FILE_NAMES = [
    "cleaned_data.csv",
    "train.csv",
    "val.csv",
    "test.csv",
    "data_processing_report.md",
    "data_processing_report.html",
    "processing_metadata.json",
]
OPTIONAL_OUTPUT_FILE_NAMES = [
    "ml_train.csv",
    "ml_val.csv",
    "ml_test.csv",
    "preprocessing_pipeline.joblib",
]

DEFAULT_CONFIG = {
    "random_state": 42,
    "train_ratio": 0.8,
    "val_ratio": 0.1,
    "test_ratio": 0.1,
    "detect_dates": True,
    "date_columns": [],
    "date_parse_success_ratio": 0.8,
    "duplicate_warning_ratio": 0.1,
}


def parse_arguments() -> argparse.Namespace:
    """读取命令行参数。"""
    parser = argparse.ArgumentParser(description="自动检查、清洗并划分 CSV / Excel 数据。")
    parser.add_argument("--input", required=True, help="输入 CSV 或 Excel 文件路径。")
    parser.add_argument(
        "--output_dir",
        default="outputs",
        help="输出目录，默认是 outputs。",
    )
    parser.add_argument("--target_col", default=None, help="可选的目标列名称。")
    parser.add_argument("--config", default=None, help="可选的 JSON 配置文件路径。")
    parser.add_argument(
        "--prepare_ml",
        action="store_true",
        help="额外生成编码和标准化后的机器学习数据及预处理器。",
    )
    return parser.parse_args()


def load_config(config_path: str | None) -> dict[str, object]:
    """加载 JSON 配置，并与安全默认值合并。"""
    config = DEFAULT_CONFIG.copy()
    if config_path:
        loaded = json.loads(Path(config_path).read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("配置文件根节点必须是 JSON 对象。")
        config.update(loaded)

    ratios = [float(config[key]) for key in ["train_ratio", "val_ratio", "test_ratio"]]
    if any(ratio <= 0 for ratio in ratios) or abs(sum(ratios) - 1.0) > 1e-9:
        raise ValueError("train_ratio、val_ratio、test_ratio 必须大于 0 且总和等于 1。")
    if not isinstance(config["date_columns"], list):
        raise ValueError("date_columns 必须是 JSON 字符串数组。")
    return config


def read_data(input_path: Path, file_type: str) -> pd.DataFrame:
    """读取 CSV 或 Excel；CSV 会尝试常见中文编码。"""
    if file_type == "excel":
        return pd.read_excel(input_path)

    last_error: Exception | None = None
    for encoding in ["utf-8", "utf-8-sig", "gb18030"]:
        try:
            return pd.read_csv(input_path, encoding=encoding)
        except UnicodeDecodeError as error:
            last_error = error

    raise ValueError(f"无法识别 CSV 编码：{last_error}")


def validate_paths(input_path: Path, output_dir: Path) -> None:
    """验证输入和输出路径，防止覆盖原始数据。"""
    if not input_path.exists() or not input_path.is_file():
        raise FileNotFoundError(f"输入文件不存在：{input_path}")

    input_resolved = input_path.resolve()
    for file_name in OUTPUT_FILE_NAMES + OPTIONAL_OUTPUT_FILE_NAMES:
        if (output_dir / file_name).resolve() == input_resolved:
            raise ValueError("输出文件路径与原始输入文件相同，程序已停止以保护原始数据。")


def validate_data(data: pd.DataFrame) -> None:
    """执行基础数据有效性检查。"""
    if data.empty:
        raise ValueError("输入文件没有可处理的数据行。")
    if len(data.columns) == 0:
        raise ValueError("输入文件没有字段。")
    if data.columns.duplicated().any():
        duplicated_columns = data.columns[data.columns.duplicated()].tolist()
        raise ValueError(f"输入文件包含重复字段名：{duplicated_columns}")


def choose_target_column(
    data: pd.DataFrame, requested_target: str | None
) -> tuple[str | None, str]:
    """优先使用用户目标列，否则谨慎推断。"""
    if requested_target:
        if requested_target not in data.columns:
            raise ValueError(
                f"目标列 `{requested_target}` 不存在。可用字段：{list(data.columns)}"
            )
        return requested_target, "使用用户通过 --target_col 指定的目标列。"

    return infer_target_column(data)


def split_data(
    data: pd.DataFrame,
    target_column: str | None,
    task_type: str,
    config: dict[str, object],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, object], list[str]]:
    """按照 80% / 10% / 10% 划分数据，分类任务尽量分层。"""
    risks: list[str] = []
    stratify_values = None
    use_stratify = False
    temporary_ratio = float(config["val_ratio"]) + float(config["test_ratio"])
    temporary_row_count = max(2, round(len(data) * temporary_ratio))
    random_state = int(config["random_state"])
    if temporary_row_count >= len(data):
        raise ValueError("数据行数太少，无法划分为三个非空数据集。")

    # 第一次切分得到 80% 训练集和 20% 临时集。
    if task_type == "classification" and target_column:
        class_counts = data[target_column].value_counts(dropna=False)
        if len(class_counts) > 1 and class_counts.min() >= 2:
            stratify_values = data[target_column]
            use_stratify = True
        else:
            risks.append("目标类别样本数量过少，第一次划分未使用 stratify。")

    try:
        train_data, temporary_data = train_test_split(
            data,
            test_size=temporary_row_count,
            random_state=random_state,
            shuffle=True,
            stratify=stratify_values,
        )
    except ValueError as error:
        use_stratify = False
        risks.append(f"第一次分层划分失败，已退化为普通随机划分：{error}")
        train_data, temporary_data = train_test_split(
            data, test_size=temporary_row_count, random_state=random_state, shuffle=True
        )

    # 将临时集均分为验证集和测试集。
    temporary_stratify = None
    if use_stratify and target_column:
        temporary_counts = temporary_data[target_column].value_counts(dropna=False)
        if len(temporary_counts) > 1 and temporary_counts.min() >= 2:
            temporary_stratify = temporary_data[target_column]
        else:
            use_stratify = False
            risks.append("临时集类别样本数量过少，验证集和测试集未使用 stratify。")

    try:
        test_fraction_of_temporary = float(config["test_ratio"]) / temporary_ratio
        val_data, test_data = train_test_split(
            temporary_data,
            test_size=test_fraction_of_temporary,
            random_state=random_state,
            shuffle=True,
            stratify=temporary_stratify,
        )
    except ValueError as error:
        use_stratify = False
        risks.append(f"第二次分层划分失败，已退化为普通随机划分：{error}")
        val_data, test_data = train_test_split(
            temporary_data,
            test_size=test_fraction_of_temporary,
            random_state=random_state,
            shuffle=True,
        )

    split_info: dict[str, object] = {
        "train_rows": len(train_data),
        "val_rows": len(val_data),
        "test_rows": len(test_data),
        "stratified": use_stratify,
    }
    return train_data, val_data, test_data, split_info, risks


def prepare_ml_outputs(
    train_data: pd.DataFrame,
    val_data: pd.DataFrame,
    test_data: pd.DataFrame,
    target_column: str,
    output_dir: Path,
) -> list[str]:
    """在训练集上拟合预处理器，并导出机器学习就绪数据。"""
    train_features = train_data.drop(columns=[target_column]).copy()
    val_features = val_data.drop(columns=[target_column]).copy()
    test_features = test_data.drop(columns=[target_column]).copy()

    for frame in [train_features, val_features, test_features]:
        for column in frame.select_dtypes(include=["datetime", "datetimetz"]).columns:
            frame[column] = frame[column].map(
                lambda value: value.timestamp() if pd.notna(value) else float("nan")
            )

    numeric_columns = train_features.select_dtypes(include="number").columns.tolist()
    category_columns = [
        column for column in train_features.columns if column not in numeric_columns
    ]
    transformer = ColumnTransformer(
        transformers=[
            ("numeric", StandardScaler(), numeric_columns),
            (
                "category",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                category_columns,
            ),
        ],
        remainder="drop",
    )
    transformer.fit(train_features)
    feature_names = transformer.get_feature_names_out().tolist()

    for name, features, target in [
        ("ml_train.csv", train_features, train_data[target_column]),
        ("ml_val.csv", val_features, val_data[target_column]),
        ("ml_test.csv", test_features, test_data[target_column]),
    ]:
        transformed = pd.DataFrame(
            transformer.transform(features), columns=feature_names, index=features.index
        )
        transformed["__target__"] = target
        transformed.to_csv(output_dir / name, index=False, encoding="utf-8-sig")

    joblib.dump(transformer, output_dir / "preprocessing_pipeline.joblib")
    return [
        "ml_train.csv",
        "ml_val.csv",
        "ml_test.csv",
        "preprocessing_pipeline.joblib",
    ]


def main() -> int:
    """运行完整数据处理流程。"""
    args = parse_arguments()
    input_path = Path(args.input)
    output_dir = Path(args.output_dir)

    try:
        config = load_config(args.config)
        validate_paths(input_path, output_dir)
        file_type = detect_file_type(input_path)
        original_data = read_data(input_path, file_type)
        validate_data(original_data)

        original_summary = build_data_summary(original_data)
        actions = [
            f"读取 `{file_type}` 文件，共 {len(original_data)} 行、{len(original_data.columns)} 列。",
            "统一文本缺失值表示并去除文本字段前后空格。",
        ]
        risks: list[str] = []

        # 所有清洗都在深拷贝上进行，原始数据对象不会被修改。
        cleaned_data = normalize_missing_values(original_data)
        if bool(config["detect_dates"]):
            cleaned_data, converted_dates, date_risks = detect_and_convert_dates(
                cleaned_data,
                explicit_date_columns=list(config["date_columns"]),
                minimum_success_ratio=float(config["date_parse_success_ratio"]),
            )
            risks.extend(date_risks)
            if converted_dates:
                actions.append(f"识别并转换日期字段：{', '.join(converted_dates)}。")
        duplicate_count = int(cleaned_data.duplicated().sum())
        if duplicate_count:
            cleaned_data = cleaned_data.drop_duplicates().reset_index(drop=True)
            duplicate_ratio = duplicate_count / len(original_data)
            actions.append(f"删除 {duplicate_count} 行完全重复数据。")
            if duplicate_ratio > float(config["duplicate_warning_ratio"]):
                risks.append(
                    f"完全重复行删除比例为 {duplicate_ratio:.1%}，超过 10%，请人工复核。"
                )
        else:
            actions.append("未发现需要删除的完全重复行。")

        cleaned_data, fill_actions, fill_risks = fill_missing_values(cleaned_data)
        actions.extend(fill_actions)
        risks.extend(fill_risks)

        outlier_results = detect_outliers_iqr(cleaned_data)
        actions.append("使用 IQR 方法检测数值异常值；没有删除任何异常值。")

        target_column, target_reason = choose_target_column(cleaned_data, args.target_col)
        task_type = infer_task_type(cleaned_data, target_column)
        actions.append(target_reason)
        if target_column is None:
            risks.append("未能可靠识别目标列，数据集划分未使用分层抽样。")

        if len(cleaned_data) < 5:
            raise ValueError("清洗后数据少于 5 行，无法划分三个有意义的数据集。")

        train_data, val_data, test_data, split_info, split_risks = split_data(
            cleaned_data, target_column, task_type, config
        )
        risks.extend(split_risks)
        actions.append(
            f"数据已划分为训练集 {len(train_data)} 行、验证集 {len(val_data)} 行、"
            f"测试集 {len(test_data)} 行。"
        )

        if list(cleaned_data.columns) != list(original_data.columns):
            raise RuntimeError("检测到字段发生变化，程序已停止以避免静默删除字段。")
        if len(train_data) + len(val_data) + len(test_data) != len(cleaned_data):
            raise RuntimeError("数据划分行数不守恒，程序已停止。")

        # 直到全部处理成功后才创建输出目录和写入结果。
        output_dir.mkdir(parents=True, exist_ok=True)
        cleaned_data.to_csv(output_dir / "cleaned_data.csv", index=False, encoding="utf-8-sig")
        train_data.to_csv(output_dir / "train.csv", index=False, encoding="utf-8-sig")
        val_data.to_csv(output_dir / "val.csv", index=False, encoding="utf-8-sig")
        test_data.to_csv(output_dir / "test.csv", index=False, encoding="utf-8-sig")

        generated_files = OUTPUT_FILE_NAMES.copy()
        if args.prepare_ml:
            if target_column:
                ml_files = prepare_ml_outputs(
                    train_data, val_data, test_data, target_column, output_dir
                )
                generated_files.extend(ml_files)
                actions.append("在训练集上拟合预处理器，并导出机器学习就绪数据。")
            else:
                risks.append("未识别目标列，因此没有生成机器学习就绪数据。")

        cleaned_summary = build_data_summary(cleaned_data)
        generate_report(
            report_path=output_dir / "data_processing_report.md",
            input_path=input_path.resolve(),
            original_summary=original_summary,
            cleaned_summary=cleaned_summary,
            outlier_results=outlier_results,
            split_info=split_info,
            actions=actions,
            risks=risks,
            target_column=target_column,
            target_reason=target_reason,
            task_type=task_type,
            html_report_path=output_dir / "data_processing_report.html",
        )

        metadata = {
            "input_file": str(input_path.resolve()),
            "target_column": target_column,
            "task_type": task_type,
            "config": config,
            "generated_files": generated_files,
            "original_shape": [len(original_data), len(original_data.columns)],
            "cleaned_shape": [len(cleaned_data), len(cleaned_data.columns)],
            "split_rows": split_info,
        }
        (output_dir / "processing_metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
        )

        print("数据处理完成。")
        print(f"输出目录：{output_dir.resolve()}")
        print("已生成：" + "、".join(generated_files))
        return 0

    except Exception as error:
        print(f"数据处理失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
