---
name: data-auto-processing-skill
description: Automatically inspect, clean, split, and report on CSV or Excel datasets. Use when a user provides a tabular data file and wants one-click preprocessing, data-quality checks, date detection, configurable train/validation/test CSV files, outlier reporting, target-column inference, Markdown/HTML reports, or optional machine-learning-ready exports.
---

# Data Auto Processing Skill

## 用途

对用户提供的 CSV 或 Excel 数据执行可审计的一键预处理：读取、检查、清洗、异常值检测、目标列识别、数据划分和 Markdown 报告生成。

## 什么时候使用

- 用户上传 CSV、XLSX 或 XLS 文件并要求检查数据质量。
- 用户要求清洗表格数据并生成训练、验证、测试集。
- 用户要求生成缺失值、重复值、字段类型或异常值报告。
- 用户希望快速准备机器学习数据，但不希望原始数据被修改。

## 输入要求

- 必须提供一个存在的 `.csv`、`.xlsx` 或 `.xls` 文件。
- 可选提供输出目录，默认使用 `outputs`。
- 可选提供目标列 `target_col`。
- Excel 文件默认读取第一个工作表。

## 输出文件

所有文件写入指定的输出目录：

- `cleaned_data.csv`：清洗后的完整数据。
- `train.csv`：约 80% 的清洗数据。
- `val.csv`：约 10% 的清洗数据。
- `test.csv`：约 10% 的清洗数据。
- `data_processing_report.md`：完整处理报告和审计记录。
- `data_processing_report.html`：便于浏览器查看的 HTML 报告。
- `processing_metadata.json`：可供其他程序读取的处理元数据。
- 使用 `--prepare_ml` 时额外输出 `ml_train.csv`、`ml_val.csv`、`ml_test.csv` 和 `preprocessing_pipeline.joblib`。

## 标准处理流程

1. 验证输入路径和文件类型。
2. 读取数据，不修改或覆盖原始文件。
3. 记录原始数据概况、缺失值和重复值。
4. 统一缺失值表示，修剪文本字段前后空格，并谨慎识别日期字段。
5. 删除完全重复的行，并记录删除数量和比例。
6. 按字段语义填充缺失值：
   - 数值列使用中位数。
   - 低基数类别列使用众数。
   - 高基数文本列使用空字符串。
7. 使用 IQR 方法检测数值异常值，只记录，不删除。
8. 使用用户目标列，或谨慎推断目标列。
9. 按 80% / 10% / 10% 划分；分类任务在条件允许时分层。
10. 保存所有结果并生成报告。

运行：

```bash
python scripts/process_data.py --input <数据文件> --output_dir <输出目录> [--target_col <目标列>] [--config <JSON配置>] [--prepare_ml]
```

## 安全规则

- 绝不覆盖或修改原始数据。
- 不删除任何字段。
- 只删除完全重复行，并在报告中记录数量和比例。
- 不自动删除异常值。
- 不静默删除大量数据；如果重复行删除比例超过 10%，必须在报告中给出高风险提示。
- 所有关键处理动作必须写入报告。
- 如果输出路径与输入路径相同，立即停止并报错。

## 异常处理规则

- 不支持的文件类型：停止并说明支持格式。
- 文件不存在、为空或无法读取：停止并输出明确错误。
- 用户指定的目标列不存在：停止并列出可用字段。
- 样本量太小或类别分布不允许分层：退化为普通随机划分，并写入报告。
- 无法可靠推断目标列：继续清洗和划分，但在报告中说明未识别目标列。
- 某列无法使用中位数或众数填充：保留缺失值，并记录风险。
- 日期候选列解析成功率不足：保留原始字段并记录风险。
- ML 导出只在识别到目标列时执行，并只在训练集上拟合预处理器，避免数据泄漏。

## 最终检查清单

- [ ] 原始文件仍然存在且未被覆盖。
- [ ] 输出目录包含五个规定文件。
- [ ] 清洗后字段数量与原始字段数量一致。
- [ ] 报告包含所有关键动作、异常值和风险提示。
- [ ] 数据划分总行数等于清洗后总行数。
- [ ] 用户指定的目标列已正确使用，或推断结果已说明。
