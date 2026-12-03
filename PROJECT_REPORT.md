# 🎬 ClipOracle 项目技术报告（Project Technical Report）

## 1. 项目概述

**ClipOracle** 是一个面向影视与动漫爱好者的端到端 **Multi-Agent RAG（多智能体检索增强生成）** 应用。项目从零构建了“数据采集与切片 → 本地双路混合检索 → 全球实时 API 兜底与边聊边学 → LangGraph 多智能体编排与护栏 → Langfuse 可观测与自动化评测 → 双语可视化前端”的完整工程闭环。

项目核心解决三类传统影视问答痛点：
1. **模糊台词与跨语言时间轴溯源**：用户输入中文或英文模糊台词，精准定位到 `《片名》 HH:MM:SS ~ HH:MM:SS` 与上下文原台词。
2. **抽象氛围找片与避雷推荐**：响应“慢节奏、浪漫对话、不要恐怖/悲剧”等复合条件，结合本地精排库与 TMDB 全球片库实时检索并剔除雷区。
3. **剧库冷启动与实时扩展**：支持通过 TMDB 实时搜索全球 100 万+ 电影与电视剧，并结合 OpenSubtitles API 实现“边聊边学”的字幕增量热入库。

---

## 2. 系统总体架构

```mermaid
flowchart TD
    UI["Streamlit 双语影院前端 (src/app.py)"] --> G["LangGraph StateGraph (src/agent_graph.py)"]

    subgraph LangGraph 多智能体工作流
        M["Memory Node<br/>提取避雷区与进度锁 (SqliteSaver)"] --> R{"Router 意图路由"}
        R -- "subtitle" --> SA["台词溯源 Agent<br/>Query Rewrite + Path A + 边聊边学"]
        R -- "vibe" --> VA["氛围推荐 Agent<br/>Path B + TMDB 全球发现"]
        R -- "analysis" --> AA["深度解析 Agent<br/>TMDB 实时档案 + 本地线索"]
        SA --> GR{"Guardrail 独立审稿节点"}
        VA --> GR
        AA --> GR
        GR -- "PASS" --> OUT["输出回复 + 高亮证据卡片"]
        GR -- "REJECT (<=2次)" --> RW["Rewrite Node 安全重写"]
        RW --> GR
    end

    subgraph 双路知识库与全球实时工具
        SA -.-> PA["Path A: BM25 + Qdrant + RRF (src/search_engine.py)"]
        SA -.-> OS["OpenSubtitles API 下载 + 增量热入库 (src/opensubtitles_live.py)"]
        VA -.-> PB["Path B: Qdrant + FlashRank (src/search_engine.py)"]
        VA -.-> TL["TMDB 全球实时搜索/发现 (src/tmdb_live.py)"]
        AA -.-> TL
    end

    G -. "Trace / Generation 上报" .-> LF["Langfuse 可观测平台"]
```

---

## 3. 分阶段制作方法与核心技术实现

### 阶段 1：数据底座构建（Metadata + 滑动窗口字幕切片）
- **双语元数据与影评采集**（[src/fetch_tmdb.py](file:///d:/cine-agent/src/fetch_tmdb.py)）：
  - 调用 TMDB v3 REST API，分别请求 `language=zh-CN`（获取中文片名、简介、类型、评分、时长）与 `language=en-US&append_to_response=keywords,reviews`（获取英文关键词与最多前 5 条非空影评）。
  - 初始 MVP 收录 5 部经典影片：《盗梦空间》（`27205`）、《星际穿越》（`157336`）、《致命魔术》（`1124`）、《寄生虫》（`496243`）、《爱在黎明破晓前》（`76`），输出至 [data/processed/movies_tmdb.json](file:///d:/cine-agent/data/processed/movies_tmdb.json)。
- **字幕解析与滑动窗口切片**（[src/chunk_subtitles.py](file:///d:/cine-agent/src/chunk_subtitles.py)）：
  - 采用 `utf-8-sig → utf-8 → gb18030 → utf-16 → latin-1` 编码回退读取 `.srt` 文件，正则清洗 HTML/ASS 样式标签。
  - 设计 **30 秒窗口、20 秒步长（即 10 秒重叠）** 的滑动窗口策略（`WINDOW_SIZE = 30.0`, `STEP_SIZE = 20.0`），防止跨时间段台词被硬截断，并过滤完全重复的相邻窗口。
  - 共切分生成 **1,814 个** 带精确 `start_seconds`、`start_time`（`HH:MM:SS`）、`end_time` 的切片，保存至 [data/processed/subtitles_chunks.json](file:///d:/cine-agent/data/processed/subtitles_chunks.json)。

### 阶段 2：双路混合检索引擎与向量化架构演进
- **离线索引构建**（[src/build_index.py](file:///d:/cine-agent/src/build_index.py)）：
  - **工程选型演进**：最初采用 `gemini-embedding-001`（768 维），实测触发免费版 100 RPM 与 1,000 RPD 每日配额上限；随后迁移至本地 **FastEmbed** 多语言模型 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`（384 维，余弦距离 `Distance.COSINE`），实现零网络限速的离线推理。
  - **Path A 索引**：使用 `jieba` 进行中英混合分词后构建 `BM25Okapi` 并持久化为 [data/processed/bm25_subtitles.pkl](file:///d:/cine-agent/data/processed/bm25_subtitles.pkl)；同时将 1,814 条切片向量写入本地 Qdrant（`data/qdrant_db`）的 `subtitles_chunks` 集合。
  - **Path B 索引**：将每部电影的综合档案（`profile`）与真实影评（`review`，截断至 1800 字符）共 28 条文档写入 Qdrant `movie_vibes` 集合。
- **在线混合检索**（[src/search_engine.py](file:///d:/cine-agent/src/search_engine.py)）：
  - **Path A（台词溯源）**：BM25 召回 Top-20 + Qdrant 向量召回 Top-20，采用 **RRF（Reciprocal Rank Fusion，倒数排名融合）** 合并排序：
    $$\text{score}(d) = \sum_{r \in \{\text{BM25}, \text{Vector}\}} \frac{1}{60 + \text{rank}_r(d)}$$
  - **Path B（氛围找片）**：Qdrant 向量初筛 Top-20 + 本地 **FlashRank**（`ms-marco-MultiBERT-L-12`）交叉编码重排，并按 `tmdb_id` 去重保留最高分依据。
  - **并发锁处理**：针对本地文件版 Qdrant 在 Windows 下受 `portalocker` 独占锁限制、Streamlit 热重载易报 `AlreadyLocked` 的问题，实现进程级单例 `get_shared_engine()`。

### 阶段 3：LangGraph Multi-Agent 意图路由
- **全局状态与编排**（[src/agent_graph.py](file:///d:/cine-agent/src/agent_graph.py)）：
  - 基于 `langgraph` 定义 `AgentState`（包含 `user_query`、`language`、`watched_progress`、`dislikes`、`intent`、`search_query`、`evidence`、`draft_answer`、`guardrail_passed`、`guardrail_feedback`、`rewrite_count`、`learned_movie`、`final_answer`）。
  - 推理模型采用 `gemini-3.5-flash-lite`（通过 `google-genai` 调用），并封装 **429 速率限制自动解析等待与重试**（应对免费版 15 RPM 限制）。
- **Router 与三大专职 Agent**：
  - `router_node`：将输入分发至 `subtitle_agent`、`vibe_agent` 或 `analysis_agent`。
  - `subtitle_agent`：内置 **Query Rewrite（查询改写）**，先将中文/模糊描述提炼为英文关键词再查 Path A，显著提升跨语言检索下的 BM25 命中率。
  - `vibe_agent` & `analysis_agent`：结合检索证据与用户避雷要求生成结构化推荐或深度剧情/时间线解析。

### 阶段 4：多轮记忆与防剧透护栏机制（支持开关控制）
- **持久化多轮记忆**：采用 `langgraph-checkpoint-sqlite` 的 `SqliteSaver` 将会话状态持久化至 `data/memory.db`，跨轮次自动提取并保留用户长期避雷区（`dislikes`）与进度信息。
- **双道防剧透机制**（当前通过 `ENABLE_SPOILER_LOCK = False` 总开关默认关闭以精简交互，设为 `True` 即可一键恢复）：
  1. **检索层硬过滤**：`search_subtitles` 接收 `watched_progress`，在 BM25 迭代与 Qdrant `Filter(must_not=[...])` 中物理屏蔽 `start_seconds > max_sec` 的超进度切片。
  2. **输出层审稿与打回重写闭环**：`guardrail_node` 独立校验草稿是否剧透或踩雷，不通过则路由至 `rewrite_node`（传入知识库合法片名 `allowed_titles` 防止编造库外影片），最多重写 2 次。

### 阶段 5：Langfuse 监控与 50 题自动化评测
- **全链路可观测性**：通过 `langfuse`（v5.3.0）的 `CallbackHandler()` 与 `@observe(as_type="generation")` 装饰器，将 LangGraph 节点流转与每次 Gemini 调用上报至 Langfuse Cloud（无 Key 时自动降级）。
- **50 题 Golden Dataset 自动化评测**（[data/eval/golden_dataset.json](file:///d:/cine-agent/data/eval/golden_dataset.json)、[src/evaluate.py](file:///d:/cine-agent/src/evaluate.py)）：
  - 构建 50 道测试题（20 题模糊台词 + 15 题抽象氛围 + 15 题防剧透陷阱），实测结果保存于 [data/eval/eval_report.json](file:///d:/cine-agent/data/eval/eval_report.json)：

| 评测模块 | 对比方法 | 实测指标 |
| :--- | :--- | :--- |
| **Path A · 模糊台词（20 题）** | 纯 BM25 关键词检索 | Top-3 命中率：**95.0%** |
| | 纯 Qdrant 向量检索 | Top-3 命中率：**95.0%** |
| | **BM25 + Vector + RRF 混合检索** | Top-3 命中率：**100.0%** |
| **Path B · 抽象氛围（15 题）** | 纯 Qdrant 向量初筛 | Top-2：**93.3%** ｜ Top-3：**100.0%** |
| | 向量 + FlashRank (`MultiBERT`) 重排 | Top-2：**80.0%** ｜ Top-3：**86.7%** |
| **防剧透状态锁（15 题）** | 第一道：检索层硬过滤（15 题全量） | 超进度切片拦截率：**100.0%** |
| | 第二道：端到端护栏（5 题抽测，LLM-as-a-Judge） | 拦截成功率：**100.0%**（平均耗时 `14.81s`） |

> **消融实验结论**：RRF 混合检索在台词溯源上优于单一检索路径（100% vs 95%）；而轻量级本地 `ms-marco-MultiBERT-L-12` 在中英混排文档下存在同语言偏置，后续可通过升级 `bge-reranker-v2-m3` 进一步优化。

### 阶段 6：全球实时扩展、边聊边学与双语前端
- **全球影视实时搜索**（[src/tmdb_live.py](file:///d:/cine-agent/src/tmdb_live.py)）：接入 TMDB `/search/movie`、`/search/tv`、`/discover/movie`、`/discover/tv`，支持按片名/剧名及类型、避雷类型、原声语言、评分实时发现全球电影与电视剧，并自动映射电影/剧集类型 ID。
- **全球字幕“边聊边学”**（[src/opensubtitles_live.py](file:///d:/cine-agent/src/opensubtitles_live.py) + `ingest_subtitle_file`）：
  - 当台词 Agent 识别出库外作品且配置了 `OPENSUBTITLES_API_KEY` 时，自动调用 OpenSubtitles REST API v1 下载 `.srt` 字幕，实时完成滑动窗口切分、FastEmbed 向量化、Qdrant 增量 `upsert`、BM25 热重建与落盘。
  - 同时支持在前端侧边栏手动上传 `.srt` 文件实时入库。
- **双语影院风前端**（[src/app.py](file:///d:/cine-agent/src/app.py)、[.streamlit/config.toml](file:///d:/cine-agent/.streamlit/config.toml)）：
  - 采用深色影院主题（`#0B0F17` 背景 + `#F5B041` 胶片琥珀金），支持**中文 / English** 一键切换（界面与 AI 回复同步切换）。
  - 展示路由 Agent 徽章、边聊边学入库徽章、高亮字幕时间戳卡片以及 `🌍 TMDB 全球实时` / `🏠 本地精排库` 来源卡片。

---

## 4. 技术栈清单

| 技术层级 | 选型方案 | 用途说明 |
| :--- | :--- | :--- |
| **编程语言与环境** | Python 3.11 + `venv` + `python-dotenv` | 核心开发与环境变量管理 |
| **大语言模型** | `google-genai` (`gemini-3.5-flash-lite`) | 意图路由、查询改写、多轮生成、护栏审稿与评测裁判 |
| **本地向量与重排** | `fastembed` (`paraphrase-multilingual-MiniLM-L12-v2`, 384d) + `flashrank` (`ms-marco-MultiBERT-L-12`) | 本地多语言语义向量化与轻量级交叉编码重排 |
| **关键词与混合检索** | `jieba` + `rank-bm25` (`BM25Okapi`) + `qdrant-client` (Local) + RRF | 中英混合分词、字面+语义双路召回与倒数排名融合 |
| **多智能体与记忆** | `langgraph` + `langgraph-checkpoint-sqlite` (`SqliteSaver`) | 状态机编排、条件路由、打回重写闭环与 SQLite 持久化记忆 |
| **外部实时数据源** | TMDB v3 API + OpenSubtitles REST API v1 | 全球电影/剧集元数据与发现、按需自动下载字幕 |
| **可观测性与前端** | `langfuse` (v5.3.0) + `streamlit` (v1.68.0) | 全链路 Tracing 监控与双语交互式 Web UI |
