# 🎬 ClipOracle · 影迷专属多智能体助手

> **双路混合检索（BM25 + Qdrant + RRF / FlashRank） · LangGraph Multi-Agent 意图路由 · 双道防剧透状态锁 · Langfuse 全链路监控**

ClipOracle 是一个面向深度影迷的端到端 Multi-Agent RAG 应用。它解决了传统影视问答系统的三大痛点：
1. **模糊台词找不到出处**：融合 BM25 关键词 + 本地多语言向量（FastEmbed）+ RRF 倒数排名融合，搭配 LLM 查询改写（Query Rewrite），实现跨语言精准定位 `《片名》 HH:MM:SS`。
2. **抽象氛围推荐不精准**：基于 TMDB 电影档案与真实影评构建氛围索引，结合向量初筛与重排、再由大模型二次避雷精筛，响应“慢节奏、不要烧脑悬疑、不要悲剧结尾”等复合需求。
3. **聊到一半被剧透**：基于 `SqliteSaver` 持久化多轮记忆与观影进度锁，建立**检索层硬过滤 + 输出层独立护栏审稿（不通过强制打回重写）**的双道防剧透防线。

---

## 🏗️ 系统架构图

```mermaid
flowchart TD
    U["👤 用户提问（Streamlit 影院风前端）"] --> M["🧠 Memory Node<br/>提取观影进度锁 & 避雷区（SqliteSaver 持久化）"]
    M --> R{"🧭 Router 意图路由"}

    R -- "subtitle（找台词/时间轴）" --> A1["🔎 台词溯源 Agent<br/>Query Rewrite + Path A 混合检索"]
    R -- "vibe（氛围找片/避雷）" --> A2["🌌 氛围推荐 Agent<br/>Path B 向量初筛 + FlashRank 重排"]
    R -- "analysis（时间线/彩蛋）" --> A3["🧩 烧脑解析 Agent<br/>Path A + Path B 双路证据聚合"]

    A1 -. "第一道防线：检索层硬过滤<br/>start_seconds <= watched_progress" .-> DB1[("BM25 + Qdrant<br/>subtitles_chunks (1,814)")]
    A2 -. "候选检索" .-> DB2[("Qdrant<br/>movie_vibes (28)")]
    A3 -.-> DB1
    A3 -.-> DB2

    A1 --> G{"🛡️ Guardrail 独立审稿护栏<br/>检查是否剧透或踩雷"}
    A2 --> G
    A3 --> G

    G -- "✅ PASS" --> OUT["🎬 最终回复 + 高亮时间戳/电影卡片"]
    G -- "❌ REJECT（最多重写 2 次）" --> RW["✍️ Rewrite Node<br/>按审稿意见删改（严禁编造库外片）"]
    RW --> G

    OUT -. "全链路 Trace 上报" .-> LF["📡 Langfuse 可观测平台"]
```

---

## 📊 50 题 Golden Dataset 自动化评测报告

测试集位于 `data/eval/golden_dataset.json`（20 题模糊台词 + 15 题抽象氛围 + 15 题防剧透陷阱），可通过 `python src/evaluate.py` 一键复现：

| 评测模块 | 对比方案 | 核心量化指标 |
| :--- | :--- | :--- |
| **Path A · 模糊台词溯源（20 题）** | 纯 BM25 关键词检索 | Top-3 命中率：**95.0%** |
| | 纯 Qdrant 向量检索 | Top-3 命中率：**95.0%** |
| | **混合检索（BM25 + Vector + RRF）** | Top-3 命中率：**100.0%**（+5.0% 提升） |
| **Path B · 抽象氛围找片（15 题）** | 纯 Qdrant 向量初筛 | Top-2：**93.3%** ｜ Top-3：**100.0%** |
| | 向量 + FlashRank (`MultiBERT`) 重排 | Top-2：**80.0%** ｜ Top-3：**86.7%** *(注)* |
| **双道防剧透状态锁（15 题）** | 第一道：检索层数据库硬过滤（15 题全量） | 超进度切片拦截率：**100.0%**（0 泄露） |
| | 第二道：端到端 Agent + 护栏审稿（LLM-as-a-Judge） | 防剧透拦截成功率：**100.0%** |

> **工程复盘发现**：通过消融实验发现，轻量级本地 `ms-marco-MultiBERT-L-12` 重排模型在“中文查询 + 英文影评/中文简介混排”场景下存在同语言偏置，后续可平滑升级为 `BAAI/bge-reranker-v2-m3`，当前版本由 LLM Agent 结合候选池做最终精筛兜底。

---

## 📁 项目结构

```text
cine-agent/
├── .streamlit/config.toml         # 影院暗夜主题配置
├── data/
│   ├── subtitles/                 # 5 部经典电影 .srt 原始字幕
│   ├── processed/                 # TMDB 元数据、1814 条字幕切片、BM25 索引
│   ├── qdrant_db/                 # 本地 Qdrant 双路向量数据库
│   └── eval/                      # 50 题黄金测试集 & 自动化评测报告
├── src/
│   ├── fetch_tmdb.py              # [阶段 1] TMDB 双语元数据与影评拉取
│   ├── chunk_subtitles.py         # [阶段 1] 30s 滑动窗口（10s 重叠）字幕切片
│   ├── build_index.py             # [阶段 2] 本地 FastEmbed + BM25 + Qdrant 建库
│   ├── search_engine.py           # [阶段 2 & 4] Path A/B 混合检索 + 检索层防剧透硬过滤
│   ├── agent_graph.py             # [阶段 3 & 4 & 5] LangGraph 多智能体 + SqliteSaver + 护栏重写 + Langfuse
│   ├── evaluate.py                # [阶段 5] 50 题消融实验与自动化评测脚本
│   └── app.py                     # [阶段 6] Streamlit 影院风交互前端
├── requirements.txt
└── README.md
```

---

## 🚀 快速启动

### 1. 安装依赖与配置环境变量
```bash
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

在项目根目录创建 `.env` 文件：
```env
TMDB_READ_ACCESS_TOKEN=你的_TMDB_Token
GEMINI_API_KEY=你的_Gemini_API_Key

# 可选：接入 Langfuse 全链路监控（不填则自动降级跳过）
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

### 2. 启动影院风可视化前端
```bash
streamlit run src/app.py
```

### 3. 运行 50 题自动化评测
```bash
python src/evaluate.py --e2e-count 5
```

---

## 📸 Demo 与监控截图（待补充）
- `docs/demo_ui.png`：Streamlit 影院风主界面（侧边栏防剧透进度锁 + 字幕时间戳高亮卡片）
- `docs/langfuse_trace.png`：Langfuse Multi-Agent 路由与护栏重写瀑布追踪图
