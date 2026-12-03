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

# 确保从项目根目录运行 `streamlit run src/app.py` 时能正常导入 src 下模块
SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from agent_graph import ENABLE_SPOILER_LOCK, build_cine_graph, fmt_seconds, get_langfuse_callbacks
from opensubtitles_live import is_opensubtitles_configured
from search_engine import get_shared_engine

load_dotenv()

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
        "lang_label": "🌐 界面语言 / Language",
        "sidebar_title": "### 🎛️ 影迷偏好与片库",
        "sidebar_caption": "在对话中说出雷区会自动同步到这里，也可以手动添加或上传字幕。",
        "lock_heading": "#### 🔒 防剧透进度锁",
        "lock_empty": "暂无进度锁（自由剧透模式）。可在下方添加，或直接在聊天里说“我《星际穿越》刚看到45分钟”。",
        "lock_expander": "➕ 手动添加/更新进度锁",
        "select_movie": "选择电影",
        "watched_min": "已看到第几分钟",
        "enable_lock": "🔒 启用防剧透锁",
        "unlock_help": "解除防剧透锁",
        "dislikes_heading": "#### 🚫 已排除雷区",
        "dislikes_empty": "暂未设置避雷标签（例如：悲剧结尾、烧脑悬疑、跳吓）。",
        "clear_dislikes": "清空全部雷区",
        "dislike_placeholder": "输入如：悲剧结尾",
        "add_dislike": "➕ 加入避雷区",
        "catalog_heading": "#### 🌍 全球实时片库 + 本地精排（5 部字幕）",
        "langfuse_label": "📡 Langfuse 链路追踪：",
        "langfuse_on": "🟢 已连接",
        "langfuse_off": "⚪ 未配置",
        "new_session": "🔄 开启全新会话",
        "hero_title": "🎬 ClipOracle · 影迷多智能体助手",
        "hero_sub": "TMDB 全球电影与电视剧实时搜索 · 本地精准台词时间轴 · 全球字幕边聊边学",
        "pills": [
            "🌍 TMDB 全球电影 + 剧集实时检索",
            "⚡ BM25 + Qdrant + RRF 台词溯源",
            "🧠 全球字幕边聊边学热入库",
            "📡 Langfuse 全链路可观测",
        ],
        "quick_heading": "##### ✨ 点击下方示例快速体验：",
        "quick_prompts": [
            "🔎 那句‘别让我走，墨菲’是哪部电影第几分钟说的？",
            "📺 推荐几部高分悬疑美剧或韩剧，不要恐怖鬼片",
            "🧠 “Why so serious” 是哪部电影第几分钟说的？",
            "🧩 帮我解析一下《千与千寻》的核心隐喻和结局含义",
        ],
        "custom_movie_input": "或输入任意全球电影/剧集名（优先）",
        "custom_movie_ph": "如：绝命毒师 / 黑暗荣耀 / 千与千寻",
        "lock_mode_label": "进度格式",
        "lock_mode_min": "🎬 电影分钟",
        "lock_mode_ep": "📺 剧集季/集",
        "ep_input_label": "剧集进度（如 S3E4 或 E8）",
        "source_live": "🌍 TMDB 全球实时",
        "source_local": "🏠 本地精排库",
        "badge_tv": "📺 剧集",
        "badge_movie": "🎬 电影",
        "chat_placeholder": "输入模糊台词、想看的电影氛围，或告诉助手你看到第几分钟...",
        "spinner": "🧭 Router 正在分派专职 Agent 并执行防剧透护栏校验...",
        "fallback_err": "暂时未能生成回复，请重试。",
        "sub_evidence": "🎞️ 命中的字幕时间戳证据（Top-{n}）",
        "vibe_evidence": "🌌 检索到的候选电影档案（Top-{n}）",
        "guard_pass": "🛡️ 防剧透护栏已通过",
        "guard_rewrite": "✍️ 护栏触发安全重写 ×{n}",
        "intents": {
            "subtitle": "🔎 台词溯源 Agent",
            "vibe": "🌌 氛围推荐 Agent",
            "analysis": "🧩 烧脑解析 Agent",
        },
    },
    "en": {
        "lang_label": "🌐 Language / 界面语言",
        "sidebar_title": "### 🎛️ Preferences & Library",
        "sidebar_caption": "Dislikes mentioned in chat sync here automatically, or upload .srt subtitles live.",
        "lock_heading": "#### 🔒 Spoiler Progress Locks",
        "lock_empty": 'No active locks (free discussion mode). Add one below, or say "I am 45 minutes into Interstellar" in chat.',
        "lock_expander": "➕ Add / Update Progress Lock",
        "select_movie": "Select Movie",
        "watched_min": "Watched up to (minutes)",
        "enable_lock": "🔒 Enable Spoiler Lock",
        "unlock_help": "Remove spoiler lock",
        "dislikes_heading": "#### 🚫 Excluded Dislikes",
        "dislikes_empty": "No dislikes set yet (e.g., sad ending, mind-bending thriller, jump scares).",
        "clear_dislikes": "Clear All Dislikes",
        "dislike_placeholder": "e.g. sad ending",
        "add_dislike": "➕ Add Dislike",
        "catalog_heading": "#### 🌍 Global Live TMDB + Local Subtitles (5)",
        "langfuse_label": "📡 Langfuse Tracing: ",
        "langfuse_on": "🟢 Connected",
        "langfuse_off": "⚪ Not Configured",
        "new_session": "🔄 New Conversation",
        "hero_title": "🎬 ClipOracle · Multi-Agent Film Assistant",
        "hero_sub": "Live Global TMDB Films & TV Search · Precision Subtitle Timecodes · On-Demand Subtitle Learning",
        "pills": [
            "🌍 Live Global TMDB Films & TV",
            "⚡ BM25 + Qdrant + RRF Subtitle Search",
            "🧠 Auto-Learn Global Subtitles Live",
            "📡 Langfuse Full Observability",
        ],
        "quick_heading": "##### ✨ Try a quick prompt to explore:",
        "quick_prompts": [
            "🔎 Which movie and timestamp has the line 'Don't let me leave, Murph'?",
            "📺 Recommend top-rated mystery/crime TV series, no horror",
            "🧠 Which movie and timestamp has the line 'Why so serious'?",
            "🧩 Explain the core metaphors and ending of Spirited Away",
        ],
        "custom_movie_input": "Or type any global movie / TV title (optional)",
        "custom_movie_ph": "e.g. Breaking Bad / Spirited Away",
        "lock_mode_label": "Progress Format",
        "lock_mode_min": "🎬 Movie (Min)",
        "lock_mode_ep": "📺 TV (SxEy)",
        "ep_input_label": "Episode progress (e.g. S3E4 or E8)",
        "source_live": "🌍 TMDB Global Live",
        "source_local": "🏠 Local Index",
        "badge_tv": "📺 TV",
        "badge_movie": "🎬 Film",
        "chat_placeholder": "Ask about a fuzzy quote, a movie vibe, or tell me how far you've watched...",
        "spinner": "🧭 Router is dispatching a specialist Agent & running spoiler guardrails...",
        "fallback_err": "Unable to generate a response right now. Please try again.",
        "sub_evidence": "🎞️ Matched Subtitle Timecode Evidence (Top-{n})",
        "vibe_evidence": "🌌 Retrieved Candidate Film Profiles (Top-{n})",
        "guard_pass": "🛡️ Spoiler Guardrail Passed",
        "guard_rewrite": "✍️ Guardrail Safe Rewrite ×{n}",
        "intents": {
            "subtitle": "🔎 Subtitle Trace Agent",
            "vibe": "🌌 Vibe Curator Agent",
            "analysis": "🧩 Deep Analysis Agent",
        },
    },
}

INTENT_COLORS = {
    "subtitle": ("#F5B041", "rgba(245, 176, 65, 0.14)"),
    "vibe": ("#60A5FA", "rgba(96, 165, 250, 0.14)"),
    "analysis": ("#C084FC", "rgba(192, 132, 252, 0.14)"),
}

CUSTOM_CSS = """
<style>
/* 全局影院暗夜背景与顶部氛围光 */
.stApp {
    background:
        radial-gradient(circle at 18% 0%, rgba(245, 176, 65, 0.08) 0%, transparent 42%),
        radial-gradient(circle at 85% 10%, rgba(96, 165, 250, 0.07) 0%, transparent 38%),
        #0B0F17;
    color: #EAEFF7;
}

/* 侧边栏质感 */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #111623 0%, #0D111A 100%);
    border-right: 1px solid rgba(255, 255, 255, 0.07);
}

/* 顶部 Hero 招牌 */
.cine-hero {
    padding: 1.4rem 1.6rem;
    border-radius: 16px;
    background: linear-gradient(135deg, rgba(245, 176, 65, 0.10) 0%, rgba(19, 25, 38, 0.85) 55%, rgba(96, 165, 250, 0.08) 100%);
    border: 1px solid rgba(245, 176, 65, 0.22);
    margin-bottom: 1.2rem;
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.35);
}
.cine-hero-title {
    font-size: 1.85rem;
    font-weight: 800;
    letter-spacing: 0.5px;
    background: linear-gradient(90deg, #FFE29F 0%, #F5B041 55%, #FF9A76 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    margin: 0;
}
.cine-hero-sub {
    color: #A6B3C9;
    font-size: 0.92rem;
    margin-top: 0.35rem;
    margin-bottom: 0.7rem;
}
.cine-pill-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.45rem;
}
.cine-pill {
    font-size: 0.76rem;
    padding: 0.22rem 0.65rem;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(255, 255, 255, 0.10);
    color: #D1DCED;
}

/* 侧边栏状态卡片 */
.sidebar-card {
    background: rgba(255, 255, 255, 0.035);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 0.75rem 0.85rem;
    margin-bottom: 0.6rem;
}
.lock-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    padding: 0.28rem 0.65rem;
    border-radius: 8px;
    background: rgba(245, 176, 65, 0.12);
    border: 1px solid rgba(245, 176, 65, 0.35);
    color: #FAD384;
    font-size: 0.82rem;
    font-weight: 600;
    margin: 0.2rem 0;
}
.dislike-chip {
    display: inline-block;
    padding: 0.22rem 0.6rem;
    margin: 0.18rem 0.25rem 0.18rem 0;
    border-radius: 999px;
    background: rgba(239, 68, 68, 0.14);
    border: 1px solid rgba(239, 68, 68, 0.38);
    color: #FCA5A5;
    font-size: 0.78rem;
}

/* 路由与护栏元信息条 */
.meta-bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.65rem;
}
.meta-tag {
    font-size: 0.76rem;
    font-weight: 600;
    padding: 0.2rem 0.6rem;
    border-radius: 999px;
}

/* 高亮字幕时间戳卡片 */
.sub-card {
    background: linear-gradient(135deg, rgba(245, 176, 65, 0.07) 0%, rgba(20, 26, 40, 0.92) 100%);
    border: 1px solid rgba(245, 176, 65, 0.26);
    border-left: 4px solid #F5B041;
    border-radius: 10px;
    padding: 0.75rem 0.95rem;
    margin: 0.45rem 0;
}
.sub-card-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    flex-wrap: wrap;
    gap: 0.4rem;
    margin-bottom: 0.38rem;
}
.sub-title {
    font-weight: 700;
    color: #F8FAFC;
    font-size: 0.92rem;
}
.timecode-pill {
    font-family: "Consolas", "JetBrains Mono", monospace;
    font-size: 0.8rem;
    font-weight: 700;
    color: #111623;
    background: linear-gradient(90deg, #F5B041, #F7C97E);
    padding: 0.16rem 0.55rem;
    border-radius: 6px;
}
.sub-quote {
    color: #CBD5E1;
    font-size: 0.85rem;
    line-height: 1.5;
    font-style: italic;
}

/* 电影氛围推荐卡片 */
.vibe-card {
    background: linear-gradient(135deg, rgba(96, 165, 250, 0.07) 0%, rgba(20, 26, 40, 0.92) 100%);
    border: 1px solid rgba(96, 165, 250, 0.24);
    border-left: 4px solid #60A5FA;
    border-radius: 10px;
    padding: 0.75rem 0.95rem;
    margin: 0.45rem 0;
}
.vibe-score {
    font-size: 0.78rem;
    color: #93C5FD;
    background: rgba(96, 165, 250, 0.15);
    padding: 0.14rem 0.5rem;
    border-radius: 6px;
}
</style>
"""


@st.cache_resource(show_spinner="🚀 Loading ClipOracle models, hybrid indexes & LangGraph...")
def load_runtime():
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
                score_html = f"<span style='color:#94A3B8;font-size:0.76rem;'>RRF {rrf}</span>" if rrf else ""
                st.markdown(
                    f"""
                    <div class="sub-card">
                        <div class="sub-card-head">
                            <span class="sub-title">🎬 {title}</span>
                            <div style="display:flex;align-items:center;gap:0.5rem;">
                                {score_html}
                                <span class="timecode-pill">⏱ {start_t} ~ {end_t}</span>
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
                    f"<span style='font-size:0.72rem;padding:0.12rem 0.45rem;border-radius:6px;"
                    f"background:rgba(52,211,153,0.16);color:#6EE7B7;border:1px solid rgba(52,211,153,0.35);'>"
                    f"{media_icon} · {t['source_live']}</span>"
                    if is_live
                    else f"<span style='font-size:0.72rem;padding:0.12rem 0.45rem;border-radius:6px;"
                    f"background:rgba(245,176,65,0.14);color:#FAD384;border:1px solid rgba(245,176,65,0.32);'>"
                    f"{media_icon} · {t['source_local']}</span>"
                )
                if lang == "en":
                    heading = (
                        f"{title_en}"
                        if title_zh == title_en or not title_zh
                        else f"{title_en} <span style='color:#94A3B8;font-weight:400;'>({title_zh})</span>"
                    )
                else:
                    heading = (
                        f"《{title_zh}》"
                        if title_zh == title_en or not title_en
                        else f"《{title_zh}》 <span style='color:#94A3B8;font-weight:400;'>({title_en})</span>"
                    )
                st.markdown(
                    f"""
                    <div class="vibe-card">
                        <div class="sub-card-head">
                            <span class="sub-title">🎥 {heading}</span>
                            <div style="display:flex;align-items:center;gap:0.4rem;">
                                {src_badge}
                                <span class="vibe-score">⭐ {rating} · {html.escape(genres)}</span>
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
        title = "🧩 Visual Timeline & Relationship Map" if lang == "en" else "🧩 可视化时间线 / 人物关系图"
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
                            padding: 12px;
                            background: #0F1522;
                            color: #EAEFF7;
                            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
                            display: flex;
                            justify-content: center;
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
                            theme: 'dark',
                            securityLevel: 'loose',
                            themeVariables: {{
                                primaryColor: '#1E293B',
                                primaryTextColor: '#F8FAFC',
                                primaryBorderColor: '#F5B041',
                                lineColor: '#60A5FA',
                                secondaryColor: '#131926',
                                tertiaryColor: '#0B0F17',
                                edgeLabelBackground: '#131926'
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
    label = t["intents"].get(intent, "🤖 ClipOracle")
    color, bg = INTENT_COLORS.get(intent, ("#F5B041", "rgba(245,176,65,0.14)"))
    rewrites = meta.get("rewrite_count", 0)
    latency = meta.get("latency", 0.0)
    learned = meta.get("learned_movie", "")

    if rewrites > 0:
        guard_html = (
            f'<span class="meta-tag" style="color:#FBBF24;background:rgba(251,191,36,0.14);'
            f'border:1px solid rgba(251,191,36,0.35);">{t["guard_rewrite"].format(n=rewrites)}</span>'
        )
    elif ENABLE_SPOILER_LOCK:
        guard_html = (
            f'<span class="meta-tag" style="color:#34D399;background:rgba(52,211,153,0.12);'
            f'border:1px solid rgba(52,211,153,0.3);">{t["guard_pass"]}</span>'
        )
    else:
        guard_html = ""

    learned_html = ""
    if learned:
        learned_text = (
            f"🧠 Learned subtitles: {html.escape(learned)}"
            if lang == "en"
            else f"🧠 边聊边学已入库：《{html.escape(learned)}》"
        )
        learned_html = (
            f'<span class="meta-tag" style="color:#A7F3D0;background:rgba(16,185,129,0.18);'
            f'border:1px solid rgba(16,185,129,0.45);">{learned_text}</span>'
        )

    tags = [
        f'<span class="meta-tag" style="color:{color};background:{bg};border:1px solid {color}55;">{label}</span>'
    ]
    if guard_html:
        tags.append(guard_html)
    if learned_html:
        tags.append(learned_html)
    tags.append(
        f'<span class="meta-tag" style="color:#94A3B8;background:rgba(255,255,255,0.05);">⚡ {latency:.1f}s</span>'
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


def main():
    st.set_page_config(
        page_title="ClipOracle · Multi-Agent Film Assistant",
        page_icon="🎬",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(CUSTOM_CSS, unsafe_allow_html=True)
    init_session_state()

    engine, app, _ = load_runtime()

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
                            f'<div class="lock-badge">🔒 {disp} ≤ {fmt_seconds(sec)}</div>',
                            unsafe_allow_html=True,
                        )
                    with col_r:
                        if st.button("✖", key=f"unlock_{title_zh}", help=t["unlock_help"]):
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
            chips_html = "".join(f'<span class="dislike-chip">🚫 {html.escape(d)}</span>' for d in dislikes)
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
            st.caption(f"🧠 Auto-Learn Subtitles: {'🟢 OpenSubtitles Ready' if os_on else '⚪ Add OPENSUBTITLES_API_KEY in .env'}")
        else:
            st.caption(f"🧠 边聊边学字幕：{'🟢 OpenSubtitles 已就绪' if os_on else '⚪ 需在 .env 配置 OPENSUBTITLES_API_KEY'}")

        with st.expander("📥 Upload .srt to Learn Live" if lang == "en" else "📥 手动上传 .srt 实时学习新片", expanded=False):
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
            if st.button("🚀 实时切片并入库" if lang == "zh" else "🚀 Index .srt Live", use_container_width=True):
                if up_file and up_title.strip():
                    save_p = Path("data/subtitles") / f"upload_{up_file.name}"
                    save_p.parent.mkdir(parents=True, exist_ok=True)
                    save_p.write_bytes(up_file.getvalue())
                    with st.spinner("🧠 正在切分并增量向量化入库..." if lang == "zh" else "🧠 Chunking & indexing live..."):
                        added = engine.ingest_subtitle_file(
                            save_p,
                            {"tmdb_id": abs(hash(up_title.strip())) % 10**7, "title_zh": up_title.strip(), "title_en": up_title.strip()},
                        )
                    if added > 0:
                        st.success(f"✅ 已学会《{up_title.strip()}》（新增 {added} 条切片）！")
                        st.rerun()
                    else:
                        st.info("ℹ️ 该片已在库中或字幕为空。")

        lf_on = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))
        st.caption(f"{t['langfuse_label']}{t['langfuse_on'] if lf_on else t['langfuse_off']}")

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
            <div class="cine-pill-row">{pills_html}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 欢迎态快捷提问按钮
    if not st.session_state.messages:
        st.markdown(t["quick_heading"])
        q_cols = st.columns(2)
        for idx, text in enumerate(t["quick_prompts"]):
            with q_cols[idx % 2]:
                if st.button(text, use_container_width=True, key=f"quick_{lang}_{idx}"):
                    st.session_state.pending_prompt = text.split(" ", 1)[1]
                    st.rerun()

    # 渲染历史对话
    for msg in st.session_state.messages:
        avatar = "🍿" if msg["role"] == "user" else "🎬"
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
        with st.chat_message("user", avatar="🍿"):
            st.markdown(user_input)

        with st.chat_message("assistant", avatar="🎬"):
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
