# Boot参数测试工具

基于 `kernel_tuner/actuators/grub_controller.py` 的本地测试工具，用于测试 boot 参数对系统性能的影响。

## 功能特性

- ✓ 复用现有 `grub_controller.py` 的逻辑
- ✓ 本地执行，无需 SSH 连接
- ✓ 自动备份/恢复 GRUB 配置
- ✓ 集成 Apache Bench 性能测试
- ✓ 参数生效验证
- ✓ 性能对比分析

## 使用方法

### 快速开始

```bash
cd /home/zjz/runtime_config/test/testboot_param
python test_mitigations_off.py
```

### 交互式菜单

运行后会显示菜单：

```
============================================================
Boot参数测试工具 - mitigations=off
============================================================
1) 查看当前状态
2) 注入 mitigations=off 参数
3) 验证参数是否生效
4) 运行Apache Bench测试
5) 性能对比测试
6) 恢复原始GRUB配置
7) 重启系统
0) 退出
============================================================
```

### 推荐测试流程

1. **查看当前状态** (选项1)
   - 查看当前启动参数
   - 确认 mitigations 状态

2. **注入参数** (选项2)
   - 自动备份 GRUB 配置
   - 注入 `mitigations=off` 参数
   - 更新 GRUB

3. **重启系统** (选项7)
   - 使参数生效

4. **验证参数** (选项3)
   - 确认参数已生效

5. **性能测试** (选项4 或 5)
   - 运行 Apache Bench
   - 对比性能差异

6. **恢复配置** (选项6)
   - 恢复原始 GRUB 配置（可选）

## 依赖要求

- Python 3.x
- sudo 权限
- Apache Bench (ab)
  - 安装: `sudo apt-get install apache2-utils`

## 代码结构

```
testboot_param/
├── test_mitigations_off.py   # 主测试脚本
└── README.md                  # 本文档
```

### 主要类

- `LocalGrubController`: 本地 GRUB 控制器，复用 `grub_controller.py` 逻辑
- `LocalApacheBenchmark`: 本地 Apache Bench 测试器
- `BootParamTester`: 主测试器，提供交互式菜单

## 测试参数说明

### mitigations=off

禁用内核安全缓解措施，可以提升性能但可能降低安全性。

**适用场景:**
- 性能测试
- 受控环境
- 安全隔离的系统

**不适用场景:**
- 生产环境
- 多租户系统
- 需要高安全性的环境

## Apache Bench 配置

默认配置:
- 请求数: 100,000
- 并发数: 50
- 启用 Keep-Alive

可在 `LocalApacheBenchmark.run()` 中修改。

## 注意事项

⚠️ **警告**:
- 此工具会修改 GRUB 配置
- 建议在测试环境中使用
- 会自动备份配置文件
- 生产环境使用前请充分测试

## 故障排查

### ab 命令未找到

```bash
# Ubuntu/Debian
sudo apt-get install apache2-utils

# CentOS/RHEL
sudo yum install httpd-tools
```

### GRUB 更新失败

检查是否有 sudo 权限:
```bash
sudo -v
```

### 系统无法重启

- 检查是否有重要进程未关闭
- 手动执行: `sudo reboot`

## 开发说明

基于以下现有代码:
- `src/kernel_tuner/actuators/grub_controller.py`
- `src/kernel_tuner/core/evaluation/benchmark.py`
- `src/kernel_tuner/remote/ssh_manager.py`

## 许可证

与项目主许可证相同。
