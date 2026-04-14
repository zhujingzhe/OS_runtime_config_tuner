# 内核参数优化项目框架

本项目旨在通过远程调优和策略选择来优化内核参数配置。

## 目录结构说明

### 1. knowledge_pool (知识库)

用于存储历史调优数据、专家知识、以及预训练模型。

-   建议存放内容：
    -   历史参数配置及其性能指标数据库
    -   内核参数说明文档与依赖关系图
    -   离线训练好的推荐模型

### 2. remote_tuning (远程调优与测评)

负责与目标机器进行交互，下发配置并收集反馈。

-   **evaluation/**: 测评反馈模块

    -   包含基准测试工具 (Benchmarks)
    -   性能数据采集脚本 (如采集吞吐量、延迟、CPU 利用率等)
    -   评分与反馈生成逻辑

-   建议包含：
    -   通信模块 (RPC/SSH) 用于连接远程目标机
    -   调优任务调度器

### 3. strategies (调优策略)

包含各种参数搜索与优化算法。

-   建议包含：
    -   贝叶斯优化 (Bayesian Optimization)
    -   强化学习 (RL) - _注：当前目录下已有的 `rl/` 目录可归入此类_
    -   遗传算法 (Genetic Algorithms)
    -   基于规则的启发式搜索

## 工作流建议

1. **初始化**: 从 `knowledge_pool` 中检索相似场景的初始配置。
2. **策略选择**: 从 `strategies` 中选择合适的算法生成下一组参数。
3. **远程执行**: `remote_tuning` 模块将参数下发至目标环境。
4. **测评反馈**: `remote_tuning/evaluation` 运行测试并收集指标。
5. **迭代**: 将反馈数据存入 `knowledge_pool` 并更新策略模型，重复步骤 2-4。

## Boot Sparse 采样

`boot_sparse` 采样现在只保留三种模式：

- `random`: 随机采样，带历史使用频次均衡。
- `llm`: 基于 LLM 推荐偏好的采样。
- `importance`: 基于树模型重要性和坏配置惩罚的采样。

常用启动命令示例：

```bash
/home/zjz/miniconda3/bin/python scripts/run_boot_sparse_sampler.py --sampling-strategy random --trials 100 --max-params 16 --cmdline-budget 1024
/home/zjz/miniconda3/bin/python scripts/run_boot_sparse_sampler.py --sampling-strategy llm --trials 100 --max-params 16 --cmdline-budget 1024
/home/zjz/miniconda3/bin/python scripts/run_boot_sparse_sampler.py --sampling-strategy importance --trials 100 --max-params 16 --cmdline-budget 1024
```

对应 history 文件默认分别写入：

- `data/experiments/boot_sparse/history.random.json`
- `data/experiments/boot_sparse/history.llm.json`
- `data/experiments/boot_sparse/history.importance.json`

history 记录不再保存 `score` 字段，避免默认 baseline 变化时导致历史分数字段失真。
