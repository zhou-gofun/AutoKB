# AutoKB

自动化知识库构建工具 — 基于 LangChain + LangGraph 的三层 AI 自举架构，实现 Markdown 文档（含图片）的增量向量化入库。

## 核心特性

- **三层 AI 自举架构**：无需人工编写规则，自动生成图片描述策略
  - Layer 1：Meta-Prompt AI 分析图片类型，生成专用解析策略
  - Layer 2：多模型并行描述（OpenAI / 通义千问 / DeepSeek）
  - Layer 3：一致性仲裁器，输出最终描述与置信度

- **图片智能处理**：
  - 支持 Markdown `![]()` 和 HTML `<img>` 两种图片格式
  - 图片描述与上下文文本一起向量化
  - 保留图片元数据（URL、置信度、关键数据）

- **增量构建**：基于 Chroma 向量库，支持断点续传和增量添加

- **断点恢复**：Checkpoint 机制，中断后可从上次进度继续

## 安装

```bash
# 克隆项目
git clone https://github.com/zhou-gofun/AutoKB.git
cd AutoKB

# 创建虚拟环境
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# .venv\Scripts\activate   # Windows

# 安装依赖
pip install -e ".[dev]"
```

## 配置

复制 `.env.example` 为 `.env`，填入 API 密钥：

```bash
cp .env.example .env
```

主要配置项：

| 配置项 | 说明 | 示例 |
|--------|------|------|
| `OPENAI_API_KEY` | OpenAI / 兼容接口密钥 | `sk-xxx` |
| `OPENAI_BASE_URL` | OpenAI 兼容接口地址 | `https://api.openai.com/v1` |
| `QWEN_API_KEY` | 通义千问 API 密钥 | `sk-xxx` |
| `DEEPSEEK_API_KEY` | DeepSeek API 密钥 | `sk-xxx` |
| `CHROMA_PERSIST_DIR` | 向量库持久化目录 | `./data/db` |

支持多厂商 LLM 混合配置，Layer 2 可并行调用不同厂商模型。

## 使用

### 命令行 CLI

```bash
# 处理单个 Markdown 文件
python -m autokb.cli ingest data/input/sample.md

# 批量处理目录下所有 Markdown
python -m autokb.cli ingest-dir data/input/

# 查询知识库
python -m autokb.cli query "AI市场规模是多少"

# 查看知识库状态
python -m autokb.cli status

# 清空知识库
python -m autokb.cli clear
```

### 断点恢复

处理大文件时如果中断，下次运行会自动检测并提示恢复：

```
Found incomplete checkpoint from 2026-06-04 10:30:00
  Last node: arbitrate
  L1: 5/10 images, L2 model_a: 3/10, L2 model_b: 3/10, L3: 2/10
Resume from checkpoint? [Y/n]:
```

### 强制重新处理

```bash
# 忽略已有 checkpoint，从头开始
python -m autokb.cli ingest data/input/sample.md --force
```

## 项目结构

```
AutoKB/
├── autokb/
│   ├── ai/                    # 三层 AI 架构
│   │   ├── layer1_strategy.py    # Meta-Prompt 策略生成
│   │   ├── layer2_description.py # 多模型并行描述
│   │   └── layer3_arbitrator.py  # 一致性仲裁
│   ├── parser/                # Markdown 解析
│   │   └── markdown_parser.py    # 图片提取、上下文、增强 Chunk
│   ├── pipeline/              # LangGraph 流程编排
│   │   ├── graph.py              # StateGraph 定义
│   │   ├── nodes.py              # 节点函数
│   │   └── state.py              # PipelineState
│   ├── checkpoint/            # 断点管理
│   │   └ manager.py              # Checkpoint 存取
│   ├── vectorstore/           # 向量库
│   │   └ chroma_store.py         # Chroma 封装
│   ├── models/schemas.py      # Pydantic 数据模型
│   ├── config.py              # 全局配置
│   └ cli.py                   # 命令行入口
├── data/
│   ├── input/                 # 输入 Markdown
│   ├── images/                # 本地图片存储
│   ├── db/                    # Chroma 数据库
│   └ checkpoints/             # 断点数据
├── tests/                     # 单元测试
├── pyproject.toml
└── .env.example
```

## 技术栈

- **LangChain** 0.3.x — 文档加载、文本分割、Embedding
- **LangGraph** 1.x — StateGraph 流程编排，支持 fan-out/fan-in 并行
- **Chroma** — 轻量级向量数据库，支持持久化和增量添加
- **Pydantic** 2.x — 数据模型校验
- **Rich** — CLI 美化输出

## 图片处理流程

```
Markdown 输入
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  解析：提取图片 + 上下文文本                                   │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  Layer 1: Meta-Prompt AI                                     │
│  输入：图片 + OCR上下文                                        │
│  输出：图片类型、领域、专用Prompt、校验规则                      │
└─────────────────────────────────────────────────────────────┘
    │
    ├──────────────┬──────────────┐
    ▼              ▼              ▼
┌─────────┐  ┌─────────┐  ┌─────────┐
│ Model A │  │ Model B │  │ Model C │   ← 并行执行
│ (GPT-4o)│  │ (Qwen)  │  │(DeepSeek)│
└─────────┘  └─────────┘  └─────────┘
    │              │              │
    └──────────────┴──────────────┘
                   │
                   ▼
┌─────────────────────────────────────────────────────────────┐
│  Layer 3: Consensus Arbitrator                                │
│  输入：多模型输出 + 校验规则                                    │
│  输出：最终描述 + 置信度 + 是否需要人工复核                      │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  构建：图片描述插入 Markdown → 生成增强 Chunk                   │
└─────────────────────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────────────────────────────────────────────┐
│  入库：Chunk 向量化 → Chroma                                   │
└─────────────────────────────────────────────────────────────┘
```

## 支持的图片类型

| 类型 | 说明 |
|------|------|
| `data_chart` | 数据图表（柱状图、折线图、饼图等） |
| `flow_diagram` | 流程图、架构图 |
| `table_screenshot` | 表格截图 |
| `schematic` | 示意图、原理图 |
| `photo` | 照片、实景图 |
| `formula_code` | 公式、代码截图 |
| `gel_electrophoresis` | 凝胶电泳（Western Blot） |
| `pathway` | 信号通路、机制图 |
| `microscopy` | 显微镜图像 |
| `other` | 其他类型 |

## 测试

```bash
# 运行所有测试
python -m pytest tests/ -v

# 测试覆盖率
python -m pytest tests/ --cov=autokb
```

## License

MIT