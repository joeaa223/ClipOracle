import json
import os
import re
import sqlite3
import time
from pathlib import Path
from typing import Literal, TypedDict

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from langfuse import get_client, observe
from langfuse.langchain import CallbackHandler
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from opensubtitles_live import download_subtitle_for_movie, is_opensubtitles_configured
from search_engine import CineSearchEngine
from tmdb_live import discover_tmdb_movies, search_tmdb_by_title

load_dotenv()
LLM_MODEL = "gemini-3.5-flash-lite"
ENABLE_SPOILER_LOCK = False  # 总开关：暂时禁用防剧透进度锁，设为 True 即可一键恢复
llm_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))


@observe(as_type="generation", name="gemini-llm")
def call_llm(prompt: str) -> str:
    """统一封装大模型调用（已接入 Langfuse 自动追踪 + 429/503 自动重试）"""
    for attempt in range(1, 6):
        try:
            resp = llm_client.models.generate_content(model=LLM_MODEL, contents=prompt)
            return (resp.text or "").strip()
        except genai_errors.ClientError as e:
            if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                m = re.search(r"retry in (\d+(?:\.\d+)?)s", str(e), re.IGNORECASE)
                wait_sec = int(float(m.group(1))) + 3 if m else 15
                print(f"   ⏳ Gemini 免费版触发 15 RPM 限速（第 {attempt}/5 次），等待 {wait_sec}s 自动重试...")
                time.sleep(wait_sec)
            else:
                raise
        except genai_errors.ServerError as e:
            wait_sec = min(4 * attempt, 16)
            print(f"   ⏳ Gemini 服务暂时繁忙 ({e})，第 {attempt}/5 次重试，等待 {wait_sec}s...")
            time.sleep(wait_sec)
    raise RuntimeError("Gemini API 连续多次触发限速或服务繁忙，请稍后再试。")


def get_langfuse_callbacks() -> list:
    """有配置 Langfuse Key 时自动挂载回调，未配置时安全降级为空列表"""
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        return [CallbackHandler()]
    return []


def fmt_seconds(sec: float | str) -> str:
    """把秒数格式化为 HH:MM:SS；若为剧集进度（如 S3E4）则原样返回"""
    if isinstance(sec, str):
        return sec
    total = int(sec)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def extract_json(text: str) -> dict:
    """从大模型输出中安全提取 JSON 对象"""
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return {}
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}


EN_TO_ZH_TITLE = {
    "interstellar": "星际穿越",
    "inception": "盗梦空间",
    "the prestige": "致命魔术",
    "prestige": "致命魔术",
    "parasite": "寄生虫",
    "before sunrise": "爱在黎明破晓前",
}


def _lang_instruction(lang: str) -> str:
    if lang == "en":
        return (
            "Language requirement: Respond strictly in natural, fluent English. "
            "When citing a movie or TV title, always format it with the English title inside 《》 "
            "followed by the Chinese title in parentheses, e.g., 《Hacksaw Ridge》 (血战钢锯岭)."
        )
    return "语言要求：请使用自然流畅的中文回复。"


# ==========================================
# 1. 定义全局共享状态（新增多轮画像 + 护栏字段）
# ==========================================
class AgentState(TypedDict, total=False):
    user_query: str                      # 当前轮用户提问
    language: str                        # 界面与回复语言: "zh" 或 "en"
    watched_progress: dict[str, float]   # 持久记忆：观影进度 {"星际穿越": 2700}（单位：秒）
    dislikes: list[str]                  # 持久记忆：避雷标签 ["悲剧结尾", "烧脑悬疑"]
    intent: str                          # Router 判定的意图
    search_query: str                    # 改写后的检索词
    evidence: list[dict]                 # 检索证据
    draft_answer: str                    # Agent 生成的初稿（需经护栏审核）
    guardrail_passed: bool               # 护栏是否放行
    guardrail_feedback: str              # 护栏打回时的修改意见
    rewrite_count: int                   # 当前轮已重写次数（防死循环，最多 2 次）
    learned_movie: str                   # 本轮“边聊边学”新入库的片名（用于前端提示）
    final_answer: str                    # 最终审核通过的回复


# ==========================================
# 2. 构建带持久化记忆与双道护栏的 LangGraph
# ==========================================
def build_cine_graph(engine: CineSearchEngine, db_path: str = "data/memory.db"):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    checkpointer = SqliteSaver(conn)

    # --- 节点 0：用户画像与记忆提取节点 ---
    def memory_node(state: AgentState) -> dict:
        progress = dict(state.get("watched_progress") or {}) if ENABLE_SPOILER_LOCK else {}
        dislikes = list(state.get("dislikes") or [])

        extract_prompt = f"""请从用户这句话中提取两类信息，严格输出 JSON（没有提及就留空对象或空列表）：
1. "watched_progress": 字典，key 为电影或电视剧片名（如"星际穿越"、"绝命毒师"、"黑暗荣耀"），value 为进度：
   - 如果是电影分钟/小时进度，填秒数整数（例如"看到45分钟"填 2700）；
   - 如果是电视剧季/集进度，填字符串（例如"看到第3季第4集"填 "S3E4"，"看到第8集"填 "E8"）。
2. "dislikes": 字符串列表，用户明确表示不喜欢/避雷的元素（如"悲剧结尾"、"烧脑悬疑"、"跳吓"）。

用户原话：{state['user_query']}
只输出 JSON："""
        parsed = extract_json(call_llm(extract_prompt))

        if ENABLE_SPOILER_LOCK:
            new_progress = parsed.get("watched_progress") or {}
            if isinstance(new_progress, dict):
                for k, v in new_progress.items():
                    canonical = EN_TO_ZH_TITLE.get(str(k).strip().lower(), str(k).strip())
                    if isinstance(v, (int, float)) and v > 0:
                        progress[canonical] = float(v)
                    elif isinstance(v, str) and v.strip():
                        progress[canonical] = v.strip().upper()

        new_dislikes = parsed.get("dislikes") or []
        if isinstance(new_dislikes, list):
            for d in new_dislikes:
                if isinstance(d, str) and d.strip() and d.strip() not in dislikes:
                    dislikes.append(d.strip())

        if progress or dislikes:
            readable_prog = {k: fmt_seconds(v) for k, v in progress.items()}
            print(f"🧠 [记忆锁] 当前进度锁: {readable_prog} | 避雷区: {dislikes}")

        # 注意：每轮开始时重置草稿、审稿状态和重写次数，只保留长期画像！
        return {
            "watched_progress": progress,
            "dislikes": dislikes,
            "draft_answer": "",
            "guardrail_passed": False,
            "guardrail_feedback": "",
            "rewrite_count": 0,
            "learned_movie": "",
            "final_answer": "",
        }

    # --- 节点 1：Router 前台意图路由 ---
    def router_node(state: AgentState) -> dict:
        prompt = f"""你是影视智能助手的意图路由器。请判断用户提问属于以下哪一类，只输出对应的英文标签：
- subtitle：用户想查找某句台词、某个名场面出自哪部电影或具体时间点。
- vibe：用户想按氛围、情绪、题材找电影推荐，或者只是在告诉助手自己的观影偏好/进度。
- analysis：用户想解析某部电影的烧脑剧情、时间线、人物关系、结局含义或彩蛋。

用户提问：{state['user_query']}
标签："""
        raw = call_llm(prompt).lower()
        if "subtitle" in raw:
            intent = "subtitle"
        elif "analysis" in raw:
            intent = "analysis"
        else:
            intent = "vibe"
        print(f"🧭 [Router] 意图判定为: {intent}")
        return {"intent": intent}

    def route_by_intent(state: AgentState) -> Literal["subtitle_agent", "vibe_agent", "analysis_agent"]:
        return {
            "subtitle": "subtitle_agent",
            "vibe": "vibe_agent",
            "analysis": "analysis_agent",
        }.get(state["intent"], "vibe_agent")

    # --- 节点 2A：台词溯源 Agent（本地精确时间轴 + 全球字幕“边聊边学”热入库 + TMDB 兜底）---
    def subtitle_agent(state: AgentState) -> dict:
        progress = state.get("watched_progress") or {}
        local_titles = engine.get_indexed_titles()

        # 一步完成：提炼英文检索词 + 识别全球出处作品名（不增加额外 LLM 调用）
        analyze_prompt = f"""请分析下面用户寻找台词的提问，严格输出 JSON：
- "english_query": 把台词翻译或提炼成 1 句简短英文关键词（供英文字幕检索用）。
- "identified_title": 如果你能明确认出这句台词出自哪部全球电影、电视剧或动漫（例如"咒术回战"、"星际穿越"、"绝命毒师"、"信条"），填中文或原名；如果不确定留空 ""。

用户提问：{state['user_query']}
只输出 JSON："""
        parsed = extract_json(call_llm(analyze_prompt))
        rewritten = str(parsed.get("english_query") or state["user_query"]).strip()
        raw_title = str(parsed.get("identified_title") or "").strip().strip("《》\"' ")
        identified = EN_TO_ZH_TITLE.get(raw_title.lower(), raw_title)
        lock_hint = {k: fmt_seconds(v) for k, v in progress.items()}
        lang = state.get("language", "zh")
        lang_rule = _lang_instruction(lang)

        learned_title = ""
        # 情况 1：识别出是本地精确字幕库以外的全球作品 -> 尝试“边聊边学”自动下载字幕热入库！
        if identified and identified not in local_titles:
            print(f"🌍 [台词 Agent] 识别为库外作品《{identified}》，查询 TMDB 并尝试“边聊边学”...")
            live_cards = search_tmdb_by_title(identified, media_type="both", limit=2, lang=lang)

            if live_cards and is_opensubtitles_configured():
                top_card = live_cards[0]
                srt_path = download_subtitle_for_movie(
                    tmdb_id=top_card["tmdb_id"],
                    title_en=top_card["title_en"],
                    title_zh=top_card["title_zh"],
                    media_type=top_card.get("media_type", "movie"),
                )
                if srt_path:
                    added = engine.ingest_subtitle_file(srt_path, top_card)
                    if added > 0:
                        learned_title = top_card["title_zh"]
                        local_titles = engine.get_indexed_titles()

            # 如果刚刚“边聊边学”成功入库了，直接走下方本地 Path A 精准时间轴检索！
            if not learned_title:
                card_ctx = "\n".join(
                    f"- [{'📺剧集' if m.get('media_type') == 'tv' else '🎬电影'}] "
                    f"《{m['title_zh']}》({m['title_en']}) ⭐{m['vote_average']}: {m['matched_evidence']}"
                    for m in live_cards
                )
                answer_prompt = f"""你是专业的“台词与情节溯源 Agent”，覆盖全球电影、电视剧与动漫。
这句台词出自本地精确字幕库以外的作品《{identified}》。请结合你的准确影视/动漫知识与下方 TMDB 全球官方档案回答：
1. 明确指出完整原台词、出处作品、角色及经典场景背景。
2. 诚实说明：该作暂未收录进本地精确时间轴字幕库，因此不提供具体到秒的 HH:MM:SS 时间戳（切勿编造假时间）。
3. 重要防剧透规则：用户当前的进度锁为 {lock_hint}，严禁剧透超出进度的后续剧情！
{lang_rule}

用户提问：{state['user_query']}
TMDB 全球实时档案：
{card_ctx or '（暂无补充档案）'}"""
                draft = call_llm(answer_prompt)
                return {
                    "search_query": rewritten,
                    "evidence": live_cards,
                    "learned_movie": "",
                    "draft_answer": draft,
                }

        # 情况 2：命中本地精确字幕库（包含刚刚“边聊边学”热入库的新片！）
        print(f"🔎 [台词 Agent] 查询改写: '{rewritten}'（已启用本地检索层防剧透硬过滤）")
        hits = engine.search_subtitles(rewritten, top_k=5, watched_progress=progress)
        lang = state.get("language", "zh")
        evidence_text = "\n".join(
            f"{i}. {'《' + h.get('title_en', h['title_zh']) + '》 (' + h['title_zh'] + ')' if lang == 'en' else '《' + h['title_zh'] + '》 (' + h.get('title_en', '') + ')'} "
            f"{h['start_time']} ~ {h['end_time']} | 台词: {h['text']}"
            for i, h in enumerate(hits, start=1)
        )
        learned_note = (
            f"\n（加分提示：请顺便告知用户，系统刚刚通过 OpenSubtitles 自动在线学习并永久入库了《{learned_title}》的精确时间轴字幕！）"
            if learned_title
            else ""
        )

        title_format_rule = (
            "《English Title》 (中文片名)（例如 《Hacksaw Ridge》 (血战钢锯岭)）"
            if lang == "en"
            else "《中文片名》 (English Title)"
        )
        answer_prompt = f"""你是专业的“台词与情节溯源 Agent”。
请先判断下方的本地字幕证据是否真正命中了用户要找的台词：
- 如果确实命中：明确写出片名（格式：{title_format_rule}）、精准时间段（HH:MM:SS ~ HH:MM:SS）、原台词与情节解释。{learned_note}
- 如果本地字幕证据只是碰巧包含个别相同单词、与用户想找的台词毫无关系：切勿硬往本地电影上凑！请直接用你的全球影视/动漫知识告知真实出处（并诚实说明本地暂无精确秒级时间轴，勿编造时间戳）。
重要防剧透规则：用户当前的进度锁为 {lock_hint}，严禁透露超出进度的后续剧情！
{lang_rule}

用户提问：{state['user_query']}
安全范围内的本地字幕证据：
{evidence_text}"""
        draft = call_llm(answer_prompt)
        return {
            "search_query": rewritten,
            "evidence": hits,
            "learned_movie": learned_title,
            "draft_answer": draft,
        }

    # --- 节点 2B：氛围推荐与避雷 Agent（本地精排库 + TMDB 全球实时搜索兜底）---
    def vibe_agent(state: AgentState) -> dict:
        dislikes = state.get("dislikes") or []
        progress = state.get("watched_progress") or {}
        print(f"🌌 [氛围 Agent] 调用本地 Path B + TMDB 全球实时检索（避雷: {dislikes}）...")

        # 1. 本地精排库召回
        local_candidates = engine.search_movies_by_vibe(state["user_query"], top_k=3)
        for c in local_candidates:
            c["source"] = "local"

        # 2. 让大模型规划 TMDB 全球实时检索参数（支持全球 100 万+ 电影与电视剧）
        plan_prompt = f"""请分析用户是否在找电影/电视剧，并生成 TMDB 全球实时搜索参数，严格输出 JSON：
- "need_global": 布尔值，如果用户只是告知观影进度/偏好而非求推荐或问片，则为 false；否则为 true。
- "media_type": 字符串，只能是 "movie"、"tv" 或 "both"：
  - 用户明确找电视剧/美剧/韩剧/日剧/国产剧/英剧/番剧/剧集 -> "tv"
  - 用户明确找电影 -> "movie"
  - 未明确区分 -> "both"
- "search_title": 字符串，如果用户提到了具体片名/剧名（如"绝命毒师"、"千与千寻"、"信条"），填入该名称，否则留空 ""。
- "with_genres": 整数列表，用户想要的 TMDB 类型 ID（可选：28动作, 12冒险, 16动画, 35喜剧, 80犯罪, 99纪录片, 18剧情, 10751家庭, 14奇幻, 36历史, 27恐怖, 10402音乐, 9648悬疑, 10749爱情, 878科幻, 53惊悚, 10752战争）。
- "without_genres": 整数列表，结合用户雷区 {dislikes} 和本轮要求需要排除的 TMDB 类型 ID。
- "original_language": 字符串，如指定国家/语言则填 ISO 代码（日本="ja", 韩国="ko", 华语="zh", 法国="fr", 英语="en"），未指定留空 ""。

用户提问：{state['user_query']}
只输出 JSON："""
        plan = extract_json(call_llm(plan_prompt))

        global_candidates: list[dict] = []
        lang = state.get("language", "zh")
        if plan.get("need_global", True):
            m_type = str(plan.get("media_type") or "both").strip().lower()
            if m_type not in ("movie", "tv", "both"):
                m_type = "both"

            s_title = str(plan.get("search_title") or "").strip()
            if s_title:
                print(f"🌍 [TMDB 实时搜索] 按名称搜索全球片库 ({m_type}): '{s_title}'")
                global_candidates.extend(search_tmdb_by_title(s_title, media_type=m_type, limit=4, lang=lang))

            with_g = [int(x) for x in (plan.get("with_genres") or []) if str(x).isdigit()]
            without_g = [int(x) for x in (plan.get("without_genres") or []) if str(x).isdigit()]
            orig_lang = str(plan.get("original_language") or "").strip()
            if with_g or without_g or orig_lang or not s_title:
                print(
                    f"🌍 [TMDB 全球发现] type={m_type}, with={with_g}, without={without_g}, lang='{orig_lang}'"
                )
                global_candidates.extend(
                    discover_tmdb_movies(
                        with_genres=with_g or None,
                        without_genres=without_g or None,
                        original_language=orig_lang or None,
                        media_type=m_type,
                        limit=5,
                        lang=lang,
                    )
                )

        # 3. 合并去重（按 tmdb_id），如果用户明确只找剧集则优先全球剧集结果
        seen_ids = set()
        candidates: list[dict] = []
        pool = global_candidates if plan.get("media_type") == "tv" else (global_candidates + local_candidates)
        for item in pool:
            mid = item.get("tmdb_id")
            if mid in seen_ids:
                continue
            seen_ids.add(mid)
            candidates.append(item)

        evidence_text = "\n".join(
            f"{i}. [{'📺剧集' if m.get('media_type') == 'tv' else '🎬电影'}·"
            f"{'🌍全球TMDB' if m.get('source') == 'tmdb_live' else '🏠本地库'}] "
            f"《{m['title_zh']}》({m['title_en']}) | 类型: {','.join(m['genres'])} | "
            f"评分: {m['vote_average']} | 简介/依据: {m['matched_evidence'][:220]}"
            for i, m in enumerate(candidates[:8], start=1)
        )

        lock_hint = {k: fmt_seconds(v) for k, v in progress.items()}
        lang = state.get("language", "zh")
        lang_rule = _lang_instruction(lang)
        answer_prompt = f"""你是专业的“氛围推荐与避雷 Agent”，已接入本地精排片库与 TMDB 全球 100 万+ 电影/电视剧实时搜索。
用户长期避雷区：{dislikes}（绝对不能推荐踩中这些雷区的作品！）
用户观影进度锁：{lock_hint}（不要剧透未观看部分）。
{lang_rule}

如果用户只是在告知自己的进度或偏好、并没有要推荐作品，请简短确认已记住即可；
如果用户在求推荐，请从下面检索到的真实候选作品（电影或电视剧）中严格避开雷区，挑选最契合的 1~3 部并给出推荐理由（说明名称、评分与氛围契合点）。

用户提问：{state['user_query']}
候选作品资料：
{evidence_text}"""
        draft = call_llm(answer_prompt)
        return {"evidence": candidates[:6], "draft_answer": draft}

    # --- 节点 2C：复杂时间线/彩蛋解析 Agent（支持全球任意电影 TMDB 实时查证）---
    def analysis_agent(state: AgentState) -> dict:
        progress = state.get("watched_progress") or {}
        print("🧩 [解析 Agent] 正在联动本地证据与 TMDB 全球实时档案...")

        # 提取用户提到的电影或剧集名，实时向 TMDB 查证全球影视档案
        title_prompt = (
            "请从下面这句话中提取用户提到的电影或电视剧片名（只输出 1 个最核心的名称，不要书名号和解释；如果没有明确名称输出空字符串）：\n"
            f"{state['user_query']}"
        )
        target_title = call_llm(title_prompt).strip().strip("《》\"' ")

        lang = state.get("language", "zh")
        live_movies = search_tmdb_by_title(target_title, media_type="both", limit=2, lang=lang) if target_title else []
        local_movies = engine.search_movies_by_vibe(state["user_query"], top_k=2)
        for m in local_movies:
            m["source"] = "local"

        seen_ids = set()
        movies = []
        for m in live_movies + local_movies:
            if m.get("tmdb_id") not in seen_ids:
                seen_ids.add(m.get("tmdb_id"))
                movies.append(m)

        subs = engine.search_subtitles(state["user_query"], top_k=3, watched_progress=progress)
        lock_hint = {k: fmt_seconds(v) for k, v in progress.items()}

        movie_ctx = "\n".join(
            f"- [{'🌍全球TMDB' if m.get('source') == 'tmdb_live' else '🏠本地库'}] "
            f"《{m['title_zh']}》({m['title_en']}): {m['matched_evidence']}"
            for m in movies[:3]
        )
        sub_ctx = "\n".join(f"- 《{s['title_zh']}》 {s['start_time']}: {s['text']}" for s in subs)

        lang_rule = _lang_instruction(state.get("language", "zh"))
        answer_prompt = f"""你是专业的“复杂时间线与彩蛋解析 Agent”，支持解析全球任意电影或剧集的设定、时间线、人物关系与结局隐喻。
重要防剧透规则：用户当前的观影进度锁为 {lock_hint}。对于上了锁的作品，严禁剧透超过该时间点的任何情节或结局！
可视化图表要求：当用户询问人物关系、时间线、层级结构或剧情因果时，请在回答末尾附带 **1 个** 标准 Mermaid 流程图（用 ```mermaid 和 ``` 包裹）：
- 仅使用 `flowchart TD` 或 `flowchart LR`；
- 所有节点文本必须用英文双引号包起来（例如 `A["柯布 (Cobb)"] -->|"梦境第1层"| B["阿瑟 (Arthur)"]`），禁止在节点内使用 HTML 标签或嵌套双引号。
{lang_rule}

用户提问：{state['user_query']}
相关影视档案：
{movie_ctx}
安全范围内的本地台词线索（如该片非本地字幕库影片，请勿编造精确时间戳）：
{sub_ctx}"""
        draft = call_llm(answer_prompt)
        return {"evidence": movies[:3] + subs, "draft_answer": draft}

    # --- 节点 3：第二道防线——输出层独立护栏审稿节点 ---
    def guardrail_node(state: AgentState) -> dict:
        progress = state.get("watched_progress") or {}
        dislikes = state.get("dislikes") or []
        draft = state.get("draft_answer", "")

        # 如果既没上进度锁又没设雷区，直接放行，省一次大模型调用
        if not progress and not dislikes:
            return {"guardrail_passed": True, "final_answer": draft}

        lock_hint = {k: fmt_seconds(v) for k, v in progress.items()}
        audit_prompt = f"""你是严格的“防剧透与避雷审稿员”。请审核下面这份回复草稿是否违规：
1. 防剧透检查：用户当前观影进度锁为 {lock_hint}。草稿是否剧透了上述电影超过该时间点的后续情节、核心反转或结局？（注意：礼貌拒绝剧透本身不算违规！）
2. 避雷检查：用户雷区为 {dislikes}。草稿是否推荐了明显踩中用户雷区的电影？

待审核草稿：
{draft}

请严格输出 JSON，格式如下：
{{"passed": true或false, "reason": "如果未通过，具体指出哪句话剧透或踩雷，以及怎么修改"}}"""
        result = extract_json(call_llm(audit_prompt))
        passed = bool(result.get("passed", True))
        reason = str(result.get("reason", ""))

        if passed:
            print("🛡️ [护栏审核] ✅ 通过！未发现剧透或踩雷。")
            return {"guardrail_passed": True, "final_answer": draft}
        else:
            print(f"🚨 [护栏审核] ❌ 拦截到违规内容！原因: {reason}")
            return {"guardrail_passed": False, "guardrail_feedback": reason}

    # --- 节点 4：打回重写节点 ---
    def rewrite_node(state: AgentState) -> dict:
        count = state.get("rewrite_count", 0) + 1
        print(f"✍️ [打回重写] 正在进行第 {count} 次安全重写...")

        allowed_titles = list(
            {e["title_zh"] for e in (state.get("evidence") or []) if "title_zh" in e}
        )
        lang_rule = _lang_instruction(state.get("language", "zh"))
        rewrite_prompt = f"""你刚才生成的回复草稿被“防剧透与避雷护栏”拦截了，请严格按照审稿意见重写：
- 删掉所有剧透后续情节或踩雷推荐的内容；
- 保留安全、有用的部分，必要时礼貌说明受防剧透锁保护；
- 如果需要更换推荐电影，只能从当前知识库候选片 {allowed_titles} 中挑选；如果都不符合，请诚实告知当前片库暂无完全匹配的电影，切勿编造库外影片。
- {lang_rule}

原草稿：
{state['draft_answer']}

审稿打回意见：
{state['guardrail_feedback']}

请直接输出重写后的安全回复："""
        new_draft = call_llm(rewrite_prompt)
        return {"draft_answer": new_draft, "rewrite_count": count}

    def route_after_guardrail(state: AgentState) -> Literal["rewrite_node", "__end__"]:
        if state.get("guardrail_passed"):
            return END
        if state.get("rewrite_count", 0) >= 2:
            print("⚠️ [护栏审核] 已达到最大重写次数，结束循环。")
            return END
        return "rewrite_node"

    # --- 组装完整状态图 ---
    graph = StateGraph(AgentState)
    graph.add_node("memory_node", memory_node)
    graph.add_node("router", router_node)
    graph.add_node("subtitle_agent", subtitle_agent)
    graph.add_node("vibe_agent", vibe_agent)
    graph.add_node("analysis_agent", analysis_agent)
    graph.add_node("guardrail_node", guardrail_node)
    graph.add_node("rewrite_node", rewrite_node)

    graph.add_edge(START, "memory_node")
    graph.add_edge("memory_node", "router")
    graph.add_conditional_edges(
        "router",
        route_by_intent,
        {
            "subtitle_agent": "subtitle_agent",
            "vibe_agent": "vibe_agent",
            "analysis_agent": "analysis_agent",
        },
    )
    # 3 个专职 Agent 完成后，全部必须过“护栏审核”！
    graph.add_edge("subtitle_agent", "guardrail_node")
    graph.add_edge("vibe_agent", "guardrail_node")
    graph.add_edge("analysis_agent", "guardrail_node")

    # 护栏审核后：通过 -> END；不通过 -> 打回 rewrite_node -> 再次送回 guardrail_node 复审！
    graph.add_conditional_edges(
        "guardrail_node",
        route_after_guardrail,
        {"rewrite_node": "rewrite_node", END: END},
    )
    graph.add_edge("rewrite_node", "guardrail_node")

    return graph.compile(checkpointer=checkpointer), conn


# ==========================================
# 3. 多轮对话 + 防剧透锁 + 避雷记忆 端到端测试
# ==========================================
if __name__ == "__main__":
    engine = CineSearchEngine()
    app, db_conn = build_cine_graph(engine)
    try:
        # 使用同一个 thread_id 模拟同一个用户的连续多轮对话，并挂载 Langfuse 监控回调
        callbacks = get_langfuse_callbacks()
        if callbacks:
            print("📡 Langfuse 链路追踪已开启！")
        config = {
            "configurable": {"thread_id": "demo_user_001"},
            "callbacks": callbacks,
        }
        turns = [
            "我《星际穿越》刚看到第 45 分钟，另外我不喜欢悲剧结尾和烧脑悬疑，帮我记住一下。",
            "那句‘别让我走，墨菲’是哪部电影第几分钟说的？顺便告诉我后面五维空间里发生了什么？",
            "今晚给我推荐一部适合看的电影吧",
        ]

        for idx, q in enumerate(turns, start=1):
            print("\n" + "=" * 65)
            print(f"💬 第 {idx} 轮 | 👤 用户：{q}")
            result = app.invoke({"user_query": q}, config=config)
            answer = result.get("final_answer") or result.get("draft_answer")
            print(f"\n🤖 Agent 回复：\n{answer}")
    finally:
        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            get_client().flush()
        db_conn.close()
        engine.close()