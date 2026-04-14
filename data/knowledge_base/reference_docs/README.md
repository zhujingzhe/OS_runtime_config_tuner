# 参考文档数据 (Reference Docs)

此目录用于存放从外部源（如 kernel.org）获取的原始参考数据。

## 数据获取

我们提供了一个工具脚本 `tools/fetch_kernel_params.py` 来从 Linux 内核文档中抓取参数说明。

### 使用方法

```bash
python3 tools/fetch_kernel_params.py
```

该脚本会生成 `kernel_parameters_raw.json`。

## 数据处理 (ETL)

原始数据通常是非结构化的。建议编写后续的处理脚本，将 `kernel_parameters_raw.json` 转换为 `knowledge_pool/schema/params_def.json` 中定义的标准格式。

### 转换逻辑建议

1. **清洗**: 去除描述中的 HTML 标签和多余空格。
2. **分类**: 根据 Tag (如 `[NET]`, `[MM]`) 自动填充 `category` 字段。
3. **类型推断**: 从描述中提取关键词（如 "integer", "seconds"）来推断 `type` 和 `range`。
4. **人工校验**: 自动转换的数据可能不准确，建议保留 `manual_review_needed` 标记。
