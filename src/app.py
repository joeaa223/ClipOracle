import html
import os
import re
import sys
import time
import uuid
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv
from langfuse import get_client

# 优先加载本地 .env，再把 Streamlit Cloud Secrets 同步到 os.environ（必须在导入 agent_graph 之前）
load_dotenv()
try:
    for _k, _v in st.secrets.items():
        if isinstance(_v, (str, int, float, bool)):
            os.environ.setdefault(str(_k), str(_v))
except Exception:
    pass

# 确保从项目根目录运行 `streamlit run src/app.py` 时能正常导入 src 下模块
SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agent_graph import ENABLE_SPOILER_LOCK, build_cine_graph, fmt_seconds, get_langfuse_callbacks
from build_index import main as build_indexes_main
from companion_agent import ask_watch_companion
from companion_store import CompanionNotesStore
from opensubtitles_live import is_opensubtitles_configured
from search_engine import get_shared_engine

MOVIES_CATALOG = [
    ("星际穿越", "Interstellar", 169),
    ("盗梦空间", "Inception", 148),
    ("致命魔术", "The Prestige", 130),
    ("寄生虫", "Parasite", 132),
    ("爱在黎明破晓前", "Before Sunrise", 101),
]
ZH_TO_EN = {zh: en for zh, en, _ in MOVIES_CATALOG}

I18N = {
    "zh": {
        "lang_label": "界面语言 / Language",
        "sidebar_title": "### 影迷偏好与片库",
        "sidebar_caption": "在对话中说出雷区会自动同步到这里，也可以手动添加或上传字幕。",
        "lock_heading": "#### 防剧透进度锁",
        "lock_empty": "暂无进度锁（自由剧透模式）。可在下方添加，或直接在聊天里说“我《星际穿越》刚看到45分钟”。",
        "lock_expander": "手动添加/更新进度锁",
        "select_movie": "选择电影",
        "watched_min": "已看到第几分钟",
        "enable_lock": "启用防剧透锁",
        "unlock_help": "解除防剧透锁",
        "dislikes_heading": "#### 已排除雷区",
        "dislikes_empty": "暂未设置避雷标签（例如：悲剧结尾、烧脑悬疑、跳吓）。",
        "clear_dislikes": "清空全部雷区",
        "dislike_placeholder": "输入如：悲剧结尾",
        "add_dislike": "加入避雷区",
        "catalog_heading": "#### 全球实时片库 + 本地精排（5 部字幕）",
        "langfuse_label": "Langfuse 链路追踪：",
        "langfuse_on": "已连接",
        "langfuse_off": "未配置",
        "new_session": "开启全新会话",
        "hero_title": "ClipOracle · 影迷多智能体助手",
        "hero_sub": "TMDB 全球电影与电视剧实时搜索 · 本地精准台词时间轴 · 全球字幕边聊边学",
        "pills": [
            "TMDB 全球电影 + 剧集实时检索",
            "BM25 + Qdrant + RRF 台词溯源",
            "全球字幕边聊边学热入库",
            "Langfuse 全链路可观测",
        ],
        "quick_heading": "##### 点击下方示例快速体验：",
        "quick_prompts": [
            "那句‘别让我走，墨菲’是哪部电影第几分钟说的？",
            "推荐几部高分悬疑美剧或韩剧，不要恐怖鬼片",
            "“Why so serious” 是哪部电影第几分钟说的？",
            "帮我解析一下《千与千寻》的核心隐喻和结局含义",
        ],
        "custom_movie_input": "或输入任意全球电影/剧集名（优先）",
        "custom_movie_ph": "如：绝命毒师 / 黑暗荣耀 / 千与千寻",
        "lock_mode_label": "进度格式",
        "lock_mode_min": "电影分钟",
        "lock_mode_ep": "剧集季/集",
        "ep_input_label": "剧集进度（如 S3E4 或 E8）",
        "source_live": "TMDB 全球实时",
        "source_local": "本地精排库",
        "badge_tv": "剧集",
        "badge_movie": "电影",
        "chat_placeholder": "输入模糊台词、想看的电影氛围，或告诉助手你看到第几分钟...",
        "spinner": "Router 正在分派专职 Agent 并执行防剧透护栏校验...",
        "fallback_err": "暂时未能生成回复，请重试。",
        "sub_evidence": "命中的字幕时间戳证据（Top-{n}）",
        "vibe_evidence": "检索到的候选电影档案（Top-{n}）",
        "guard_pass": "防剧透护栏已通过",
        "guard_rewrite": "护栏触发安全重写 ×{n}",
        "intents": {
            "subtitle": "台词溯源 Agent",
            "vibe": "氛围推荐 Agent",
            "analysis": "烧脑解析 Agent",
        },
    },
    "en": {
        "lang_label": "Language / 界面语言",
        "sidebar_title": "### Preferences & Library",
        "sidebar_caption": "Dislikes mentioned in chat sync here automatically, or upload .srt subtitles live.",
        "lock_heading": "#### Spoiler Progress Locks",
        "lock_empty": 'No active locks (free discussion mode). Add one below, or say "I am 45 minutes into Interstellar" in chat.',
        "lock_expander": "Add / Update Progress Lock",
        "select_movie": "Select Movie",
        "watched_min": "Watched up to (minutes)",
        "enable_lock": "Enable Spoiler Lock",
        "unlock_help": "Remove spoiler lock",
        "dislikes_heading": "#### Excluded Dislikes",
        "dislikes_empty": "No dislikes set yet (e.g., sad ending, mind-bending thriller, jump scares).",
        "clear_dislikes": "Clear All Dislikes",
        "dislike_placeholder": "e.g. sad ending",
        "add_dislike": "Add Dislike",
        "catalog_heading": "#### Global Live TMDB + Local Subtitles (5)",
        "langfuse_label": "Langfuse Tracing: ",
        "langfuse_on": "Connected",
        "langfuse_off": "Not Configured",
        "new_session": "New Conversation",
        "hero_title": "ClipOracle · Multi-Agent Film Assistant",
        "hero_sub": "Live Global TMDB Films & TV Search · Precision Subtitle Timecodes · On-Demand Subtitle Learning",
        "pills": [
            "Live Global TMDB Films & TV",
            "BM25 + Qdrant + RRF Subtitle Search",
            "Auto-Learn Global Subtitles Live",
            "Langfuse Full Observability",
        ],
        "quick_heading": "##### Try a quick prompt to explore:",
        "quick_prompts": [
            "Which movie and timestamp has the line 'Don't let me leave, Murph'?",
            "Recommend top-rated mystery/crime TV series, no horror",
            "Which movie and timestamp has the line 'Why so serious'?",
            "Explain the core metaphors and ending of Spirited Away",
        ],
        "custom_movie_input": "Or type any global movie / TV title (optional)",
        "custom_movie_ph": "e.g. Breaking Bad / Spirited Away",
        "lock_mode_label": "Progress Format",
        "lock_mode_min": "Movie (Min)",
        "lock_mode_ep": "TV (SxEy)",
        "ep_input_label": "Episode progress (e.g. S3E4 or E8)",
        "source_live": "TMDB Global Live",
        "source_local": "Local Index",
        "badge_tv": "TV",
        "badge_movie": "Film",
        "chat_placeholder": "Ask about a fuzzy quote, a movie vibe, or tell me how far you've watched...",
        "spinner": "Router is dispatching a specialist Agent & running spoiler guardrails...",
        "fallback_err": "Unable to generate a response right now. Please try again.",
        "sub_evidence": "Matched Subtitle Timecode Evidence (Top-{n})",
        "vibe_evidence": "Retrieved Candidate Film Profiles (Top-{n})",
        "guard_pass": "Spoiler Guardrail Passed",
        "guard_rewrite": "Guardrail Safe Rewrite ×{n}",
        "intents": {
            "subtitle": "Subtitle Trace Agent",
            "vibe": "Vibe Curator Agent",
            "analysis": "Deep Analysis Agent",
        },
    },
}

INTENT_COLORS = {
    "subtitle": ("#f5e6d3", "#8b4513"),  # Sepia stamp
    "vibe": ("#f5e6d3", "#2e4a3f"),      # Forest stamp
    "analysis": ("#f5e6d3", "#816904"),  # Olive stamp
}

CUSTOM_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Playfair+Display:wght@400;700;900&display=swap');

:root {
    --color-sepia: #8b4513;
    --color-sepia-deep: #6b3410;
    --color-cream: #f5e6d3;
    --color-lifted-cream: #faf0e2;
    --color-brick: #c94c4c;
    --color-forest: #2e4a3f;
    --color-sand: #d4a373;
    --color-olive: #816904;
    --font-serif: 'Playfair Display', Georgia, 'Songti SC', serif;
    --font-sans: 'Inter', 'Courier New', system-ui, sans-serif;
}

/* 全局复古纸面画布：奶油纸底，静止沉稳，无现代渐变 */
.stApp {
    background-color: var(--color-cream);
    color: var(--color-sepia);
    font-family: var(--font-sans);
    font-size: 15px;
    line-height: 1.65;
}

.block-container {
    max-width: 1120px;
    padding-top: 2rem;
}

/* 衬线标题：全大写 + 宽字距 */
h1, h2, h3, h4, h5 {
    font-family: var(--font-serif) !important;
    color: var(--color-sepia) !important;
    letter-spacing: 0.12em;
    text-transform: uppercase;
}

/* 侧边栏：提亮一档的奶油纸 + 2px 棕褐边框 */
[data-testid="stSidebar"] {
    background-color: var(--color-lifted-cream);
    border-right: 2px solid rgba(139, 69, 19, 0.25);
}
[data-testid="stSidebar"] * {
    color: var(--color-sepia);
}

/* 顶部 Streamlit Header 与聊天底部栏统一为奶油底 */
[data-testid="stHeader"],
[data-testid="stBottom"],
[data-testid="stBottom"] > div {
    background-color: var(--color-cream) !important;
}

/* Letterpress 按钮：2px 实线描边、4px 圆角、无阴影、无位移、>=300ms 缓慢过渡 */
.stButton > button,
.stFormSubmitButton > button,
.stDownloadButton > button {
    border-radius: 4px !important;
    box-shadow: none !important;
    font-family: var(--font-sans) !important;
    font-size: 13px !important;
    font-weight: 500 !important;
    letter-spacing: 0.12em !important;
    text-transform: uppercase !important;
    border: 2px solid rgba(139, 69, 19, 0.35) !important;
    background-color: var(--color-lifted-cream) !important;
    color: var(--color-sepia) !important;
    transition: background-color 300ms ease-out, border-color 300ms ease-out, color 300ms ease-out !important;
}
.stButton > button:hover,
.stFormSubmitButton > button:hover,
.stDownloadButton > button:hover {
    border-color: var(--color-sepia) !important;
    background-color: #f0dec6 !important;
    color: var(--color-sepia-deep) !important;
    transform: none !important;
}
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"] {
    background-color: var(--color-sepia) !important;
    color: var(--color-cream) !important;
    border: 2px solid var(--color-sepia) !important;
}
.stButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover {
    background-color: var(--color-sepia-deep) !important;
    border-color: var(--color-sepia-deep) !important;
    color: var(--color-cream) !important;
    transform: none !important;
}
.stButton > button[kind="primary"]:active,
.stFormSubmitButton > button[kind="primary"]:active {
    background-color: transparent !important;
    color: var(--color-sepia) !important;
    border: 2px solid var(--color-sepia) !important;
}

/* 键盘焦点可见轮廓 */
button:focus-visible,
input:focus-visible,
textarea:focus-visible,
select:focus-visible {
    outline: 2px solid var(--color-sepia) !important;
    outline-offset: 2px !important;
}

/* 输入框、下拉框与聊天输入框：4px 圆角 + 2px 棕褐描边 */
[data-testid="stTextInput"] input,
[data-testid="stTextArea"] textarea,
[data-testid="stChatInput"] textarea,
[data-baseweb="select"] > div {
    background-color: var(--color-lifted-cream) !important;
    color: var(--color-sepia) !important;
    border: 2px solid rgba(139, 69, 19, 0.28) !important;
    border-radius: 4px !important;
    box-shadow: none !important;
    transition: border-color 300ms ease-out !important;
}
[data-testid="stTextInput"] input:focus,
[data-testid="stTextArea"] textarea:focus,
[data-testid="stChatInput"] textarea:focus {
    border-color: var(--color-sepia) !important;
}

/* 聊天气泡与折叠面板：Paper Card 质感 */
[data-testid="stChatMessage"],
[data-testid="stExpander"] {
    background-color: var(--color-lifted-cream) !important;
    border: 2px solid rgba(139, 69, 19, 0.22) !important;
    border-radius: 4px !important;
    box-shadow: none !important;
    transition: border-color 300ms ease-out !important;
}
[data-testid="stExpander"]:hover {
    border-color: rgba(139, 69, 19, 0.4) !important;
}

/* 顶部 Hero 招牌：老式对称排版 Paper Card */
.cine-hero {
    padding: 2rem 2rem 1.6rem 2rem;
    border-radius: 4px;
    background-color: var(--color-lifted-cream);
    border: 2px solid rgba(139, 69, 19, 0.3);
    margin-bottom: 1.5rem;
    box-shadow: none;
    text-align: center;
    transition: border-color 300ms ease-out;
}
.cine-hero:hover {
    border-color: rgba(139, 69, 19, 0.48);
}
.cine-hero-title {
    font-family: var(--font-serif);
    font-size: 2.35rem;
    font-weight: 900;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--color-sepia);
    margin: 0;
    line-height: 1.15;
}
.cine-hero-sub {
    color: #6f4222;
    font-size: 0.94rem;
    line-height: 1.65;
    margin-top: 0.65rem;
    margin-bottom: 1rem;
}
.ticker-rule {
    height: 10px;
    margin: 0.85rem auto 1rem auto;
    border-top: 2px solid var(--color-sepia);
    border-bottom: 1px dashed rgba(139, 69, 19, 0.45);
    background-image: repeating-linear-gradient(
        -45deg,
        rgba(139, 69, 19, 0.14) 0px,
        rgba(139, 69, 19, 0.14) 3px,
        transparent 3px,
        transparent 8px
    );
}
.cine-pill-row {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: 0.5rem;
}
.cine-pill {
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    padding: 4px 12px;
    border-radius: 999px;
    background-color: var(--color-forest);
    color: var(--color-cream);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

/* 侧边栏 Paper Card 与邮戳标签 */
.sidebar-card {
    background-color: var(--color-cream);
    border: 2px solid rgba(139, 69, 19, 0.25);
    border-radius: 4px;
    padding: 0.75rem 0.85rem;
    margin-bottom: 0.6rem;
    color: #6f4222;
}
.lock-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 4px 12px;
    border-radius: 999px;
    background-color: var(--color-olive);
    color: var(--color-cream);
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
    margin: 0.2rem 0;
}
.dislike-chip {
    display: inline-block;
    padding: 4px 12px;
    margin: 0.18rem 0.25rem 0.18rem 0;
    border-radius: 999px;
    background-color: var(--color-brick);
    color: var(--color-cream);
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

/* 路由与护栏元信息条（邮戳风格） */
.meta-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.65rem;
}
.meta-tag {
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    padding: 4px 12px;
    border-radius: 999px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
}

/* Paper Card：字幕时间戳证据卡（含票券虚线分隔） */
.sub-card {
    background-color: var(--color-lifted-cream);
    border: 2px solid rgba(139, 69, 19, 0.25);
    border-left: 4px solid var(--color-sepia);
    border-radius: 4px;
    padding: 1rem 1.2rem;
    margin: 0.55rem 0;
    box-shadow: none;
    transition: border-color 300ms ease-out;
}
.sub-card:hover {
    border-color: rgba(139, 69, 19, 0.45);
}
.sub-card-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.45rem;
    padding-bottom: 0.5rem;
    margin-bottom: 0.5rem;
    border-bottom: 1px dashed rgba(139, 69, 19, 0.28);
}
.sub-title {
    font-family: var(--font-serif);
    font-weight: 700;
    color: var(--color-sepia);
    font-size: 1.02rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
}
.timecode-pill {
    font-family: "Courier New", Consolas, monospace;
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.1em;
    color: var(--color-cream);
    background-color: var(--color-olive);
    padding: 4px 12px;
    border-radius: 999px;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.3);
}
.sub-quote {
    color: #5c3317;
    font-size: 0.92rem;
    line-height: 1.65;
    font-style: italic;
}

/* Paper Card：电影氛围推荐卡 */
.vibe-card {
    background-color: var(--color-lifted-cream);
    border: 2px solid rgba(139, 69, 19, 0.25);
    border-left: 4px solid var(--color-forest);
    border-radius: 4px;
    padding: 1rem 1.2rem;
    margin: 0.55rem 0;
    box-shadow: none;
    transition: border-color 300ms ease-out;
}
.vibe-card:hover {
    border-color: rgba(139, 69, 19, 0.45);
}
.vibe-score {
    font-size: 12px;
    font-weight: 500;
    letter-spacing: 0.08em;
    color: var(--color-sepia);
    background-color: var(--color-cream);
    border: 1px solid rgba(139, 69, 19, 0.3);
    padding: 3px 10px;
    border-radius: 4px;
}

/* 尊重减少动态效果偏好 */
@media (prefers-reduced-motion: reduce) {
    * {
        transition: none !important;
        animation: none !important;
    }
}
</style>
"""


@st.cache_resource(show_spinner="Loading ClipOracle models, hybrid indexes & LangGraph (first cloud boot builds vector index ~1 min)...")
def load_runtime():
    qdrant_ready = (Path("data/qdrant_db") / "collection").exists()
    bm25_ready = Path("data/processed/bm25_subtitles.pkl").exists()
    if not qdrant_ready or not bm25_ready:
        print("🚀 未检测到本地向量库，正在自动从 data/processed/ 构建双路索引...")
        build_indexes_main()

    engine = get_shared_engine()
    app, db_conn = build_cine_graph(engine, db_path="data/memory.db")
    return engine, app, db_conn


def display_movie_name(title_zh: str, lang: str) -> str:
    if lang == "en":
        return ZH_TO_EN.get(title_zh, title_zh)
    return f"《{title_zh}》"


def render_evidence_cards(evidence: list[dict], lang: str):
    """以高颜值卡片形式高亮渲染命中的字幕时间戳或电影氛围档案"""
    if not evidence:
        return

    t = I18N[lang]
    sub_items = [e for e in evidence if "start_time" in e][:3]
    vibe_items = [e for e in evidence if "rerank_score" in e][:3]

    if sub_items:
        with st.expander(t["sub_evidence"].format(n=len(sub_items)), expanded=True):
            for item in sub_items:
                raw_title = item.get("title_en") if lang == "en" else f"《{item.get('title_zh', '')}》"
                title = html.escape(str(raw_title or ""))
                start_t = html.escape(str(item.get("start_time", "")))
                end_t = html.escape(str(item.get("end_time", "")))
                rrf = item.get("rrf_score", "")
                quote = html.escape(str(item.get("text", ""))[:220])
                score_html = f"<span style='color:#6f4222;font-size:12px;letter-spacing:0.08em;'>RRF {rrf}</span>" if rrf else ""
                st.markdown(
                    f"""
                    <div class="sub-card">
                        <div class="sub-card-head">
                            <span class="sub-title">{title}</span>
                            <div style="display:flex;align-items:center;gap:0.5rem;">
                                {score_html}
                                <span class="timecode-pill">{start_t} ~ {end_t}</span>
                            </div>
                        </div>
                        <div class="sub-quote">“{quote}”</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    if vibe_items:
        with st.expander(t["vibe_evidence"].format(n=len(vibe_items)), expanded=True):
            for m in vibe_items:
                title_zh = html.escape(str(m.get("title_zh", "")))
                title_en = html.escape(str(m.get("title_en", "")))
                rating = m.get("vote_average", "-")
                zh_to_en_genre = {
                    "动作": "Action", "冒险": "Adventure", "动画": "Animation", "喜剧": "Comedy",
                    "犯罪": "Crime", "纪录片": "Documentary", "剧情": "Drama", "家庭": "Family",
                    "奇幻": "Fantasy", "历史": "History", "恐怖": "Horror", "音乐": "Music",
                    "悬疑": "Mystery", "爱情": "Romance", "科幻": "Sci-Fi", "惊悚": "Thriller",
                    "战争": "War", "西部": "Western",
                }
                raw_genres = m.get("genres") or []
                if lang == "en":
                    raw_genres = [zh_to_en_genre.get(g, g) for g in raw_genres]
                genres = " / ".join(raw_genres)
                snippet = html.escape(str(m.get("matched_evidence", ""))[:180])
                is_live = m.get("source") == "tmdb_live" or m.get("doc_type") == "tmdb_live"
                is_tv = m.get("media_type") == "tv"
                media_icon = t["badge_tv"] if is_tv else t["badge_movie"]
                src_badge = (
                    f"<span style='font-size:11px;font-weight:500;letter-spacing:0.12em;text-transform:uppercase;"
                    f"padding:3px 10px;border-radius:999px;background:#2e4a3f;color:#f5e6d3;"
                    f"box-shadow:inset 0 1px 0 rgba(255,255,255,0.3);'>"
                    f"{media_icon} · {t['source_live']}</span>"
                    if is_live
                    else f"<span style='font-size:11px;font-weight:500;letter-spacing:0.12em;text-transform:uppercase;"
                    f"padding:3px 10px;border-radius:999px;background:#816904;color:#f5e6d3;"
                    f"box-shadow:inset 0 1px 0 rgba(255,255,255,0.3);'>"
                    f"{media_icon} · {t['source_local']}</span>"
                )
                if lang == "en":
                    heading = (
                        f"{title_en}"
                        if title_zh == title_en or not title_zh
                        else f"{title_en} <span style='color:#6f4222;font-weight:400;'>({title_zh})</span>"
                    )
                else:
                    heading = (
                        f"《{title_zh}》"
                        if title_zh == title_en or not title_en
                        else f"《{title_zh}》 <span style='color:#6f4222;font-weight:400;'>({title_en})</span>"
                    )
                st.markdown(
                    f"""
                    <div class="vibe-card">
                        <div class="sub-card-head">
                            <span class="sub-title">{heading}</span>
                            <div style="display:flex;align-items:center;gap:0.4rem;">
                                {src_badge}
                                <span class="vibe-score">TMDB {rating} · {html.escape(genres)}</span>
                            </div>
                        </div>
                        <div class="sub-quote">{snippet}...</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )


def render_answer_with_mermaid(answer: str, lang: str):
    """渲染文本回复，并自动提取其中的 ```mermaid``` 代码块渲染为影院风交互流程图"""
    pattern = re.compile(r"```mermaid\s*\n(.*?)```", re.DOTALL | re.IGNORECASE)
    diagrams = [m.strip() for m in pattern.findall(answer) if m.strip()]
    clean_text = pattern.sub("", answer).strip()

    if clean_text:
        st.markdown(clean_text)

    if diagrams:
        title = "Visual Timeline & Relationship Map" if lang == "en" else "可视化时间线 / 人物关系图"
        with st.expander(title, expanded=True):
            for idx, code in enumerate(diagrams):
                div_id = f"mermaid_{uuid.uuid4().hex[:8]}_{idx}"
                safe_code = html.escape(code)
                mermaid_html = f"""
                <!DOCTYPE html>
                <html>
                <head>
                    <meta charset="utf-8" />
                    <style>
                        body {{
                            margin: 0;
                            padding: 16px;
                            background: #faf0e2;
                            color: #8b4513;
                            font-family: 'Inter', Georgia, serif;
                            display: flex;
                            justify-content: center;
                            border: 2px solid rgba(139, 69, 19, 0.25);
                            border-radius: 4px;
                            box-sizing: border-box;
                        }}
                        .mermaid {{
                            width: 100%;
                            text-align: center;
                        }}
                    </style>
                </head>
                <body>
                    <pre class="mermaid" id="{div_id}">{safe_code}</pre>
                    <script type="module">
                        import mermaid from 'https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs';
                        mermaid.initialize({{
                            startOnLoad: true,
                            theme: 'base',
                            securityLevel: 'loose',
                            themeVariables: {{
                                background: '#faf0e2',
                                primaryColor: '#f5e6d3',
                                primaryTextColor: '#8b4513',
                                primaryBorderColor: '#8b4513',
                                lineColor: '#2e4a3f',
                                secondaryColor: '#faf0e2',
                                tertiaryColor: '#d4a373',
                                edgeLabelBackground: '#faf0e2'
                            }}
                        }});
                    </script>
                </body>
                </html>
                """
                components.html(mermaid_html, height=400, scrolling=True)


def render_meta_bar(meta: dict, lang: str):
    """渲染当前回复的 Agent 路由标签、护栏审核状态与耗时"""
    t = I18N[lang]
    intent = meta.get("intent", "vibe")
    label = t["intents"].get(intent, "ClipOracle")
    color, bg = INTENT_COLORS.get(intent, ("#f5e6d3", "#8b4513"))
    rewrites = meta.get("rewrite_count", 0)
    latency = meta.get("latency", 0.0)
    learned = meta.get("learned_movie", "")

    if rewrites > 0:
        guard_html = (
            f'<span class="meta-tag" style="color:#f5e6d3;background:#c94c4c;">'
            f'{t["guard_rewrite"].format(n=rewrites)}</span>'
        )
    elif ENABLE_SPOILER_LOCK:
        guard_html = (
            f'<span class="meta-tag" style="color:#f5e6d3;background:#2e4a3f;">'
            f'{t["guard_pass"]}</span>'
        )
    else:
        guard_html = ""

    learned_html = ""
    if learned:
        learned_text = (
            f"Learned subtitles: {html.escape(learned)}"
            if lang == "en"
            else f"边聊边学已入库：《{html.escape(learned)}》"
        )
        learned_html = (
            f'<span class="meta-tag" style="color:#f5e6d3;background:#2e4a3f;">{learned_text}</span>'
        )

    tags = [
        f'<span class="meta-tag" style="color:{color};background:{bg};">{label}</span>'
    ]
    if guard_html:
        tags.append(guard_html)
    if learned_html:
        tags.append(learned_html)
    tags.append(
        f'<span class="meta-tag" style="color:#8b4513;background:#f5e6d3;border:1px solid rgba(139,69,19,0.35);box-shadow:none;">{latency:.1f}s</span>'
    )

    st.markdown(
        f'<div class="meta-bar">{"".join(tags)}</div>',
        unsafe_allow_html=True,
    )


def init_session_state():
    if "lang" not in st.session_state:
        st.session_state.lang = "en"
    if "thread_id" not in st.session_state:
        st.session_state.thread_id = f"ui_session_{uuid.uuid4().hex[:8]}"
    if "messages" not in st.session_state:
        st.session_state.messages = []
    if "watched_progress" not in st.session_state:
        st.session_state.watched_progress = {}
    if "dislikes" not in st.session_state:
        st.session_state.dislikes = []
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None
    if "companion_history" not in st.session_state:
        st.session_state.companion_history = []
    if "companion_quick_q" not in st.session_state:
        st.session_state.companion_quick_q = None


def enable_draggable_resizable_dialog():
    """注入轻量前端脚本：让伴看小窗支持按住顶部标题栏自由拖拽 + 右下角自由缩放，且刷新不复位"""
    components.html(
        """
        <script>
        (function() {
            const pWin = window.parent;
            const pDoc = pWin.document;

            // 注入全局样式，确保标题栏及拖拽条均显示 grab 手势（按钮保持 pointer）
            if (!pDoc.getElementById('clip-dialog-ux-style')) {
                const st = pDoc.createElement('style');
                st.id = 'clip-dialog-ux-style';
                st.textContent = `
                    [role="dialog"] [data-testid="stDialogHeader"],
                    [role="dialog"] [data-testid="stDialogHeader"] *:not(button):not(svg):not(path),
                    .clip-drag-handle,
                    .clip-drag-handle * {
                        cursor: grab !important;
                        user-select: none !important;
                    }
                    [role="dialog"].clip-dragging [data-testid="stDialogHeader"],
                    [role="dialog"].clip-dragging .clip-drag-handle {
                        cursor: grabbing !important;
                    }
                    [role="dialog"] button,
                    [role="dialog"] button * {
                        cursor: pointer !important;
                    }
                    #clip-dialog-resize-grip {
                        position: sticky;
                        bottom: 0;
                        margin-left: auto;
                        width: 22px;
                        height: 22px;
                        cursor: nwse-resize !important;
                        z-index: 9999;
                        display: flex;
                        align-items: flex-end;
                        justify-content: flex-end;
                        color: #8b4513;
                        font-size: 14px;
                        line-height: 1;
                        user-select: none;
                        opacity: 0.75;
                        transition: opacity 300ms ease-out;
                    }
                    #clip-dialog-resize-grip:hover {
                        opacity: 1;
                    }
                `;
                pDoc.head.appendChild(st);
            }

            function enhanceDialog() {
                const dialog = pDoc.querySelector('[role="dialog"]');
                if (!dialog) return;

                // 1. 开启自由缩放与固定定位（复古纸面：2px 棕褐描边、4px 圆角、无阴影）
                dialog.style.resize = 'both';
                dialog.style.overflow = 'auto';
                dialog.style.minWidth = '480px';
                dialog.style.minHeight = '360px';
                dialog.style.maxWidth = '96vw';
                dialog.style.maxHeight = '94vh';
                dialog.style.margin = '0';
                dialog.style.boxSizing = 'border-box';
                dialog.style.backgroundColor = '#faf0e2';
                dialog.style.borderRadius = '4px';
                dialog.style.border = '2px solid #8b4513';
                dialog.style.boxShadow = 'none';

                // 同时给标题文字所在的容器加上 grab 光标（兼容不同版本 Streamlit DOM）
                const headerEl = dialog.querySelector('[data-testid="stDialogHeader"]') || dialog.querySelector('header');
                if (headerEl) {
                    headerEl.style.cursor = 'grab';
                    headerEl.style.userSelect = 'none';
                }
                // 找到包含标题文本的节点也设为 grab（避免显示 I 型文本光标）
                for (const el of dialog.querySelectorAll('h1, h2, h3, div, span, p')) {
                    if (el.children.length === 0 && el.textContent && el.textContent.includes('Watch Companion')) {
                        el.style.cursor = 'grab';
                        el.style.userSelect = 'none';
                        if (el.parentElement) {
                            el.parentElement.style.cursor = 'grab';
                            el.parentElement.style.userSelect = 'none';
                        }
                        break;
                    }
                }

                // 恢复上次拖拽的位置与尺寸
                const state = pWin.__clipOracleDialogState || {};
                const rect = dialog.getBoundingClientRect();
                dialog.style.position = 'fixed';
                if (typeof state.left === 'number' && typeof state.top === 'number') {
                    dialog.style.left = Math.max(0, Math.min(state.left, pWin.innerWidth - 180)) + 'px';
                    dialog.style.top = Math.max(0, Math.min(state.top, pWin.innerHeight - 80)) + 'px';
                } else {
                    dialog.style.left = Math.max(16, (pWin.innerWidth - rect.width) / 2) + 'px';
                    dialog.style.top = Math.max(16, (pWin.innerHeight - rect.height) / 2) + 'px';
                }
                if (state.width) dialog.style.width = state.width + 'px';
                if (state.height) dialog.style.height = state.height + 'px';

                // 添加显眼的右下角缩放手柄
                if (!dialog.querySelector('#clip-dialog-resize-grip')) {
                    const grip = pDoc.createElement('div');
                    grip.id = 'clip-dialog-resize-grip';
                    grip.title = 'Drag to resize / 拖动调整窗口大小';
                    grip.textContent = '◢';
                    dialog.appendChild(grip);
                }

                if (dialog.dataset.clipDraggableBound === '1') return;
                dialog.dataset.clipDraggableBound = '1';

                let isDragging = false;
                let isResizing = false;
                let offsetX = 0;
                let offsetY = 0;
                let startW = 0;
                let startH = 0;
                let startX = 0;
                let startY = 0;

                // 2. 在 dialog 上统一监听：顶部 68px 标题区或拖拽条触发拖拽；右下角手柄触发缩放
                dialog.addEventListener('mousedown', (e) => {
                    if (e.target.closest('#clip-dialog-resize-grip')) {
                        const r = dialog.getBoundingClientRect();
                        isResizing = true;
                        startW = r.width;
                        startH = r.height;
                        startX = e.clientX;
                        startY = e.clientY;
                        e.preventDefault();
                        return;
                    }

                    // 忽略点击关闭按钮、输入框、滑块等交互控件
                    if (e.target.closest('button, input, textarea, select, a, [role="slider"]')) return;

                    const r = dialog.getBoundingClientRect();
                    const inTopHeaderZone = (e.clientY - r.top) <= 68;
                    const inDragHandle = !!e.target.closest('.clip-drag-handle, [data-testid="stDialogHeader"], header');

                    if (inTopHeaderZone || inDragHandle) {
                        isDragging = true;
                        offsetX = e.clientX - r.left;
                        offsetY = e.clientY - r.top;
                        dialog.classList.add('clip-dragging');
                        e.preventDefault();
                    }
                });

                const onMouseMove = (e) => {
                    if (isDragging) {
                        const newLeft = Math.max(0, Math.min(e.clientX - offsetX, pWin.innerWidth - 140));
                        const newTop = Math.max(0, Math.min(e.clientY - offsetY, pWin.innerHeight - 60));
                        dialog.style.left = newLeft + 'px';
                        dialog.style.top = newTop + 'px';
                        pWin.__clipOracleDialogState = Object.assign(
                            pWin.__clipOracleDialogState || {},
                            { left: Math.round(newLeft), top: Math.round(newTop) }
                        );
                    } else if (isResizing) {
                        const newW = Math.max(480, Math.min(startW + (e.clientX - startX), pWin.innerWidth * 0.96));
                        const newH = Math.max(360, Math.min(startH + (e.clientY - startY), pWin.innerHeight * 0.94));
                        dialog.style.width = Math.round(newW) + 'px';
                        dialog.style.height = Math.round(newH) + 'px';
                        pWin.__clipOracleDialogState = Object.assign(
                            pWin.__clipOracleDialogState || {},
                            { width: Math.round(newW), height: Math.round(newH) }
                        );
                    }
                };

                const onMouseUp = () => {
                    if (isDragging) {
                        isDragging = false;
                        dialog.classList.remove('clip-dragging');
                    }
                    if (isResizing) {
                        isResizing = false;
                    }
                };

                pWin.addEventListener('mousemove', onMouseMove);
                pWin.addEventListener('mouseup', onMouseUp);

                // 同时监听原生 CSS resize 变化并持久化
                if (typeof pWin.ResizeObserver !== 'undefined') {
                    const ro = new pWin.ResizeObserver(() => {
                        const r = dialog.getBoundingClientRect();
                        if (r.width > 100 && r.height > 100) {
                            pWin.__clipOracleDialogState = Object.assign(
                                pWin.__clipOracleDialogState || {},
                                { width: Math.round(r.width), height: Math.round(r.height) }
                            );
                        }
                    });
                    ro.observe(dialog);
                }
            }

            enhanceDialog();
            setTimeout(enhanceDialog, 120);
            setTimeout(enhanceDialog, 350);
        })();
        </script>
        """,
        height=0,
    )


def render_pip_popout_button(lang: str):
    """渲染原生 HTML 按钮：通过 Chrome/Edge Document Picture-in-Picture 弹出系统级始终置顶伴看小窗"""
    is_en = lang == "en"
    btn_label = (
        "Pop Out Always-on-Top Window (YouTube / Any App)"
        if is_en
        else "弹出全局置顶小窗（切去 YouTube 也常驻最前）"
    )
    fallback_tip = (
        "Opened standalone window (use Chrome/Edge 116+ for native Always-on-Top)."
        if is_en
        else "已打开独立小窗（使用新版 Chrome/Edge 可自动系统级置顶）。"
    )
    components.html(
        f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="utf-8" />
            <style>
                html, body {{
                    margin: 0;
                    padding: 0;
                    background: transparent;
                    overflow: hidden;
                    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                }}
                #pip-pop-btn {{
                    width: 100%;
                    height: 40px;
                    border-radius: 4px;
                    border: 2px solid #8b4513;
                    background-color: #8b4513;
                    color: #f5e6d3;
                    font-family: 'Inter', 'Courier New', system-ui, sans-serif;
                    font-size: 12.5px;
                    font-weight: 500;
                    letter-spacing: 0.14em;
                    text-transform: uppercase;
                    cursor: pointer;
                    box-shadow: none;
                    transition: background-color 300ms ease-out, border-color 300ms ease-out, color 300ms ease-out;
                }}
                #pip-pop-btn:hover {{
                    background-color: #6b3410;
                    border-color: #6b3410;
                }}
                #pip-pop-btn:active {{
                    background-color: transparent;
                    color: #8b4513;
                }}
                #pip-pop-btn:focus-visible {{
                    outline: 2px solid #8b4513;
                    outline-offset: 2px;
                }}
            </style>
        </head>
        <body>
            <button id="pip-pop-btn">{html.escape(btn_label)}</button>
            <script>
            document.getElementById('pip-pop-btn').addEventListener('click', async () => {{
                const pWin = window.parent;
                const baseOrigin = pWin.location.origin + pWin.location.pathname;
                const companionUrl = baseOrigin + '?mode=companion&lang={lang}';

                if ('documentPictureInPicture' in pWin) {{
                    try {{
                        const pipWin = await pWin.documentPictureInPicture.requestWindow({{
                            width: 540,
                            height: 740,
                        }});
                        pipWin.document.title = 'ClipOracle · Watch Companion';
                        pipWin.document.documentElement.style.height = '100%';
                        pipWin.document.body.style.margin = '0';
                        pipWin.document.body.style.padding = '0';
                        pipWin.document.body.style.height = '100%';
                        pipWin.document.body.style.overflow = 'hidden';
                        pipWin.document.body.style.background = '#f5e6d3';

                        const iframe = pipWin.document.createElement('iframe');
                        iframe.src = companionUrl;
                        iframe.style.width = '100%';
                        iframe.style.height = '100%';
                        iframe.style.border = '0';
                        iframe.allow = 'clipboard-read; clipboard-write';
                        pipWin.document.body.appendChild(iframe);
                        return;
                    }} catch (err) {{
                        console.warn('Document PiP fallback:', err);
                    }}
                }}
                // 不支持 Document PiP 的浏览器降级为独立小窗
                pWin.open(companionUrl, 'ClipOracleCompanion', 'width=540,height=740,resizable=yes,scrollbars=yes');
                console.info('{html.escape(fallback_tip)}');
            }});
            </script>
        </body>
        </html>
        """,
        height=44,
    )


def render_companion_body(
    engine,
    notes_store: CompanionNotesStore,
    lang: str,
    compact: bool = False,
):
    """伴看小窗核心内容（同时复用于：1. 系统级置顶 PiP 窗口 compact=True；2. 页内弹窗 compact=False）"""
    is_en = lang == "en"
    rerun_kwargs = {} if compact else {"scope": "fragment"}

    def do_rerun():
        st.rerun(**rerun_kwargs)

    # --- 顶部控制区：类型 + 片名 + 进度条 ---
    if compact:
        c_type, c_pick = st.columns([1, 1.4])
    else:
        c_type, c_pick, c_custom = st.columns([1.1, 1.5, 1.8])

    with c_type:
        media_mode = st.radio(
            "Type" if is_en else "类型",
            options=["Movie", "TV"] if is_en else ["电影", "电视剧"],
            horizontal=True,
            key="comp_media_mode",
        )
    is_tv = "TV" in media_mode or "电视剧" in media_mode

    indexed = engine.get_indexed_movies_summary()
    preset_titles = [(en if is_en else zh, zh, en) for zh, en, _ in indexed]
    preset_labels = [p[0] for p in preset_titles] or (["Inception"] if is_en else ["盗梦空间"])

    with c_pick:
        picked_label = st.selectbox(
            "Local Library" if is_en else "快捷选择（本地字幕库）",
            options=preset_labels,
            key="comp_preset_title",
            disabled=is_tv,
        )

    if compact:
        custom_title = st.text_input(
            "Or Any Movie / TV Title" if is_en else "或输入正在看的任意片名/剧名",
            placeholder="e.g. Breaking Bad / Spirited Away" if is_en else "如：绝命毒师 / 千与千寻 / 盗梦空间",
            key="comp_custom_title",
        )
    else:
        with c_custom:
            custom_title = st.text_input(
                "Or Any Movie / TV Title" if is_en else "或输入正在看的任意片名/剧名",
                placeholder="e.g. Breaking Bad / Spirited Away" if is_en else "如：绝命毒师 / 千与千寻 / 盗梦空间",
                key="comp_custom_title",
            )

    active_title = custom_title.strip() if custom_title.strip() else picked_label
    if not active_title:
        active_title = "Inception" if is_en else "盗梦空间"

    # 进度条（电影：总分钟滑块；电视剧：季 + 集 + 当前集分钟滑块）
    runtime_map = {zh: rt for zh, _, rt in MOVIES_CATALOG}
    runtime_map.update({en: rt for _, en, rt in MOVIES_CATALOG})
    if not is_tv:
        max_min = runtime_map.get(active_title, 180)
        cur_min = st.slider(
            "Progress Bar (Minutes)" if is_en else "拖动进度条到你当前看到的位置（分钟）",
            min_value=0,
            max_value=max_min,
            value=min(45, max_min),
            step=1,
            key="comp_movie_min",
        )
        progress_seconds = float(cur_min * 60)
        progress_label = fmt_seconds(progress_seconds)
    else:
        s_col, e_col, m_col = st.columns([1, 1, 2.2])
        with s_col:
            season_num = st.number_input("Season" if is_en else "第几季", min_value=1, max_value=30, value=1, step=1, key="comp_tv_s")
        with e_col:
            ep_num = st.number_input("Episode" if is_en else "第几集", min_value=1, max_value=100, value=1, step=1, key="comp_tv_e")
        with m_col:
            cur_min = st.slider(
                "Current Minute" if is_en else "本集进度（分钟）",
                min_value=0,
                max_value=90,
                value=20,
                step=1,
                key="comp_tv_min",
            )
        progress_seconds = float(cur_min * 60)
        progress_label = f"S{int(season_num)}E{int(ep_num)} · {fmt_seconds(progress_seconds)}"

    # 高亮当前状态条
    has_local_subs = (not is_tv) and bool(
        engine.get_subtitles_around_time(active_title, progress_seconds)
    )
    sub_hint = (
        ("Local subtitle synced" if is_en else "已对齐本地精确台词")
        if has_local_subs
        else ("Global TMDB + AI" if is_en else "全球 TMDB + AI")
    )
    st.markdown(
        f'<div class="meta-bar" style="margin-top:0.15rem;">'
        f'<span class="timecode-pill">▶ {html.escape(active_title)} · {html.escape(progress_label)}</span>'
        f'<span class="meta-tag" style="color:#f5e6d3;background:#2e4a3f;">{sub_hint}</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    def _render_qa_panel():
        # 快捷提问 + 清空对话
        q1_col, q2_col, clr_col = st.columns([2.2, 2.2, 0.7])
        quick_q1 = "Why did the protagonist just do that?" if is_en else "目前这里为什么主角会这样做？"
        quick_q2 = "Recap what's happening now" if is_en else "帮我理一下目前演到哪了？"
        with q1_col:
            if st.button(quick_q1, use_container_width=True, key="comp_q1_btn"):
                st.session_state.companion_quick_q = quick_q1
        with q2_col:
            if st.button(quick_q2, use_container_width=True, key="comp_q2_btn"):
                st.session_state.companion_quick_q = quick_q2
        with clr_col:
            if st.button("Clear" if is_en else "清空", use_container_width=True, key="comp_clear_btn", help="Clear Chat" if is_en else "清空对话"):
                st.session_state.companion_history = []
                do_rerun()

        # 聊天消息气泡区（标准 Chat 样式）
        qa_box = st.container(height=300 if compact else 310, border=True)
        with qa_box:
            if not st.session_state.companion_history:
                with st.chat_message("assistant"):
                    st.markdown(
                        f"Hi! I'm watching **{active_title}** with you at **`{progress_label}`**. "
                        "Ask me anything about this scene — no future spoilers!"
                        if is_en
                        else f"嗨！我正在陪你看 **《{active_title}》**（当前进度 **`{progress_label}`**）。"
                        "有看不懂的镜头、台词或角色动机随时问我，绝不剧透后面！"
                    )

            for item in st.session_state.companion_history:
                role = item["role"]
                avatar = None
                with st.chat_message(role, avatar=avatar):
                    if item.get("progress"):
                        st.markdown(
                            f'<div style="margin-bottom:0.25rem;">'
                            f'<span class="timecode-pill" style="font-size:0.7rem;padding:0.1rem 0.42rem;">{html.escape(item["progress"])}</span>'
                            f'</div>',
                            unsafe_allow_html=True,
                        )
                    st.markdown(item["content"])
                    if item.get("subs"):
                        with st.expander("Nearby Subtitles" if is_en else "当前进度附近台词参考", expanded=False):
                            for s in item["subs"]:
                                st.caption(f"[{s['start_time']}] {s['text'][:160]}")

        # 原生聊天输入框（回车即发送）
        chat_q = st.chat_input(
            "Ask about this scene (Enter to send)..." if is_en else "输入你的剧情疑问，回车发送...",
            key="comp_chat_input",
        )

        final_q = chat_q.strip() if chat_q and chat_q.strip() else st.session_state.companion_quick_q
        if final_q:
            st.session_state.companion_quick_q = None
            st.session_state.companion_history.append(
                {"role": "user", "content": final_q, "progress": progress_label}
            )
            with qa_box:
                with st.chat_message("user"):
                    st.markdown(
                        f'<div style="margin-bottom:0.25rem;">'
                        f'<span class="timecode-pill" style="font-size:0.7rem;padding:0.1rem 0.42rem;">{html.escape(progress_label)}</span>'
                        f'</div>',
                        unsafe_allow_html=True,
                    )
                    st.markdown(final_q)
                with st.chat_message("assistant"):
                    with st.spinner("Analyzing current scene..." if is_en else "正在结合当前进度解析剧情..."):
                        resp = ask_watch_companion(
                            engine=engine,
                            media_title=active_title,
                            media_type="tv" if is_tv else "movie",
                            progress_label=progress_label,
                            progress_seconds=progress_seconds,
                            question=final_q,
                            history=st.session_state.companion_history[:-1],
                            lang=lang,
                        )
                        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
                            get_client().flush()
            st.session_state.companion_history.append(
                {
                    "role": "assistant",
                    "content": resp["answer"],
                    "progress": progress_label,
                    "subs": resp.get("nearby_subtitles") or [],
                }
            )
            do_rerun()

    def _render_notes_panel():
        with st.form("companion_note_form", clear_on_submit=True):
            note_text = st.text_area(
                "Your thoughts" if is_en else "写下你此刻的观感、吐槽或灵感",
                placeholder=(
                    f"Jot down your thoughts at {progress_label}..."
                    if is_en
                    else f"记录在 {progress_label} 这一刻的感受、伏笔猜测或喜欢的台词..."
                ),
                height=100,
                label_visibility="collapsed",
            )
            save_note_btn = st.form_submit_button(
                f"Save Note @ {progress_label}" if is_en else f"保存笔记 @ {progress_label}",
                use_container_width=True,
            )

        if save_note_btn and note_text.strip():
            notes_store.add_note(active_title, progress_label, note_text.strip())
            do_rerun()

        saved_notes = notes_store.get_notes(active_title)
        notes_box = st.container(height=215, border=True)
        with notes_box:
            if not saved_notes:
                st.caption(
                    f"No notes for {active_title} yet."
                    if is_en
                    else f"《{active_title}》还没有笔记，写下第一条观感吧！"
                )
            for n in saved_notes:
                n_l, n_r = st.columns([5, 1])
                with n_l:
                    st.markdown(
                        f'<span class="timecode-pill" style="font-size:11px;">{html.escape(n["progress_label"])}</span> '
                        f'<span style="color:#6f4222;font-size:12px;">{html.escape(n["created_at"])}</span>',
                        unsafe_allow_html=True,
                    )
                    st.markdown(n["content"])
                with n_r:
                    if st.button("×", key=f"del_note_{n['id']}", help="Delete" if is_en else "删除"):
                        notes_store.delete_note(n["id"])
                        do_rerun()
                st.markdown("<hr style='margin:0.45rem 0;border:none;border-top:1px dashed rgba(139,69,19,0.28);'/>", unsafe_allow_html=True)

        if saved_notes:
            md_export = notes_store.export_markdown(active_title)
            st.download_button(
                label="Export Notes (.md)" if is_en else "导出笔记 (.md)",
                data=md_export,
                file_name=f"{active_title}_notes.md",
                mime="text/markdown",
                use_container_width=True,
            )

    if compact:
        tab_qa, tab_notes = st.tabs(
            ["Scene Q&A", "Watch Notes"] if is_en else ["剧情伴看问答", "观影笔记"]
        )
        with tab_qa:
            _render_qa_panel()
        with tab_notes:
            _render_notes_panel()
    else:
        st.divider()
        col_qa, col_notes = st.columns([1.35, 1.0], gap="medium")
        with col_qa:
            st.markdown("#### Scene Q&A" if is_en else "#### 当前进度剧情问答")
            _render_qa_panel()
        with col_notes:
            st.markdown("#### Watch Notes" if is_en else "#### 观影笔记")
            _render_notes_panel()


@st.dialog("Watch Companion · 伴看小窗", width="large")
def show_watch_companion(engine, notes_store: CompanionNotesStore, lang: str):
    """页内可拖拽悬浮伴看小窗"""
    enable_draggable_resizable_dialog()
    is_en = lang == "en"
    drag_tip = (
        "⋮⋮ Drag title bar or here to move window · Drag ◢ corner to resize"
        if is_en
        else "⋮⋮ 按住顶部标题或此处随意拖拽移动 · 按住右下角 ◢ 自由缩放尺寸"
    )
    st.markdown(
        f'<div class="clip-drag-handle" style="font-size:12px;color:#8b4513;letter-spacing:0.1em;text-transform:uppercase;'
        f'background:#f5e6d3;border:2px dashed rgba(139,69,19,0.35);'
        f'border-radius:4px;padding:6px 12px;margin-bottom:0.5rem;text-align:center;">'
        f'{drag_tip}</div>',
        unsafe_allow_html=True,
    )
    render_pip_popout_button(lang)
    render_companion_body(engine, notes_store, lang, compact=False)


def main():
    is_companion_page = st.query_params.get("mode") == "companion"
    st.set_page_config(
        page_title="ClipOracle · Watch Companion" if is_companion_page else "ClipOracle · Multi-Agent Film Assistant",
        page_icon=None,
        layout="wide",
        initial_sidebar_state="collapsed" if is_companion_page else "expanded",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    init_session_state()

    engine, app, _ = load_runtime()
    notes_store = CompanionNotesStore()

    # ==========================================
    # 独立精简伴看模式（?mode=companion，用于系统级始终置顶 PiP 悬浮小窗）
    # ==========================================
    if is_companion_page:
        if "pip_lang_inited" not in st.session_state:
            q_lang = st.query_params.get("lang")
            if q_lang in ("en", "zh"):
                st.session_state.lang = q_lang
            st.session_state.pip_lang_inited = True

        st.markdown(
            """
            <style>
            [data-testid="stSidebar"], [data-testid="stHeader"], [data-testid="stToolbar"] {
                display: none !important;
            }
            .block-container {
                padding-top: 0.7rem !important;
                padding-left: 0.9rem !important;
                padding-right: 0.9rem !important;
                padding-bottom: 0.9rem !important;
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        hdr_l, hdr_r = st.columns([2.2, 1.1])
        with hdr_l:
            st.markdown(
                "<div style=\"font-family:'Playfair Display',Georgia,serif;font-size:1.1rem;font-weight:700;"
                "letter-spacing:0.12em;text-transform:uppercase;color:#8b4513;padding-top:0.2rem;\">"
                "ClipOracle · Watch Companion</div>",
                unsafe_allow_html=True,
            )
        with hdr_r:
            pip_lang_choice = st.radio(
                "lang",
                options=["EN", "中文"],
                index=0 if st.session_state.lang == "en" else 1,
                horizontal=True,
                label_visibility="collapsed",
                key="pip_lang_radio",
            )
            st.session_state.lang = "en" if pip_lang_choice == "EN" else "zh"

        render_companion_body(engine, notes_store, st.session_state.lang, compact=True)
        return

    # ==========================================
    # 左侧边栏：语言切换 + 防剧透进度锁 + 已排除雷区
    # ==========================================
    with st.sidebar:
        lang_choice = st.radio(
            I18N[st.session_state.lang]["lang_label"],
            options=["English", "中文"],
            index=0 if st.session_state.lang == "en" else 1,
            horizontal=True,
        )
        st.session_state.lang = "en" if lang_choice == "English" else "zh"
        lang = st.session_state.lang
        t = I18N[lang]

        st.divider()
        st.markdown(t["sidebar_title"])
        st.caption(t["sidebar_caption"])

        # --- 1. 防剧透进度锁（由 ENABLE_SPOILER_LOCK 总开关控制）---
        if ENABLE_SPOILER_LOCK:
            st.markdown(t["lock_heading"])
            progress = st.session_state.watched_progress
            if progress:
                for title_zh, sec in list(progress.items()):
                    col_l, col_r = st.columns([4, 1])
                    with col_l:
                        disp = html.escape(display_movie_name(title_zh, lang))
                        st.markdown(
                            f'<div class="lock-badge">{disp} ≤ {fmt_seconds(sec)}</div>',
                            unsafe_allow_html=True,
                        )
                    with col_r:
                        if st.button("×", key=f"unlock_{title_zh}", help=t["unlock_help"]):
                            del st.session_state.watched_progress[title_zh]
                            st.rerun()
            else:
                st.markdown(
                    f'<div class="sidebar-card" style="color:#8B9AB5;font-size:0.83rem;">{t["lock_empty"]}</div>',
                    unsafe_allow_html=True,
                )

            with st.expander(t["lock_expander"], expanded=False):
                movie_options = [m[0] for m in MOVIES_CATALOG]
                selected_movie = st.selectbox(
                    t["select_movie"],
                    movie_options,
                    format_func=lambda zh: f"{ZH_TO_EN[zh]} ({zh})" if lang == "en" else f"{zh} ({ZH_TO_EN[zh]})",
                    key="sel_lock_movie",
                )
                custom_movie = st.text_input(
                    t["custom_movie_input"],
                    placeholder=t["custom_movie_ph"],
                    key="custom_lock_movie",
                )
                target_movie = custom_movie.strip() or selected_movie
                lock_mode = st.radio(
                    t["lock_mode_label"],
                    options=[t["lock_mode_min"], t["lock_mode_ep"]],
                    horizontal=True,
                    key="lock_mode_radio",
                )
                if lock_mode == t["lock_mode_min"]:
                    max_min = dict((m[0], m[2]) for m in MOVIES_CATALOG).get(target_movie, 240)
                    locked_min = st.slider(t["watched_min"], min_value=5, max_value=max_min, value=45, step=5)
                    lock_val: float | str = float(locked_min * 60)
                else:
                    ep_str = st.text_input(t["ep_input_label"], value="S1E4", key="ep_lock_input").strip().upper()
                    lock_val = ep_str or "S1E1"
                if st.button(t["enable_lock"], use_container_width=True):
                    st.session_state.watched_progress[target_movie] = lock_val
                    st.rerun()

            st.divider()

        # --- 2. 已排除雷区 ---
        st.markdown(t["dislikes_heading"])
        dislikes = st.session_state.dislikes
        if dislikes:
            chips_html = "".join(f'<span class="dislike-chip">{html.escape(d)}</span>' for d in dislikes)
            st.markdown(f'<div style="margin-bottom:0.5rem;">{chips_html}</div>', unsafe_allow_html=True)
            if st.button(t["clear_dislikes"], use_container_width=True):
                st.session_state.dislikes = []
                st.rerun()
        else:
            st.markdown(
                f'<div class="sidebar-card" style="color:#8B9AB5;font-size:0.83rem;">{t["dislikes_empty"]}</div>',
                unsafe_allow_html=True,
            )

        new_dislike = st.text_input(
            "dislike_input",
            placeholder=t["dislike_placeholder"],
            label_visibility="collapsed",
        )
        if st.button(t["add_dislike"], use_container_width=True) and new_dislike.strip():
            tag = new_dislike.strip()
            if tag not in st.session_state.dislikes:
                st.session_state.dislikes.append(tag)
            st.rerun()

        st.divider()

        # --- 3. 边聊边学上传面板 + 监控状态（片库清单已隐藏，后台检索与热入库照常工作）---

        os_on = is_opensubtitles_configured()
        if lang == "en":
            st.caption(f"Auto-Learn Subtitles: {'OpenSubtitles Ready' if os_on else 'Add OPENSUBTITLES_API_KEY in .env'}")
        else:
            st.caption(f"边聊边学字幕：{'OpenSubtitles 已就绪' if os_on else '需在 .env 配置 OPENSUBTITLES_API_KEY'}")

        with st.expander("Upload .srt to Learn Live" if lang == "en" else "手动上传 .srt 实时学习新片", expanded=False):
            up_title = st.text_input(
                "Movie / TV Title" if lang == "en" else "片名 / 剧名",
                placeholder="e.g. Tenet" if lang == "en" else "如：信条",
                key="upload_srt_title",
            )
            up_file = st.file_uploader(
                "Choose .srt file" if lang == "en" else "选择 .srt 字幕文件",
                type=["srt"],
                key="upload_srt_file",
            )
            if st.button("实时切片并入库" if lang == "zh" else "Index .srt Live", use_container_width=True):
                if up_file and up_title.strip():
                    save_p = Path("data/subtitles") / f"upload_{up_file.name}"
                    save_p.parent.mkdir(parents=True, exist_ok=True)
                    save_p.write_bytes(up_file.getvalue())
                    with st.spinner("正在切分并增量向量化入库..." if lang == "zh" else "Chunking & indexing live..."):
                        added = engine.ingest_subtitle_file(
                            save_p,
                            {"tmdb_id": abs(hash(up_title.strip())) % 10**7, "title_zh": up_title.strip(), "title_en": up_title.strip()},
                        )
                    if added > 0:
                        st.success(f"已学会《{up_title.strip()}》（新增 {added} 条切片）！")
                        st.rerun()
                    else:
                        st.info("该片已在库中或字幕为空。")

        lf_on = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
        st.caption(f"{t['langfuse_label']}{t['langfuse_on'] if lf_on else t['langfuse_off']}")

        if st.button(
            "Open Watch Companion" if lang == "en" else "打开伴看小窗（进度问答+笔记）",
            use_container_width=True,
            type="primary",
            key="sidebar_companion_btn",
        ):
            show_watch_companion(engine, notes_store, lang)

        if st.button(t["new_session"], use_container_width=True):
            st.session_state.thread_id = f"ui_session_{uuid.uuid4().hex[:8]}"
            st.session_state.messages = []
            st.session_state.watched_progress = {}
            st.session_state.dislikes = []
            st.rerun()

    # ==========================================
    # 主区域：影院风 Hero 头部 + 快捷示例 + 对话流
    # ==========================================
    pills_html = "".join(f'<span class="cine-pill">{html.escape(p)}</span>' for p in t["pills"])
    st.markdown(
        f"""
        <div class="cine-hero">
            <h1 class="cine-hero-title">{html.escape(t["hero_title"])}</h1>
            <div class="cine-hero-sub">{html.escape(t["hero_sub"])}</div>
            <div class="ticker-rule"></div>
            <div class="cine-pill-row">{pills_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 伴看小窗快捷入口条（同时提供：1. 全局始终置顶 PiP 窗口；2. 页内弹窗）
    comp_col1, comp_col2, comp_col3 = st.columns([2.1, 1.65, 1.1])
    with comp_col1:
        st.caption(
            "Watching on YouTube / Netflix? Pop out an always-on-top Watch Companion window!"
            if lang == "en"
            else "正在 YouTube / 其他平台看片？弹出「全局置顶小窗」，切到任何网页都常驻最前！"
        )
    with comp_col2:
        render_pip_popout_button(lang)
    with comp_col3:
        if st.button(
            "In-Page Modal" if lang == "en" else "页内小窗",
            use_container_width=True,
            key="hero_companion_btn",
        ):
            show_watch_companion(engine, notes_store, lang)

    # 欢迎态快捷提问按钮
    if not st.session_state.messages:
        st.markdown(t["quick_heading"])
        q_cols = st.columns(2)
        for idx, text in enumerate(t["quick_prompts"]):
            with q_cols[idx % 2]:
                if st.button(text, use_container_width=True, key=f"quick_{lang}_{idx}"):
                    st.session_state.pending_prompt = text
                    st.rerun()

    # 渲染历史对话
    for msg in st.session_state.messages:
        avatar = None
        with st.chat_message(msg["role"], avatar=avatar):
            if msg["role"] == "assistant" and msg.get("meta"):
                render_meta_bar(msg["meta"], lang)
            if msg["role"] == "assistant":
                render_answer_with_mermaid(msg["content"], lang)
            else:
                st.markdown(msg["content"])
            if msg["role"] == "assistant" and msg.get("evidence"):
                render_evidence_cards(msg["evidence"], lang)

    # 获取用户输入（支持底部输入框或快捷按钮）
    user_input = st.chat_input(t["chat_placeholder"])
    if not user_input and st.session_state.pending_prompt:
        user_input = st.session_state.pending_prompt
        st.session_state.pending_prompt = None

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            with st.spinner(t["spinner"]):
                t0 = time.perf_counter()
                config = {
                    "configurable": {"thread_id": st.session_state.thread_id},
                    "callbacks": get_langfuse_callbacks(),
                }
                result = app.invoke(
                    {
                        "user_query": user_input,
                        "language": lang,
                        "watched_progress": dict(st.session_state.watched_progress),
                        "dislikes": list(st.session_state.dislikes),
                    },
                    config=config,
                )
                latency = time.perf_counter() - t0
                if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
                    get_client().flush()

            # 把对话中提取出的最新进度锁与雷区同步回左侧边栏
            st.session_state.watched_progress = dict(result.get("watched_progress") or {})
            st.session_state.dislikes = list(result.get("dislikes") or [])

            answer = result.get("final_answer") or result.get("draft_answer") or t["fallback_err"]
            evidence = result.get("evidence") or []
            meta = {
                "intent": result.get("intent", "vibe"),
                "rewrite_count": result.get("rewrite_count", 0),
                "learned_movie": result.get("learned_movie", ""),
                "latency": latency,
            }

            render_meta_bar(meta, lang)
            render_answer_with_mermaid(answer, lang)
            render_evidence_cards(evidence, lang)

            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": answer,
                    "evidence": evidence,
                    "meta": meta,
                }
            )
            st.rerun()


if __name__ == "__main__":
    main()
