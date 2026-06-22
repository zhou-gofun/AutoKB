# AutoKB 维护手册

本文档为 AutoKB 项目的详细维护指南，涵盖系统架构、运维操作、故障排查、扩展开发等内容。

---

## 目录

- [系统架构](#系统架构)
  - [核心架构概述](#核心架构概述)
  - [三层 AI 处理流程](#三层-ai-处理流程)
  - [数据流向](#数据流向)
  - [关键组件说明](#关键组件说明)
- [运维操作](#运维操作)
  - [日常维护任务](#日常维护任务)
  - [知识库管理](#知识库管理)
  - [断点管理](#断点管理)
  - [日志与监控](#日志与监控)
- [配置管理](#配置管理)
  - [环境变量配置](#环境变量配置)
  - [模型配置](#模型配置)
  - [存储路径配置](#存储路径配置)
  - [处理参数调优](#处理参数调优)
- [故障排查](#故障排查)
  - [常见问题](#常见问题)
  - [错误诊断流程](#错误诊断流程)
  - [恢复策略](#恢复策略)
- [性能优化](#性能优化)
  - [并行处理优化](#并行处理优化)
  - [向量库优化](#向量库优化)
  - [API 调用优化](#api-调用优化)
- [扩展开发](#扩展开发)
  - [添加新的图片类型](#添加新的图片类型)
  - [集成新的 LLM 提供商](#集成新的-llm-提供商)
  - [自定义处理节点](#自定义处理节点)
- [安全与备份](#安全与备份)
  - [API 密钥管理](#api-密钥管理)
  - [数据备份策略](#数据备份策略)
  - [安全最佳实践](#安全最佳实践)
- [API 参考](#api-参考)
- [版本升级指南](#版本升级指南)

---

## 系统架构

### 核心架构概述

AutoKB 是一个基于 LangGraph 的知识库自动化构建工具，采用三层 AI 自举架构处理包含图片的 Markdown 文档。

```
┌─────────────────────────────────────────────────────────────────────┐
│                         AutoKB 系统架构                              │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────────────────┐ │
│  │   CLI 入口   │───▶│  Pipeline   │───▶│   LangGraph StateGraph  │ │
│  │  (cli.py)   │    │  (graph.py) │    │     流程编排引擎         │ │
│  └─────────────┘    └─────────────┘    └─────────────────────────┘ │
│                                                 │                   │
│                                                 ▼                   │
│  ┌─────────────────────────────────────────────────────────────┐  │
│  │                    三层 AI 处理流水线                         │  │
│  │  ┌──────────┐   ┌──────────────┐   ┌──────────────────────┐  │  │
│  │  │ Layer 1  │──▶│   Layer 2    │──▶│       Layer 3        │  │  │
│  │  │ 策略生成  │   │ 多模型并行   │   │     一致性仲裁       │  │  │
│  │  └──────────┘   └──────────────┘   └──────────────────────┘  │  │
│  └─────────────────────────────────────────────────────────────┘  │
│                                                 │                   │
│                                                 ▼                   │
│  ┌─────────────┐    ┌─────────────┐    ┌─────────────────────────┐ │
│  │  ChromaDB   │◀───│   Chunker   │◀───│   Enhanced Markdown     │ │
│  │  向量存储   │    │  文本分割   │    │     增强文档构建        │ │
│  └─────────────┘    └─────────────┘    └─────────────────────────┘ │
│                                                                     │
└─────────────────────────────────────────────────────────────────────┘
```

### 三层 AI 处理流程

#### Layer 1: Meta-Prompt 策略生成

**文件**: `autokb/ai/layer1_strategy.py`

**功能**:
- 分析图片类型（数据图表、流程图、表格截图等 11 种类型）
- 判断所属领域（生物学、医学、化学、经济学等）
- 生成专用解析 Prompt
- 定义校验规则

**输入**: 图片 + OCR 上下文文本
**输出**: `ParseStrategy` 对象

```python
# ParseStrategy 结构
class ParseStrategy(BaseModel):
    image_type: ImageType          # 图片类型枚举
    type_reasoning: str            # 类型判断理由
    domain_hint: str               # 领域提示
    description_strategy: DescriptionStrategy  # 描述策略
    validation_rules: list[str]    # 校验规则
    confidence: Confidence         # 置信度
    custom_prompt: str             # 生成给 Layer 2 的专用 Prompt
```

**支持的图片类型**:

| 类型 | 枚举值 | 说明 |
|------|--------|------|
| 数据图表 | `data_chart` | 柱状图、折线图、饼图等 |
| 流程图 | `flow_diagram` | 架构图、流程图 |
| 表格截图 | `table_screenshot` | 表格截图 |
| 示意图 | `schematic` | 原理图、示意图 |
| 照片 | `photo` | 照片、实景图 |
| 公式代码 | `formula_code` | 公式、代码截图 |
| UI 截图 | `ui_screenshot` | 界面截图 |
| 凝胶电泳 | `gel_electrophoresis` | Western Blot 等 |
| 信号通路 | `pathway` | 机制图、通路图 |
| 显微镜 | `microscopy` | 显微镜图像 |
| 其他 | `other` | 未分类类型 |

#### Layer 2: 多模型并行描述

**文件**: `autokb/ai/layer2_description.py`

**功能**:
- 使用多个 LLM 模型并行生成图片描述
- 支持 OpenAI、通义千问、DeepSeek 三大厂商
- 基于Layer 1 的 custom_prompt 生成结构化描述

**输入**: 图片 + `ParseStrategy`
**输出**: `dict[str, ImageDescription]` (模型名 -> 描述)

```python
# ImageDescription 结构
class ImageDescription(BaseModel):
    description: str               # 主要描述
    key_data: list[str]            # 提取的关键数据
    labels: list[str]              # 图片中的标签文字
    summary: str                   # 一句话概括
    uncertain_items: list[str]     # 不确定项
    raw_response: str              # 原始响应
```

**并行执行**:
- 使用 `concurrent.futures.ThreadPoolExecutor` 实现并行
- 默认并行数由 `PARALLEL_MODELS` 配置（建议 2-3）
- 每个模型独立调用，失败不影响其他模型

#### Layer 3: 一致性仲裁

**文件**: `autokb/ai/layer3_arbitrator.py`

**功能**:
- 比较多模型输出，找出一致点和矛盾点
- 输出最终确认的描述版本
- 计算置信度并判断是否需要人工复核

**输入**: `ParseStrategy` + 多模型 `ImageDescription`
**输出**: `ArbitrationResult`

```python
# ArbitrationResult 结构
class ArbitrationResult(BaseModel):
    consensus_analysis: ConsensusAnalysis  # 一致性分析
    final_description: str                # 最终描述
    confidence: float                     # 置信度 0-1
    needs_human_review: bool              # 是否需要人工复核
    review_reason: str | None             # 需要复核的原因
    key_data: list[str]                   # 最终关键数据
```

### 数据流向

```
Markdown 文件
     │
     ▼
┌─────────────────────┐
│ node_load_markdown  │ 加载文件内容
└─────────────────────┘
     │
     ▼
┌─────────────────────┐
│ node_parse_markdown │ 提取图片+上下文
└─────────────────────┘
     │
     ▼ (无图片则结束)
┌─────────────────────┐
│ generate_strategies │ Layer 1: 逐图生成策略
└─────────────────────┘
     │
     ├────────────────────┐
     ▼                    ▼
┌─────────────────┐ ┌─────────────────┐
│ describe_model_a│ │ describe_model_b│  Layer 2: 并行执行
└─────────────────┘ └─────────────────┘
     │                    │
     └────────┬───────────┘
              ▼
┌─────────────────────┐
│ node_arbitrate      │ Layer 3: 仲裁合并
└─────────────────────┘
     │
     ▼
┌─────────────────────┐
│ node_build_chunks   │ 构建增强Markdown + 分块
└─────────────────────┘
     │
     ▼
┌─────────────────────┐
│ node_index_to_store │ 向量化入库
└─────────────────────┘
```

### 关键组件说明

#### Pipeline 状态管理

**文件**: `autokb/pipeline/state.py`

`PipelineState` 是 LangGraph 的状态定义，包含整个处理流程的所有数据：

```python
class PipelineState(TypedDict):
    markdown_path: str              # 源文件路径
    raw_markdown: str                # 原始 Markdown 内容
    images: list[ImageInfo]          # 提取的图片列表
    strategies: dict                 # image_id -> ParseStrategy
    descriptions: dict               # image_id -> {model_name: ImageDescription}
    arbitration_results: dict        # image_id -> ArbitrationResult
    enhanced_markdown: str           # 增强后的 Markdown
    chunks: list[dict]               # 文档分块
    processed_images: list[str]      # 已处理图片 ID
    failed_images: list[str]         # 失败图片 ID
    needs_review_images: list[str]   # 需人工复核图片 ID
    errors: list[str]                # 错误信息
```

#### Checkpoint 断点机制

**文件**: `autokb/checkpoint/manager.py`

**功能**:
- 每个 Node 完成后保存状态快照
- 支持中断后从任意节点恢复
- 自动检测未完成的处理任务

**Checkpoint 数据结构**:

```python
class CheckpointData(BaseModel):
    version: int                    # 格式版本
    checkpoint_id: str              # 唯一标识 (cp_xxxxx)
    status: str                     # in_progress | completed
    source_file: str                # 源文件路径
    source_file_hash: str           # 文件 MD5
    created_at: str                 # 创建时间
    updated_at: str                 # 更新时间
    pipeline_state: dict            # 完整 Pipeline 状态
    progress: ProgressInfo          # 进度元信息
```

**断点文件位置**: `./data/checkpoints/cp_xxxxx.json`

#### 向量存储

**文件**: `autokb/vectorstore/chroma_store.py`

**功能**:
- Chroma 向量数据库封装
- 支持增量添加文档
- 相似度检索

**关键方法**:

| 方法 | 功能 |
|------|------|
| `add_chunks(chunks)` | 添加文档块 |
| `query(text, k)` | 相似度检索 |
| `get_all_sources()` | 获取所有源文件 |
| `delete_by_source(source)` | 删除指定源的所有文档 |
| `get_collection_count()` | 获取文档总数 |

---

## 运维操作

### 日常维护任务

#### 每日检查

```bash
# 1. 检查知识库状态
python -m autokb.cli status -v

# 2. 检查是否有中断的任务
python -m autokb.cli resume --list

# 3. 检查向量库大小
du -sh ./data/db/
```

#### 每周维护

```bash
# 1. 清理过期的已完成 checkpoint（7天前）
# 注意：当前版本需手动清理或通过代码调用 cleanup()
find ./data/checkpoints -name "*.json" -mtime +7 -delete

# 2. 检查低置信度图片数量
python -c "
from autokb.vectorstore.chroma_store import ChromaStore
store = ChromaStore()
# 查询需要人工复核的图片
results = store.query('图片描述 低置信度 需要复核', k=50)
print(f'Found {len(results)} potential review items')
"

# 3. 数据库健康检查
python -c "
from autokb.vectorstore.chroma_store import ChromaStore
store = ChromaStore()
count = store.get_collection_count()
sources = store.get_all_sources()
print(f'Total documents: {count}')
print(f'Source files: {len(sources)}')
for s in sources[:10]:
    print(f'  - {s}')
"
```

### 知识库管理

#### 添加新文档

```bash
# 单个文件
python -m autokb.cli ingest data/input/new_doc.md

# 批量添加目录
python -m autokb.cli ingest-dir data/input/

# 强制重新处理（忽略已有 checkpoint）
python -m autokb.cli ingest data/input/doc.md --force
```

#### 查询知识库

```bash
# 基本查询
python -m autokb.cli query "AI市场规模是多少"

# 指定返回结果数
python -m autokb.cli query "机器学习算法" -k 10
```

#### 清理知识库

```bash
# 查看状态
python -m autokb.cli status -v

# 删除特定源文件的数据
python -m autokb.cli clear --source data/input/old_doc.md

# 清空整个知识库（交互式确认）
python -m autokb.cli clear

# 跳过确认直接清空
python -m autokb.cli clear -y
```

### 断点管理

#### 查看断点列表

```bash
python -m autokb.cli resume --list
```

输出示例：
```
┌─────────────────┬──────────────────┬──────────────┬─────────────┬─────────────────┬─────────────────────┐
│ ID              │ Source           │ Status       │ Last Node   │ Progress (L1/L3)│ Updated             │
├─────────────────┼──────────────────┼──────────────┼─────────────┼─────────────────┼─────────────────────┤
│ cp_a75f0f202c84 │ sample.md        │ in_progress  │ arbitrate   │ 5/10 | 3/10     │ 2026-06-04 10:30:00 │
└─────────────────┴──────────────────┴──────────────┴─────────────┴─────────────────┴─────────────────────┘
```

#### 从断点恢复

```bash
# 使用 checkpoint ID
python -m autokb.cli resume cp_a75f0f202c84

# 使用源文件路径
python -m autokb.cli resume data/input/sample.md

# 强制恢复（即使源文件已修改）
python -m autokb.cli resume cp_a75f0f202c84 --force
```

#### 清理断点

```bash
# 手动删除特定 checkpoint
rm ./data/checkpoints/cp_xxxxx.json

# 清理所有已完成的 checkpoint
python -c "
from autokb.checkpoint.manager import CheckpointManager
manager = CheckpointManager()
deleted = manager.cleanup(max_age_days=0)  # 清理所有已完成的
print(f'Deleted {deleted} checkpoints')
"
```

### 日志与监控

#### 日志文件

- **处理日志**: `ingest.log` - 记录处理过程中的详细信息
- **Checkpoint 日志**: 每个 checkpoint 文件包含完整的状态快照

#### 查看实时日志

```bash
# 监控处理过程
tail -f ingest.log

# 搜索错误
grep -i "error\|exception\|failed" ingest.log

# 统计处理结果
grep "Processing complete" ingest.log | wc -l
```

#### 关键监控指标

| 指标 | 说明 | 获取方式 |
|------|------|----------|
| 文档总数 | 向量库中的文档数量 | `store.get_collection_count()` |
| 图片处理成功率 | 成功处理图片数 / 总图片数 | checkpoint progress |
| 低置信度图片比例 | 需人工复核图片比例 | `needs_review_images` |
| API 调用延迟 | Layer 1/2/3 的响应时间 | 日志分析 |
| 向量库大小 | 磁盘占用 | `du -sh ./data/db/` |

---

## 配置管理

### 环境变量配置

配置文件: `.env`（从 `.env.example` 复制）

#### LLM Provider 配置

```bash
# = 主模型配置（用于 Layer 1 和 Layer 3）=
OPENAI_API_KEY=sk-xxx                    # API 密钥
OPENAI_BASE_URL=https://api.openai.com/v1  # API 地址
OPENAI_MODEL=gpt-4o                      # 模型名称

# = 通义千问配置（Layer 2 并行模型）=
QWEN_API_KEY=sk-xxx
QWEN_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_MODEL=qwen-vl-max

# = DeepSeek 配置（Layer 2 并行模型）=
DEEPSEEK_API_KEY=sk-xxx
DEEPSEEK_BASE_URL=https://api.deepseek.com/v1
DEEPSEEK_MODEL=deepseek-chat
```

**使用第三方 OpenAI 兼容接口**:

```bash
# 例如使用 Azure OpenAI
OPENAI_API_KEY=xxx
OPENAI_BASE_URL=https://your-resource.openai.azure.com/openai/deployments/gpt-4o
OPENAI_MODEL=gpt-4o

# 或使用本地模型（如 Ollama）
OPENAI_API_KEY=ollama
OPENAI_BASE_URL=http://localhost:11434/v1
OPENAI_MODEL=llava
```

### 模型配置

#### Embedding 配置

```bash
# 使用 OpenAI Embedding（默认）
EMBEDDING_PROVIDER=openai

# 使用本地 HuggingFace 模型（无需 API 费用）
EMBEDDING_PROVIDER=huggingface
HUGGINGFACE_EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
```

#### 模型选择建议

| 场景 | 推荐配置 |
|------|----------|
| 生产环境（高准确度） | OpenAI GPT-4o + 通义千问 VL + DeepSeek |
| 成本优化 | DeepSeek 作为主模型，Layer 2 单模型 |
| 本地部署 | Ollama + HuggingFace Embedding |
| 中文文档 | 通义千问 VL 作为主模型 |

### 存储路径配置

```bash
# 向量库持久化目录
CHROMA_PERSIST_DIR=./data/db
CHROMA_COLLECTION_NAME=autokb_knowledge

# 输入文件目录
INPUT_DIR=./data/input
IMAGES_DIR=./data/images

# Checkpoint 目录（自动创建）
# 默认: ./data/checkpoints
```

### 处理参数调优

```bash
# 图片上下文窗口（字符数）
IMAGE_CONTEXT_WINDOW=500

# 文本分块参数
CHUNK_SIZE=1000        # 块大小
CHUNK_OVERLAP=200      # 重叠大小

# Layer 2 并行模型数量
PARALLEL_MODELS=2      # 建议 2-3，过多会增加 API 成本
```

**参数调优建议**:

| 参数 | 小文档 | 大文档 | 长文专业文档 |
|------|--------|--------|--------------|
| CHUNK_SIZE | 500-800 | 1000-1500 | 800-1000 |
| CHUNK_OVERLAP | 100-150 | 200-300 | 150-200 |
| IMAGE_CONTEXT_WINDOW | 300 | 500-800 | 500-1000 |
| PARALLEL_MODELS | 2 | 2 | 3 |

---

## 故障排查

### 常见问题

#### 1. API 调用失败

**症状**: `Error: API key not found` 或 `Connection error`

**排查步骤**:
```bash
# 1. 检查 .env 文件
cat .env | grep API_KEY

# 2. 验证 API 连接
curl -H "Authorization: Bearer $OPENAI_API_KEY" \
     https://api.openai.com/v1/models

# 3. 检查配置是否加载
python -c "
from autokb.config import settings
print(f'OpenAI Key: {settings.openai_api_key[:10]}...')
print(f'Base URL: {settings.openai_base_url}')
"
```

**解决方案**:
- 确保 `.env` 文件在项目根目录
- 检查 API 密钥有效性
- 确认 BASE_URL 格式正确（需包含 `/v1`）

#### 2. 图片处理失败

**症状**: `Failed images: [img_xxx]`

**排查步骤**:
```bash
# 查看 checkpoint 了解失败详情
cat ./data/checkpoints/cp_xxx.json | python -m json.tool

# 检查图片文件是否存在
ls -la ./data/images/
```

**常见原因**:
- 图片 URL 无法访问
- 本地图片路径错误
- 图片格式不支持（支持 PNG/JPG/JPEG/GIF/WebP）
- API 不支持该图片格式

**解决方案**:
- 下载远程图片到本地 `./data/images/`
- 更新 Markdown 中的图片路径
- 使用 `--force` 重新处理

#### 3. 向量库损坏

**症状**: `Collection not found` 或查询返回空

**排查步骤**:
```bash
# 检查向量库目录
ls -la ./data/db/

# 尝试重新连接
python -c "
from autokb.vectorstore.chroma_store import ChromaStore
store = ChromaStore()
print(f'Count: {store.get_collection_count()}')
"
```

**解决方案**:
```bash
# 备份后重建
mv ./data/db ./data/db_backup
python -m autokb.cli ingest-dir data/input/ --force
```

#### 4. Checkpoint 恢复失败

**症状**: `Source file has changed since checkpoint`

**原因**: Markdown 源文件在创建 checkpoint 后被修改

**解决方案**:
```bash
# 方案 1: 确认文件内容正确后强制恢复
python -m autokb.cli resume cp_xxx --force

# 方案 2: 删除旧 checkpoint 重新处理
rm ./data/checkpoints/cp_xxx.json
python -m autokb.cli ingest data/input/doc.md
```

#### 5. 内存不足

**症状**: 处理大文件时崩溃

**解决方案**:
```bash
# 减小分块大小
CHUNK_SIZE=500
CHUNK_OVERLAP=100

# 减少并行模型数
PARALLEL_MODELS=1
```

### 错误诊断流程

```
错误发生
    │
    ▼
检查日志文件 (ingest.log)
    │
    ├── API 错误 ──────────────────── 检查 API 密钥/配额
    │
    ├── 文件错误 ──────────────────── 检查文件路径/权限
    │
    ├── 图片错误 ──────────────────── 检查图片 URL/格式
    │
    └── 未知错误 ──────────────────── 查看 checkpoint 状态
                                         │
                                         ▼
                                    搜索 GitHub Issues
                                         │
                                         ▼
                                    提交新 Issue
```

### 恢复策略

#### 从中断恢复

```bash
# 1. 检查断点状态
python -m autokb.cli resume --list

# 2. 恢复处理
python -m autokb.cli resume cp_xxx

# 3. 如果恢复失败，重新开始
python -m autokb.cli ingest data/input/doc.md --force
```

#### 数据恢复

```bash
# 向量库恢复（如果有备份）
cp -r ./data/db_backup ./data/db

# 或从源文件重新构建
python -m autokb.cli clear -y
python -m autokb.cli ingest-dir data/input/
```

---

## 性能优化

### 并行处理优化

#### Layer 2 并行度

```python
# 在 .env 中调整
PARALLEL_MODELS=3  # 最大并行模型数

# 注意：每个模型都会产生 API 调用费用
# 建议：2-3 个模型平衡准确度和成本
```

#### 批量处理优化

```python
# 批量处理时使用后台运行
nohup python -m autokb.cli ingest-dir data/input/ > process.log 2>&1 &

# 或使用 screen/tmux
screen -S autokb
python -m autokb.cli ingest-dir data/input/
# Ctrl+A+D 分离会话
```

### 向量库优化

#### 索引优化

Chroma 默认使用 HNSW 索引，适合中小规模数据。

对于大规模数据（>100万文档），考虑：
- 分多个 Collection
- 使用专业向量数据库（Milvus、Weaviate）
- 定期重建索引

#### 查询优化

```python
# 减少返回结果数
python -m autokb.cli query "问题" -k 3  # 默认 k=5

# 在代码中使用过滤
results = store.query(
    "问题",
    k=10,
    # 未来版本支持 metadata 过滤
)
```

### API 调用优化

#### 减少调用次数

```python
# 方案 1: 降低图片分辨率（在 layer2_description.py）
# 添加图片压缩逻辑

# 方案 2: 缓存策略结果（如果图片 URL 相同）
# 在 layer1_strategy.py 添加缓存
```

#### 使用缓存 Embedding

```bash
# 使用本地 Embedding 模型避免 API 调用
EMBEDDING_PROVIDER=huggingface
```

---

## 扩展开发

### 添加新的图片类型

**步骤 1**: 修改 `autokb/models/schemas.py`

```python
class ImageType(str, Enum):
    # 现有类型...
    MEDICAL_IMAGING = "medical_imaging"  # 新增：医学影像
    SATELLITE = "satellite"              # 新增：卫星图像
```

**步骤 2**: 更新 `autokb/ai/layer1_strategy.py` 的 Prompt

```python
META_USER_PROMPT = """...
1. 判断图片类型（支持：data_chart/flow_diagram/.../medical_imaging/satellite/other）
..."""
```

### 集成新的 LLM 提供商

**步骤 1**: 在 `autokb/config.py` 添加配置项

```python
class Settings(BaseSettings):
    # 现有配置...
    
    # 新增 Claude 配置
    claude_api_key: str = ""
    claude_base_url: str = "https://api.anthropic.com/v1"
    claude_model: str = "claude-3-opus-20240229"
```

**步骤 2**: 在 `autokb/ai/layer2_description.py` 添加模型

```python
class DescriptionGenerator:
    def __init__(self) -> None:
        # 现有模型...
        
        # 新增 Claude
        if settings.claude_api_key:
            self._models["claude"] = {
                "client": ChatAnthropic(
                    api_key=settings.claude_api_key,
                    model=settings.claude_model,
                ),
                "name": "claude",
            }
```

### 自定义处理节点

**步骤 1**: 创建新节点函数

```python
# autokb/pipeline/custom_nodes.py
def node_custom_validation(state: PipelineState) -> dict:
    """自定义验证节点"""
    arbitration_results = state.get("arbitration_results", {})
    
    # 自定义验证逻辑
    validated = {}
    for img_id, result in arbitration_results.items():
        if result.confidence > 0.5:
            validated[img_id] = result
    
    return {"arbitration_results": validated}
```

**步骤 2**: 添加到 Pipeline

```python
# autokb/pipeline/graph.py
def build_graph() -> StateGraph:
    # ...
    builder.add_node("custom_validation", node_custom_validation)
    builder.add_edge("arbitrate", "custom_validation")
    builder.add_edge("custom_validation", "build_chunks")
    # ...
```

---

## 安全与备份

### API 密钥管理

**最佳实践**:

1. **不要提交 `.env` 文件**
   ```bash
   # .gitignore 中包含
   .env
   *.env
   ```

2. **使用环境变量注入**
   ```bash
   # 生产环境
   export OPENAI_API_KEY="sk-xxx"
   python -m autokb.cli ingest input.md
   ```

3. **密钥轮换**
   - 定期更新 API 密钥
   - 使用不同密钥用于不同环境

### 数据备份策略

#### 备份脚本

```bash
#!/bin/bash
# backup_autokb.sh

DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="./backups/autokb_$DATE"

mkdir -p $BACKUP_DIR

# 备份向量库
cp -r ./data/db $BACKUP_DIR/

# 备份 checkpoints
cp -r ./data/checkpoints $BACKUP_DIR/

# 备份配置（不含密钥）
cat .env | grep -v "API_KEY" > $BACKUP_DIR/.env.template

# 压缩
tar -czf $BACKUP_DIR.tar.gz $BACKUP_DIR
rm -rf $BACKUP_DIR

echo "Backup created: $BACKUP_DIR.tar.gz"
```

#### 定期备份

```bash
# 添加到 crontab
0 2 * * * /path/to/backup_autokb.sh >> /var/log/autokb_backup.log 2>&1
```

### 安全最佳实践

1. **访问控制**
   - 限制 `.env` 文件权限: `chmod 600 .env`
   - 使用专用 API 密钥，而非个人密钥

2. **网络安全**
   - API 调用使用 HTTPS
   - 考虑使用代理或 VPN

3. **数据安全**
   - 敏感文档单独存储
   - 定期清理低置信度结果

---

## API 参考

### CLI 命令

| 命令 | 说明 | 参数 |
|------|------|------|
| `ingest <file>` | 处理单个 Markdown 文件 | `--force`: 忽略 checkpoint |
| `ingest-dir <dir>` | 批量处理目录 | `--force`: 重新处理已索引文件 |
| `query <question>` | 查询知识库 | `-k N`: 返回结果数 |
| `status` | 显示知识库状态 | `-v`: 详细信息 |
| `clear` | 清空知识库 | `--source FILE`: 删除指定源 |
| `resume [target]` | 从断点恢复 | `--list`: 列出断点；`--force`: 强制恢复 |

### Python API

#### 基本使用

```python
from autokb.pipeline.graph import run_pipeline
from autokb.vectorstore.chroma_store import ChromaStore

# 处理文档
result = run_pipeline("data/input/doc.md")

# 查询
store = ChromaStore()
results = store.query("查询内容", k=5)
```

#### 使用 Checkpoint

```python
from autokb.checkpoint.manager import CheckpointManager, compute_checkpoint_id

manager = CheckpointManager()

# 查找现有 checkpoint
checkpoint = manager.find_for_file("data/input/doc.md")

if checkpoint:
    # 恢复处理
    result = run_pipeline(
        "data/input/doc.md",
        checkpoint_manager=manager,
        initial_state=checkpoint.pipeline_state,
    )
else:
    # 全新处理
    result = run_pipeline(
        "data/input/doc.md",
        checkpoint_manager=manager,
    )
```

#### 自定义处理

```python
from autokb.parser.markdown_parser import extract_images, split_to_chunks
from autokb.ai.layer1_strategy import StrategyGenerator

# 提取图片
markdown = open("doc.md").read()
images = extract_images(markdown)

# 生成策略
generator = StrategyGenerator()
for img in images[:1]:
    strategy = generator.generate(
        img.local_path or img.url,
        f"{img.context_before}\n{img.context_after}"
    )
    print(f"Type: {strategy.image_type}")
    print(f"Prompt: {strategy.custom_prompt[:100]}...")
```

---

## 版本升级指南

### 从 v0.1.0 升级

#### 检查版本兼容性

```bash
# 查看 checkpoint 版本
python -c "
import json
import glob
for f in glob.glob('./data/checkpoints/cp_*.json')[:1]:
    data = json.load(open(f))
    print(f'Checkpoint version: {data.get(\"version\", 1)}')
"
```

#### 升级步骤

```bash
# 1. 备份数据
cp -r ./data ./data_backup

# 2. 拉取最新代码
git pull origin main

# 3. 更新依赖
pip install -e ".[dev]"

# 4. 检查配置变更
diff .env.example .env

# 5. 运行测试
python -m pytest tests/ -v
```

#### 处理不兼容变更

如果 checkpoint 版本不兼容：

```bash
# 清理旧 checkpoint
rm ./data/checkpoints/*.json

# 重新处理文档
python -m autokb.cli ingest-dir data/input/ --force
```

---

## 附录

### 支持的图片格式

| 格式 | 扩展名 | MIME 类型 |
|------|--------|-----------|
| PNG | `.png` | image/png |
| JPEG | `.jpg`, `.jpeg` | image/jpeg |
| GIF | `.gif` | image/gif |
| WebP | `.webp` | image/webp |

### 常用命令速查

```bash
# 快速查询
python -m autokb.cli query "问题" -k 3

# 查看状态
python -m autokb.cli status -v

# 恢复处理
python -m autokb.cli resume --list

# 强制重新处理
python -m autokb.cli ingest doc.md --force

# 清理特定源
python -m autokb.cli clear --source path/to/file.md
```

### 项目仓库

- **GitHub**: https://github.com/zhou-gofun/AutoKB
- **Issues**: https://github.com/zhou-gofun/AutoKB/issues

---

*文档版本: 1.0.0 | 最后更新: 2026-06-22*
