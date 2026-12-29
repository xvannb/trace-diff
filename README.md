简体中文 · [English](docs/README.en.md)

# trace-diff

面向 Coding Agent 的轻量级会话诊断与对比工具。从本地 `.jsonl` / `.json` 会话轨迹中精准定位 **KV Cache 击穿**、**工具空转（Thrashing）** 与 **上下文暴涨拐点**，支持单次诊断与 `Run A / Run B` 对比。

![trace-diff 界面预览](docs/assets/preview.png)

## 核心能力

- **三类核心异常自动定位**
  - **缓存击穿（Cache Bust）**：检测缓存命中率骤降或前缀失效步，量化未命中重算消耗。
  - **工具空转（Thrashing）**：识别滑动窗口内重复修改同一目标或连续失败重试区间，统计空耗 Token。
  - **上下文暴涨（Context Spike）**：定位单步输入体量剧烈尖峰及其对后续步骤的持续膨胀税。
- **双会话对比（Diff A/B）**：输出步数、总 Token、缓存命中率、估算费用差值与首个分化步。
- **多源轨迹自动识别**：原生解析 **Codex CLI**、**Claude Code**、**Antigravity / Transcript** 及通用 `trace-diff` 开放 JSONL/JSON 格式，损坏行自动容错。
- **纯本地、只读运行**：零第三方运行时依赖（纯 Python 3 标准库），只读扫描本机常见会话目录，不上传、不改写任何日志。

## 快速上手

### 1. 一键桌面应用

```powershell
# 从源码直接启动独立窗口应用（中英切换、只读本机会话发现、文件拖放解析）
python -m trace_diff --app

# 或打包为单文件 Windows 独立应用 release\TraceDiff.exe（双击即开）
.\build_app.ps1
```

### 2. 命令行（CLI）

```bash
pip install .

# 运行内置脱敏示例（14 步 92% 缓存 vs 29 步 41% 缓存）
trace-diff --demo

# 单次会话诊断
trace-diff run.jsonl

# 双会话对比 + 导出离线单文件 HTML 报告
trace-diff run_a.jsonl run_b.jsonl --export report.html

# 英文输出 / 机器可读 JSON
trace-diff --demo --lang en --json
```

## 测试与开发

```bash
python -m unittest discover -s tests -v
```

## 许可协议

[MIT](LICENSE)
