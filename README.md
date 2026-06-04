# RunningHub 批量自动化生图工具 v2.3

**RunningHub Batch Generator** — 工作流批量自动化客户端

[English](#english) | [中文](#中文)

<div align="center">

![License](https://img.shields.io/badge/license-MIT-blue.svg)
![Python](https://img.shields.io/badge/python-3.10+-brightgreen.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg)

<br/><br/>

![主界面预览](docs/images/screenshot.jpg)

</div>

---

## 中文

### ✨ 功能亮点

- **📂 目录监听** — 放入产品文件夹即自动识别并加入生图队列
- **🤖 AI 视觉对齐** — 基于 EfficientNet + 匈牙利算法，自动统一不同产品的图片排列顺序
- **🔁 断点续传** — 基于任务指纹的去重机制，重启不重复扣费
- **📊 实时仪表盘** — Rich TUI 驱动的终端仪表盘，实时显示进度、余额、日志
- **⚡ 并发生图** — 多线程并发提交/轮询/下载，最大化吞吐量
- **🛡️ 自动重试** — 网络异常自动重试，连续失败自动隔离

### 📁 目录结构要求

```
[工作根目录]/
├── 场景图/          ← 放入场景底图 (如: 01.png, 02.png)
├── 产品A/           ← 放入产品A的白底素材 (如: left.jpg, right.jpg)
├── 产品B/           ← 放入产品B的白底素材
└── ... (更多产品)
```

### 🚀 快速开始

#### 环境要求

- Python 3.10+
- NVIDIA GPU (可选，AI 对齐功能需要 CUDA；生图功能不需要)

#### 安装

```bash
# 克隆仓库
git clone https://github.com/Lijunnan/RunningHub-BatchGenerator.git
cd RunningHub-BatchGenerator

# 创建虚拟环境
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

# 安装依赖
pip install -e .
```

#### 配置

```bash
# 复制配置模板
cp config.example.json config.json
```

编辑 `config.json`，填入你的 RunningHub API Key 和 WebApp ID：

```json
{
  "api_key": "your_api_key_here",
  "webapp_id": "your_webapp_id_here"
}
```

> API Key 在 [RunningHub 官网](https://www.runninghub.cn) 的个人中心获取。

#### 运行

```bash
# Windows
启动.bat

# 或直接运行
python RunningHub_BatchGenerator.py

# Linux/macOS
bash 启动.sh
```

启动后会进入交互式向导，按提示选择目录、确认配置即可。

### ⌨️ 运行时操作

| 按键 | 功能 |
|------|------|
| `R` | 手动刷新账户余额 |
| `↑` / `↓` | 滚动日志 |
| `PageUp` / `PageDown` | 快速翻页日志 |
| `End` | 回到日志底部 |
| `Ctrl+C` (一次) | 温和退出 (等待当前任务完成) |
| `Ctrl+C` (两次) | 强制退出 |

### 🏗️ 架构概览

```
RunningHub_BatchGenerator.py   # 入口，信号处理，向导流程编排
├── src/core/
│   ├── config.py              # 冻结数据类配置，从 config.json 加载
│   ├── state.py               # 状态持久化 (state.json)，原子写入
│   └── logger.py              # 日志配置，彩色控制台 + 文件输出
├── src/api/
│   └── runninghub.py          # RunningHub API 客户端 (上传/提交/轮询/下载)
├── src/processor/
│   ├── batch.py               # 批处理引擎 (目录扫描/并发调度/补漏)
│   └── vision_processor.py    # AI 视觉流水线编排
├── src/vision/
│   ├── extractor.py           # EfficientNet-B0 特征提取
│   └── sorter.py              # 匈牙利算法匹配 + 安全重命名
└── src/ui/
    ├── dashboard.py           # Rich 实时仪表盘 + 键盘交互
    └── wizard.py              # 交互式配置向导
```

### ❓ 常见问题

**Q: 运行中可以往目录里丢新文件夹吗？**
A: 可以。系统每分钟自动扫描一次，发现新产品会自动入队。

**Q: 怎么停？**
A: 按一次 `Ctrl+C` 会温和退出（处理完当前任务），连按两次强制退出。

**Q: 报错了看哪里？**
A: 查看同目录下的 `run.log` 文件。

**Q: 会重复扣费吗？**
A: 不会。系统为每个任务生成 SHA256 指纹，已完成的任务即使重启也会跳过。

**Q: AI 对齐需要 GPU 吗？**
A: 推荐有 NVIDIA GPU (CUDA)，没有则自动降级到 CPU，速度较慢但功能正常。

---

## English

### ✨ Features

- **📂 Folder Monitoring** — Drop product folders in and they're automatically queued
- **🤖 AI Visual Alignment** — EfficientNet + Hungarian algorithm to unify image ordering across products
- **🔁 Resumable Pipeline** — SHA256 task fingerprinting prevents duplicate submissions after restart
- **📊 Live Dashboard** — Rich-powered TUI with real-time progress, balance, and log display
- **⚡ Concurrent Generation** — Multi-threaded submit/poll/download for maximum throughput
- **🛡️ Auto Retry** — Network failures retried automatically; consistently failing folders isolated

### 📁 Directory Structure

```
[Working Root]/
├── 场景图 (Scene)/    ← Scene background images (e.g., 01.png, 02.png)
├── ProductA/          ← ProductA white-bg images (e.g., left.jpg, right.jpg)
├── ProductB/          ← ProductB white-bg images
└── ... (more products)
```

### 🚀 Quick Start

#### Prerequisites

- Python 3.10+
- NVIDIA GPU (optional, needed for AI alignment; image generation works without GPU)

#### Installation

```bash
git clone https://github.com/Lijunnan/RunningHub-BatchGenerator.git
cd RunningHub-BatchGenerator

python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/macOS:
source .venv/bin/activate

pip install -e .
```

#### Configuration

```bash
cp config.example.json config.json
```

Edit `config.json` with your RunningHub API Key and WebApp ID:

```json
{
  "api_key": "your_api_key_here",
  "webapp_id": "your_webapp_id_here"
}
```

> Get your API Key from [RunningHub](https://www.runninghub.cn) dashboard.

#### Run

```bash
python RunningHub_BatchGenerator.py
```

An interactive wizard will guide you through directory selection and configuration.

### ⌨️ Runtime Controls

| Key | Action |
|-----|--------|
| `R` | Refresh account balance |
| `↑` / `↓` | Scroll logs |
| `PageUp` / `PageDown` | Fast scroll logs |
| `End` | Jump to latest log |
| `Ctrl+C` (once) | Graceful exit (wait for current tasks) |
| `Ctrl+C` (twice) | Force exit |

### ❓ FAQ

**Q: Can I add new folders while it's running?**
A: Yes. The system scans every minute and picks up new products automatically.

**Q: Will it resubmit completed tasks?**
A: No. Each task gets a SHA256 fingerprint. Completed tasks are skipped even after restart.

**Q: Does AI alignment need a GPU?**
A: Recommended but not required. Falls back to CPU automatically if no NVIDIA GPU is available.

---

## 📄 License

This project is licensed under the [MIT License](LICENSE).

Copyright (c) 2024-2026 Lijunnan
