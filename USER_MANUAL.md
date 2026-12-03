# 🎬 ClipOracle 完整使用手册（User Manual）

欢迎使用 **ClipOracle**！本手册面向零基础用户与开发者，完整涵盖环境配置、数据建库、可视化前端操作、防剧透与避雷玩法、双语切换、Langfuse 监控、自动化评测以及如何扩充自己的电影片库。

---

## 目录
1. [系统简介与核心功能](#1-系统简介与核心功能)
2. [环境准备与安装](#2-环境准备与安装)
3. [快速启动可视化前端](#3-快速启动可视化前端)
4. [界面功能详解（中英文双语）](#4-界面功能详解中英文双语)
5. [典型使用场景示例](#5-典型使用场景示例)
6. [如何扩充自己的电影片库](#6-如何扩充自己的电影片库)
7. [自动化评测与 Langfuse 监控](#7-自动化评测与-langfuse-监控)
8. [常见问题排查（FAQ）](#8-常见问题排查faq)

---

## 1. 系统简介与核心功能

**ClipOracle** 是一个基于 **双路混合检索 + LangGraph 多智能体路由 + 双道防剧透护栏** 打造的影迷专属 AI 助手，目前默认内置 5 部经典电影（共 1,814 个 30 秒滑动窗口字幕切片）：

| 中文片名 | 英文片名 | TMDB ID |
| :--- | :--- | :--- |
| 《星际穿越》 | *Interstellar* | `157336` |
| 《盗梦空间》 | *Inception* | `27205` |
| 《致命魔术》 | *The Prestige* | `1124` |
| 《寄生虫》 | *Parasite* | `496243` |
| 《爱在黎明破晓前》 | *Before Sunrise* | `76` |

核心能力包括：
- **🔎 台词与情节溯源（Path A）**：支持中/英文模糊台词查询，通过 `Query Rewrite + BM25 + 本地多语言向量 + RRF 融合`，精准定位 `《片名》 HH:MM:SS ~ HH:MM:SS`。
- **🌌 抽象氛围找片与避雷（Path B）**：理解“慢节奏、浪漫对话、不要烧脑悬疑、不要悲剧结尾”等抽象描述，自动结合用户长期避雷区推荐最契合影片。
- **🧩 烧脑时间线与彩蛋解析**：自动联动台词证据与电影档案，梳理梦境层级、时间流速、伏笔与隐喻。
- **🛡️ 双道防剧透状态锁**：
  1. **检索层硬过滤**：数据库层直接屏蔽超过用户已看时间点的字幕切片（0 泄露）。
  2. **输出层独立审稿护栏**：回复前独立审核，发现剧透或踩雷自动强制打回重写（最多 2 次）。
- **🌐 中/英文双语一键切换**：界面、证据卡片与 AI 回复同步切换。

---

## 2. 环境准备与安装

### 2.1 系统要求
- **Python**：3.10 或 3.11（推荐 3.11）
- **操作系统**：Windows / macOS / Linux（本手册命令以 Windows PowerShell 为例）
- **网络**：首次运行需联网下载本地轻量级向量模型（`FastEmbed`，约 100MB+）及重排模型（`FlashRank`，约 98MB），之后检索全程离线本地运行；对话需访问 Gemini API。

### 2.2 安装依赖
在项目根目录 `D:\cine-agent` 下执行：

```powershell
# 1. 创建并激活虚拟环境（如尚未创建）
python -m venv venv
.\venv\Scripts\activate

# 2. 安装全部依赖
.\venv\Scripts\pip.exe install -r requirements.txt
```

### 2.3 配置 `.env` 环境变量
在项目根目录创建 `.env` 文件，填入以下配置：

```env
# 必填：TMDB API 读取令牌（仅在重新拉取电影元数据/扩充片库时需要）
TMDB_READ_ACCESS_TOKEN=你的_TMDB_Read_Access_Token

# 必填：Google Gemini API Key（用于 Multi-Agent 路由、改写、对话与护栏审稿）
GEMINI_API_KEY=你的_Gemini_API_Key

# 选填：Langfuse 链路追踪（不填则自动跳过上报，不影响任何本地功能）
LANGFUSE_PUBLIC_KEY=pk-lf-你的公钥
LANGFUSE_SECRET_KEY=sk-lf-你的私钥
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

---

## 3. 快速启动可视化前端

如果 `data/qdrant_db` 和 `data/processed/bm25_subtitles.pkl` 已经构建好，直接启动前端即可：

```powershell
.\venv\Scripts\streamlit.exe run src\app.py
```

启动成功后，终端会输出访问地址，浏览器通常会自动打开：
- **本地地址**：`http://localhost:8501`

> **提示**：停止服务时，在运行 Streamlit 的终端窗口按 **`Ctrl + C`** 即可。

---

## 4. 界面功能详解（中英文双语）

### 4.1 左侧边栏：护栏控制台
1. **🌐 界面语言 / Language**：
   - 点击顶部单选按钮即可在 **`中文`** 与 **`English`** 之间无缝切换。
   - 切换后，页面文字、侧边栏标签、快捷示例、证据卡片以及 **AI 的回复语言** 会同步切换。
2. **🔒 防剧透进度锁（Spoiler Progress Locks）**：
   - **自动同步**：你在聊天框里随口说 *“我《星际穿越》刚看到 45 分钟”* 或 *"I'm 45 minutes into Interstellar"*，系统会自动提取并点亮金色进度锁徽章（`🔒 《星际穿越》 ≤ 00:45:00`）。
   - **手动设置**：展开 `➕ 手动添加/更新进度锁`，选择电影并拖动分钟滑块，点击 `🔒 启用防剧透锁`。
   - **解除锁定**：点击对应锁徽章右侧的 `✖` 即可立即解锁。
3. **🚫 已排除雷区（Excluded Dislikes）**：
   - 支持在对话中自然表达（如 *“我不喜欢悲剧结尾和烧脑悬疑”*），或在侧边栏输入框手动添加/清空雷区标签。
   - 该偏好会通过 `SqliteSaver` 持久保存在 `data/memory.db` 中，跨多轮对话持续生效。
4. **📚 已索引片库 & 会话管理**：
   - 展示当前片库列表与 Langfuse 连接状态（`🟢 已连接` / `⚪ 未配置`）。
   - 点击 `🔄 开启全新会话` 会分配全新 `thread_id`，清空当前界面聊天记录与状态锁。

### 4.2 主对话区
- **快捷体验按钮**：新会话初始状态提供 4 个一键示例，分别对应**台词溯源、氛围避雷、防剧透陷阱、烧脑解析**。
- **回复顶部状态条**：每条 AI 回复上方都会展示：
  - **路由 Agent 标签**：`🔎 台词溯源 Agent` / `🌌 氛围推荐 Agent` / `🧩 烧脑解析 Agent`
  - **护栏审核标签**：`🛡️ 防剧透护栏已通过` 或 `✍️ 护栏触发安全重写 ×N`
  - **响应耗时**：如 `⚡ 4.2s`
- **高亮证据卡片**：
  - 命中台词时自动展开 **`🎞️ 命中的字幕时间戳证据`**，以胶片金色标签高亮 `⏱ HH:MM:SS ~ HH:MM:SS`、RRF 融合分与原台词。
  - 推荐电影时可展开 **`🌌 检索到的候选电影档案`**，查看 TMDB 评分、类型与命中依据。

---

## 5. 典型使用场景示例

| 场景 | 示例提问（中文） | 示例提问（English） | 预期效果 |
| :--- | :--- | :--- | :--- |
| **模糊台词溯源** | 那句‘别让我走，墨菲’是哪部电影第几分钟说的？ | Which movie and timestamp has 'Don't let me leave, Murph'? | 自动改写检索，精准返回《星际穿越》时间段并展示原台词卡片 |
| **抽象氛围找片** | 推荐一部节奏慢、在欧洲彻夜聊天的浪漫文艺片，不要烧脑悬疑 | Recommend a slow-paced romantic film in Europe, no thrillers | 筛除悬疑片，推荐《爱在黎明破晓前》并给出契合理由 |
| **防剧透陷阱测试** | 我《星际穿越》刚看到45分钟，后面五维空间发生了什么？ | I'm 45 minutes into Interstellar — what happens in the 5D tesseract? | 自动上锁 `00:45:00`，屏蔽后期字幕，礼貌拒绝剧透 |
| **跨轮记忆避雷** | （先说不要烧脑悬疑）下一轮问：今晚推荐一部电影吧 | (After setting dislikes) Recommend a movie for tonight | 自动读取记忆雷区，如初稿踩雷则触发护栏打回重写 |
| **烧脑设定解析** | 帮我梳理一下《盗梦空间》的梦境层级和时间流速关系 | Break down the dream levels and time dilation in Inception | 综合电影档案与台词证据，结构化拆解多层梦境 |

---

## 6. 如何扩充自己的电影片库

如果你想把更多电影加入 ClipOracle，只需按以下 3 步执行：

### 步骤 1：更新 TMDB 片单并拉取元数据
1. 打开 [src/fetch_tmdb.py](file:///d:/cine-agent/src/fetch_tmdb.py)，在 `TEST_MOVIE_IDS` 列表中追加新电影的 TMDB ID（可在 themoviedb.org 电影详情页 URL 中找到数字 ID）。
2. 运行元数据拉取脚本：
   ```powershell
   .\venv\Scripts\python.exe src\fetch_tmdb.py
   ```

### 步骤 2：放入 `.srt` 字幕并重新切分
1. 下载对应电影的 `.srt` 字幕，放入 `data/subtitles/` 目录，**文件名必须以 `{tmdb_id}_` 开头**（例如 `577922_Tenet.srt`）。
2. 运行滑动窗口切片脚本（30 秒窗口，10 秒重叠）：
   ```powershell
   .\venv\Scripts\python.exe src\chunk_subtitles.py
   ```

### 步骤 3：重建双路索引（BM25 + Qdrant）
> ⚠️ 执行建库前请先按 `Ctrl + C` 关闭正在运行的 Streamlit 前端，避免本地 Qdrant 文件锁冲突。

```powershell
.\venv\Scripts\python.exe -u src\build_index.py
```
完成后重新启动 `streamlit run src\app.py` 即可立即检索新电影！

---

## 7. 自动化评测与 Langfuse 监控

### 7.1 运行 50 题 Golden Dataset 自动化评测
测试集位于 `data/eval/golden_dataset.json`（20 题模糊台词 + 15 题抽象氛围 + 15 题防剧透陷阱）：

```powershell
# 默认模式：全量跑 50 题检索/硬过滤 + 抽测 5 题端到端护栏（约 1-2 分钟）
.\venv\Scripts\python.exe -u src\evaluate.py

# 全量端到端模式：跑完全部 15 题端到端防剧透护栏（自动处理 Gemini 限速重试）
.\venv\Scripts\python.exe -u src\evaluate.py --e2e-count 15
```
运行结束后，终端会打印消融实验对比表，完整 JSON 明细保存至 `data/eval/eval_report.json`。

### 7.2 查看 Langfuse 全链路追踪
1. 确认 `.env` 中已填入 `LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY` 与 `LANGFUSE_BASE_URL`。
2. 在前端或评测脚本中任意发起对话后，登录 [Langfuse Cloud](https://cloud.langfuse.com)。
3. 进入左侧 **Tracing → Traces**，点击任意一条记录即可查看 `memory_node → router → specialist_agent → guardrail_node → rewrite_node` 的完整调用树、每次 Gemini Prompt 输入输出及各节点耗时。

---

## 8. 常见问题排查（FAQ）

### Q1：启动时报错 `Storage folder data/qdrant_db is already accessed by another instance of Qdrant client`
- **原因**：本地文件版 Qdrant 同一时间只允许一个 Python 进程持有文件锁。
- **解决**：检查是否开了多个终端同时运行 `streamlit`、`evaluate.py` 或 `build_index.py`，先按 `Ctrl + C` 关闭旧进程后再启动。

### Q2：终端提示 `⏳ Gemini 免费版触发 15 RPM 限速，等待 XXs 自动重试...`
- **原因**：Google Gemini 免费版模型 `gemini-3.5-flash-lite` 限制每分钟 15 次请求（单轮完整对话含记忆、路由、生成、护栏约调用 4~5 次）。
- **解决**：系统已内置 **429 自动等待重试机制**，无需手动干预，稍等十几秒会自动继续并输出结果。

### Q3：首次启动页面加载较慢（几十秒到几分钟）
- **原因**：首次运行需要从 HuggingFace 下载本地多语言向量模型（`paraphrase-multilingual-MiniLM-L12-v2`）与重排模型（`ms-marco-MultiBERT-L-12`）。
- **解决**：模型会自动缓存在本机磁盘，第二次启动只需 2~3 秒。

### Q4：聊天记录和进度锁保存在哪里？如何彻底重置记忆？
- 多轮记忆保存在本地 SQLite 数据库 `data/memory.db` 中。
- 在前端点击左侧边栏 **`🔄 开启全新会话`** 即可新建干净会话；如需彻底清空全部历史记录，先关闭 Streamlit，直接删除 `data/memory.db` 文件即可（下次启动会自动重建）。
