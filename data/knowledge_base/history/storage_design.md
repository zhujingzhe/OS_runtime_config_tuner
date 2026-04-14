# 历史数据存储设计

建议使用 **SQLite** 数据库或 **JSON Lines** 文件来存储历史调优记录。

## 推荐的数据结构 (JSON Schema)

每一条调优记录应该包含以下字段：

```json
{
    "id": "uuid-v4-string",
    "timestamp": "2023-10-27T10:00:00Z",
    "workload_meta": {
        "type": "redis_benchmark",
        "concurrency": 100,
        "data_size": "1KB"
    },
    "environment": {
        "os": "Ubuntu 22.04",
        "kernel": "5.15.0-generic",
        "cpu_cores": 8,
        "memory_gb": 16
    },
    "parameters": {
        "net.core.somaxconn": 1024,
        "vm.swappiness": 10
    },
    "metrics": {
        "throughput_qps": 45000.5,
        "latency_p99_ms": 2.1,
        "cpu_usage_percent": 65.4
    },
    "score": 0.85 // 归一化后的综合评分
}
```

## 存储方式建议

1. **开发阶段**: 直接使用 `.jsonl` 文件追加写入。

    - 优点：简单，人类可读，方便 Python `pandas` 读取。
    - 路径：`knowledge_pool/history/tuning_log.jsonl`

2. **生产阶段**: 使用 SQLite。
    - 优点：支持 SQL 查询（例如：“查找过去 QPS > 50000 的所有配置”）。
    - 文件：`knowledge_pool/history/tuning_data.db`
