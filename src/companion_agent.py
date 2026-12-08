from agent_graph import call_llm
from search_engine import CineSearchEngine
from tmdb_live import search_tmdb_by_title


def ask_watch_companion(
    engine: CineSearchEngine,
    media_title: str,
    media_type: str,
    progress_label: str,
    progress_seconds: float,
    question: str,
    history: list[dict] | None = None,
    lang: str = "en",
) -> dict:
    """
    伴看小窗核心问答引擎：
    - 若本地字幕库收录了该片，直接提取当前进度条附近 [-2分钟, +15秒] 的精确台词上下文；
    - 否则自动拉取 TMDB 实时简介作为背景；
    - 严格围绕“当前进度点及之前”解答角色动机、台词含义与剧情逻辑，不剧透后续反转与结局。
    """
    nearby_subs: list[dict] = []
    if media_type == "movie":
        nearby_subs = engine.get_subtitles_around_time(
            title=media_title,
            current_seconds=progress_seconds,
            window_before=120.0,
            window_after=15.0,
        )

    tmdb_cards = search_tmdb_by_title(media_title, media_type=media_type, limit=1, lang=lang)
    tmdb_card = tmdb_cards[0] if tmdb_cards else None

    sub_ctx = "\n".join(
        f"- [{s['start_time']} ~ {s['end_time']}] {s['text']}"
        for s in nearby_subs[:6]
    )
    tmdb_ctx = (
        f"{tmdb_card['title_en']} ({tmdb_card['title_zh']}) | ⭐{tmdb_card['vote_average']} | "
        f"{tmdb_card['matched_evidence']}"
        if tmdb_card
        else ""
    )

    recent_history = ""
    if history:
        turns = history[-4:]
        recent_history = "\n".join(
            f"{'User' if h['role'] == 'user' else 'Companion'}: {h['content'][:300]}"
            for h in turns
        )

    lang_rule = (
        "Language requirement: Respond strictly in natural, concise, spoiler-safe English."
        if lang == "en"
        else "语言要求：请使用自然、清晰、不剧透的中文回复。"
    )

    media_label = "TV Series" if media_type == "tv" else "Movie"
    prompt = f"""You are ClipOracle's live **Watch Companion** — helping a viewer who is currently watching a {media_label} on another platform (e.g., YouTube / Netflix) understand what is happening RIGHT NOW.

Target Title: {media_title} ({media_label})
Viewer's Current Progress: {progress_label}
{lang_rule}

Core Rules:
1. Directly explain the scene, character motivation, subtext, or confusing plot point at or just before **{progress_label}**.
2. Keep it engaging, clear, and concise (like a knowledgeable friend sitting next to them).
3. **Strict Spoiler Boundary**: ONLY use plot setup and clues up to **{progress_label}**. NEVER reveal later twists, future character fates, or the ending that happen after **{progress_label}**! If the answer depends on a mystery that hasn't been revealed yet, say so without spoiling it.

TMDB Overview Context:
{tmdb_ctx or '(Not fetched)'}

Exact Local Subtitle Lines Around Current Progress ({progress_label}):
{sub_ctx or '(No local subtitle lines matched around this timestamp; rely on your accurate knowledge of the film/series up to this progress point.)'}

Recent Companion Chat History:
{recent_history or '(First question in this watch session)'}

Viewer's Question Right Now:
{question}"""

    answer = call_llm(prompt)
    return {
        "answer": answer,
        "nearby_subtitles": nearby_subs[:4],
        "tmdb_card": tmdb_card,
    }
