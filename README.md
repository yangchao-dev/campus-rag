# CampusRAG · 校园知识问答系统

> 基于 RAG（Retrieval-Augmented Generation）的高校规章类文本问答系统，支持**条文级引用溯源**、**低置信度拒答**与**可复现的对比评测**。

<p>
  <img alt="Python" src="https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white">
  <img alt="Vue" src="https://img.shields.io/badge/Vue-3.4-4FC08D?logo=vue.js&logoColor=white">
  <img alt="License" src="https://img.shields.io/badge/License-MIT-yellow.svg">
  <img alt="PRs" src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg">
</p>

---

## 目录

- [项目简介](#项目简介)
- [核心特性](#核心特性)
- [系统架构](#系统架构)
- [技术栈](#技术栈)
- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [API 一览](#api-一览)
- [实验与结果](#实验与结果)
- [评测集设计](#评测集设计)
- [工程取舍](#工程取舍)
- [常见问题](#常见问题)
- [Roadmap](#roadmap)
- [许可证与声明](#许可证与声明)

## 项目简介

高校学生日常遇到的绝大多数问题——学籍异动、奖学金评定、违纪处分、宿舍管理、图书馆借阅——答案都写在学校规章文件里，但这些文件分散在几十个 PDF/Word 中，靠关键词搜索很难定位到确切条款；直接问通用大模型又容易得到"编造得很像"的答案。

CampusRAG 针对这一类**条文型知识**做了三件事：

1. **把答案落到条款上**：切分保留章节路径（`section_path`），回答强制携带 `[n]` 引用，点开即可看到原文出处；
2. **不知道就不答**：检索最高分低于阈值时直接拒答，不调用大模型，从源头抑制幻觉；
3. **用数据说话**：内置 4 组对比实验（切分策略 / 检索模式 / 融合权重 / 拒答阈值），一条命令复现全部指标。

当前语料规模 **136 篇 / 约 15.5 万字**，语义切分得到 **681 个片段**（平均 203 字/片），单次问答端到端响应 **2~4.5 秒**（CPU 推理）。

## 核心特性

| 特性 | 说明 |
|---|---|
| 🔍 **混合检索** | 向量语义召回 + BM25 关键词召回，加权融合（α 可调）后 rerank 精排 |
| 📑 **语义切分** | 以文档结构层次为主、句向量相似度为辅，在语义边界处断开，保留章节路径 |
| 🔗 **强制引用溯源** | 答案中的 `[n]` 与 `chat_message_source` 表一一对应，区分"被召回"与"被引用" |
| 🚫 **阈值拒答** | 知识库外问题直接返回兜底话术，实测拒答准确率 **98.8%** |
| 🧪 **可复现评测** | Hit@K / MRR / NDCG / 拒答准确率，四组实验一键跑通 |
| 💬 **完整前端** | Vue 3 单页应用：登录、对话、知识库管理、历史记录 |
| 🪶 **零外部中间件** | SQLite + 纯 numpy 向量库 + 进程内缓存，无需 Docker / MySQL / Redis / Milvus |

## 系统架构

```mermaid
flowchart LR
    U["浏览器<br/>Vue 3 SPA"] -->|"HTTP / JSON"| API["FastAPI<br/>JWT 鉴权"]

    API --> IDX["索引服务"]
    API --> QA["问答服务"]
    API --> HIS["会话 / 反馈"]

    subgraph OFFLINE["离线索引"]
        IDX --> LOAD["文档解析<br/>PDF · DOCX · MD · TXT"]
        LOAD --> SPLIT["语义切分<br/>结构 + 相似度"]
        SPLIT --> EMB["bge-m3 嵌入<br/>1024 维"]
    end

    subgraph ONLINE["在线问答"]
        QA --> HYB["混合检索<br/>向量 + BM25"]
        HYB --> RR["bge-reranker<br/>精排 Top-3"]
        RR --> GATE{"最高分 ≥ 0.72 ?"}
        GATE -->|"否"| REFUSE["拒答兜底"]
        GATE -->|"是"| GEN["DeepSeek 生成<br/>强制 [n] 引用"]
    end

    EMB --> VS[("numpy 向量库")]
    SPLIT --> BM[("BM25 索引")]
    VS --> HYB
    BM --> HYB
    API --> DB[("SQLite<br/>7 张表")]
```

**索引链路**：文档解析 → 语义切分 → bge-m3 向量化 → 写入向量库与 BM25 索引 → 落库记录片段与章节路径。
**问答链路**：问题向量化 → 双路召回 → RRF/加权融合 → rerank → 阈值判定 → 生成/拒答 → 引用回填。

## 技术栈

| 层次 | 选型 |
|---|---|
| 后端框架 | Python 3.13 · FastAPI 0.115 · Uvicorn |
| ORM / 存储 | SQLAlchemy 2.0 · SQLite（WAL 模式） |
| 前端 | Vue 3.4 · Vite 5 · Axios |
| 嵌入模型 | `BAAI/bge-m3`（本地 CPU 推理，1024 维） |
| 重排模型 | `BAAI/bge-reranker-base`（本地 CPU，可关闭自动降级） |
| 生成模型 | DeepSeek `deepseek-v4-flash`（OpenAI 兼容协议） |
| 检索 | 自研 numpy 向量库 · `rank-bm25` · jieba 分词 |
| 认证 | PyJWT · passlib(pbkdf2) |

## 快速开始

### 环境要求

- Python 3.11+（开发环境为 3.13）
- Node.js 18+（仅前端需要）
- 可访问 Hugging Face 与 DeepSeek API 的网络（或使用镜像，见 FAQ）

### 1. 后端

```bash
git clone https://github.com/<your-name>/campus-rag.git
cd campus-rag

python -m venv .venv
# Windows
.venv/Scripts/activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt

cp .env.example .env      # Windows: copy .env.example .env
# 编辑 .env，填入 LLM_API_KEY=sk-xxxx
```

### 2. 初始化数据库与索引

```bash
python scripts/init_db.py          # 建表 + 写入演示账号
python scripts/rebuild_index.py    # 全量索引（首次约 5 分钟，CPU 推理）
```

演示账号（仅本地开发，**部署前请务必修改**）：

| 账号 | 密码 | 角色 |
|---|---|---|
| `admin` | `admin123` | 管理员 |
| `student` | `student123` | 学生 |

### 3. 启动

```bash
uvicorn app.main:app --reload --port 8000
```

- 交互式 API 文档：<http://127.0.0.1:8000/docs>
- 快速自检：`curl http://127.0.0.1:8000/health`

### 4. 前端

```bash
cd frontend
npm install
npm run dev        # 默认 http://127.0.0.1:5173，通过 vite proxy 转发 /api
```

### 5. 最小闭环验证

```bash
python scripts/verify_mvp.py --no-llm   # 只验证检索链路，不消耗 API 额度
python scripts/verify_mvp.py            # 完整链路（检索 + 生成 + 引用）
```

## 项目结构

```text
campus-rag/
├── app/
│   ├── main.py                 # FastAPI 应用装配、静态页与健康检查
│   ├── core/                   # 配置、数据库会话、JWT 安全
│   ├── models/entities.py      # 7 张 ORM 表
│   ├── schemas/models.py       # Pydantic 请求/响应模型
│   ├── api/                    # auth / kb / chat 三组路由
│   ├── services/               # 索引服务、问答服务（业务编排）
│   ├── rag/
│   │   ├── loaders/            # PDF / DOCX / MD / TXT 解析
│   │   ├── splitters/          # 语义切分 + 固定长度切分
│   │   ├── retrievers/         # 嵌入、向量库、BM25、混合检索、rerank
│   │   └── generators/         # DeepSeek 调用、引用解析、拒答
│   └── utils/                  # 日志、文本、安全工具
├── frontend/                   # Vue 3 + Vite 单页应用
├── data/
│   ├── samples/                # 规章语料（136 篇，含人工与脚本生成两部分）
│   └── eval_set*.jsonl         # 评测集（含 gold_text 金标签）
├── docs/                       # 实验报告、端到端验证记录、论文第 6 章素材
├── output/
│   ├── exp/                    # E1–E4 实验原始结果 JSON
│   └── thesis-figures/         # 实验图表
├── scripts/                    # 建库、索引、语料生成、评测、实验编排
├── tests/
├── requirements.txt
├── .env.example
└── LICENSE
```

> `data/` 下的数据库、向量库、上传文件与日志已通过 `.gitignore` 排除，克隆后需自行执行索引脚本重建。

## API 一览

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/auth/register` | 注册 |
| `POST` | `/api/auth/login` | 登录，返回 JWT |
| `GET` | `/api/auth/me` | 当前用户信息 |
| `POST` | `/api/chat/ask` | 提问（返回答案、引用片段、耗时） |
| `GET` | `/api/chat/conversations` | 会话列表 |
| `GET` | `/api/chat/conversations/{id}` | 会话详情与消息 |
| `POST` | `/api/chat/feedback` | 点赞 / 点踩反馈 |
| `GET` | `/api/kb/documents` | 文档列表 |
| `POST` | `/api/kb/index` | 对已有语料重建索引 |
| `POST` | `/api/kb/upload` | 上传文档并入库索引 |
| `DELETE` | `/api/kb/documents/{id}` | 删除文档 |
| `POST` | `/api/kb/retrieve` | 纯检索（不调用 LLM，便于调试） |
| `GET` | `/api/kb/stats` | 知识库统计 |
| `GET` | `/health` | 健康检查 |

## 实验与结果

四组对比实验均由脚本驱动，通过环境变量或参数切换策略，不改动源码：

```bash
python scripts/run_experiments.py --exp e1   # 切分策略
python scripts/run_experiments.py --exp e2   # 检索模式
python scripts/run_experiments.py --exp e3   # 融合权重
python scripts/run_experiments.py --exp e4   # 拒答阈值
python scripts/run_experiments.py --exp all  # 全部（约 40 分钟，含两次全量重索引）
```

### E1 切分策略

| 策略 | 片段数 | 原词查询 Hit@1 | 改写查询 Hit@1 | 3 条上下文长度 |
|---|---|---|---|---|
| 语义切分 | 681 | 0.6333 | 0.6000 | **672 字** |
| 固定长度 | 264 | **0.7067** | **0.7333** | 1830 字 |

> 固定切分的 Hit@K 领先，源于"片段越大越容易包含金标签"的粒度耦合；语义切分用 37% 的上下文成本换来了条文级溯源能力，噪声减少约 63%。

### E2 检索模式

| 模式 | 原词查询 Hit@1 | 改写查询 Hit@1 |
|---|---|---|
| vector_only | 0.6133 | 0.5500 |
| bm25_only | 0.6067 | **0.4000**（显著下降） |
| hybrid | 0.6333 | **0.6000**（跨查询类型最稳） |
| hybrid_rerank | **0.7067** | 0.5667 |

> BM25 对同义改写极其敏感（−20.7 pp），混合检索是唯一在两类查询上都不塌陷的方案；rerank 在原词层面提升 +7.3 pp，改写层面的瓶颈在召回而非排序。

### E3 融合权重

α=0.5 综合最优（两类查询均值 0.6334），α ∈ [0.5, 0.7] 构成平台区，改写查询偏好 0.7。

### E4 拒答阈值

最优平台 [0.5532, 0.8824]，取中点 **0.72**，拒答准确率 **98.8%**。

> 阈值与语料规模强相关：小语料下最优阈值为 0.46，扩到百篇级后必须重新标定。`scripts/calibrate_threshold.py` 可针对自有语料重跑网格搜索。

<p align="center">
  <img src="output/thesis-figures/fig6-2_retrieve_modes.png" width="720" alt="检索模式对比">
</p>

完整分析见 [`docs/实验报告-切分与检索对比.md`](docs/实验报告-切分与检索对比.md) 与 [`docs/论文第6章-实验结果与分析.md`](docs/论文第6章-实验结果与分析.md)，原始数据在 `output/exp/`。

## 评测集设计

评测集全部由语料条款反向生成，并注入 `gold_text` 金标签，分两层：

- **A 层 · 原词查询**：150 题，直接使用条款中的术语提问；另含 10 道越界题用于测拒答；
- **B 层 · 同义改写**：60 题，用口语化、近义表达重述同一问题。

只评测 A 层会得出"BM25 优于向量检索"的错误结论——这是本项目在设计上刻意规避的陷阱。

指标定义：

- **Hit@K**：正确片段出现在前 K 条结果中的比例
- **MRR**：首个正确片段排名倒数的均值
- **引用准确率**：被标注 `cited=1` 的片段确为答案依据的比例
- **拒答准确率**：知识库外问题被正确拒答的比例

## 工程取舍

项目最初的设计包含 MySQL + Redis + Milvus，最终在"单机、无 Docker、课程设计周期内可交付"的约束下降级为：

| 原方案 | 实际方案 | 影响 |
|---|---|---|
| MySQL | SQLite（WAL 模式） | 单机并发写入受限，检索实验不受影响 |
| Redis | 进程内 LRU 缓存 | 重启后缓存失效，可接受 |
| Milvus / Chroma | 自研 numpy 向量库 | 十万级片段以下性能相当；Chroma 在 Windows + Py3.13 下需 MSVC 编译，故默认走 numpy |
| 远程 Embedding API | 本地 bge-m3（CPU） | 首次加载慢，但无网络依赖、无调用成本 |

向量库后端由 `VECTOR_BACKEND` 控制（`auto` / `chroma` / `numpy`），`auto` 会优先尝试 Chroma，导入失败自动降级，两种实现接口完全一致。

## 常见问题

**Q：模型下载卡住或很慢？**

首次运行会把 `bge-m3`（约 4.3 GB）与 `bge-reranker-base`（约 3.2 GB）下载到 `~/.cache/huggingface`。网络受限时设置镜像：

```bash
export HF_ENDPOINT=https://hf-mirror.com     # Windows: set HF_ENDPOINT=...
```

也可以先手动下载模型到本地目录，再把 `EMBEDDING_MODEL` 改为本地路径。若想跳过重排以加快启动，设 `RERANK_ENABLED=false`。

**Q：没有 DeepSeek API Key 能跑吗？**

可以只跑检索链路：`python scripts/verify_mvp.py --no-llm`，或调用 `POST /api/kb/retrieve`。生成环节需要一个 OpenAI 兼容的接口，把 `LLM_BASE_URL` / `LLM_MODEL` 换成任意兼容服务即可。

**Q：为什么不用 LangChain / LlamaIndex？**

课程设计的目标是看清 RAG 每一环的实现细节（切分边界、融合公式、阈值标定），自研链路约 1500 行，便于逐段调试与做消融实验。工程场景下用成熟框架更合适。

**Q：能直接部署到生产吗？**

不建议。演示账号、SQLite、进程内缓存都是为单机演示设计的；上线前至少需要更换 `JWT_SECRET_KEY`、改用正式数据库、加上限流与审计。

## Roadmap

- [ ] 补充 pytest 单元测试与 CI
- [ ] 支持多轮对话的指代消解
- [ ] 引入 BM25 之外的稀疏检索（SPLADE）
- [ ] 提供 Docker Compose 一键部署
- [ ] 前端支持流式输出

## 贡献

欢迎提 Issue 或 PR。提交前请确保：

1. 不提交 `.env` 或任何真实密钥；
2. 新增功能附带相应的测试或用例；
3. 代码风格保持一致（PEP 8，中文注释）。

## 许可证与声明

本项目以 [MIT License](LICENSE) 开源。

- `data/samples/` 中的规章文本为**教学用途的模拟语料**（部分为脚本按主题生成），不代表任何学校的真实规定；引用前请核对原始文件。
- 系统输出由大模型生成，可能存在错误，**不能作为办事依据**，请以学校官方文件为准。
- 项目中的校名、账号等信息仅用于演示。
