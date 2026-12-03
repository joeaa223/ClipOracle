import os
import requests
from dotenv import load_dotenv

load_dotenv()

TMDB_BASE_URL = "https://api.themoviedb.org/3"

# TMDB 电影 + 电视剧合并类型 ID 映射表
GENRE_ID_TO_ZH = {
    # 电影 & 通用
    28: "动作",
    12: "冒险",
    16: "动画",
    35: "喜剧",
    80: "犯罪",
    99: "纪录片",
    18: "剧情",
    10751: "家庭",
    14: "奇幻",
    36: "历史",
    27: "恐怖",
    10402: "音乐",
    9648: "悬疑",
    10749: "爱情",
    878: "科幻",
    10770: "电视电影",
    53: "惊悚",
    10752: "战争",
    37: "西部",
    # 电视剧专属
    10759: "动作冒险",
    10762: "儿童",
    10763: "新闻",
    10764: "真人秀",
    10765: "科幻奇幻",
    10766: "肥皂剧",
    10767: "脱口秀",
    10768: "战争政治",
}

# 将常见的电影类型 ID 映射为电视剧兼容的类型 ID（方便 discover/tv 准确召回）
MOVIE_TO_TV_GENRE = {
    28: 10759,   # 动作 -> 动作冒险
    12: 10759,   # 冒险 -> 动作冒险
    878: 10765,  # 科幻 -> 科幻奇幻
    14: 10765,   # 奇幻 -> 科幻奇幻
    10752: 10768,  # 战争 -> 战争政治
    53: 9648,    # 惊悚 -> 悬疑
}


def _get_headers() -> dict | None:
    token = os.getenv("TMDB_READ_ACCESS_TOKEN")
    if not token:
        return None
    return {
        "accept": "application/json",
        "Authorization": f"Bearer {token}",
    }


def _format_media_item(raw: dict, media_type: str = "movie") -> dict:
    """将 TMDB 原始电影或剧集对象整理成与本地 Path B 兼容的统一卡片结构"""
    is_tv = media_type == "tv"
    genre_ids = raw.get("genre_ids") or []
    genres = [GENRE_ID_TO_ZH[gid] for gid in genre_ids if gid in GENRE_ID_TO_ZH]
    overview = (raw.get("overview") or "").strip()
    release_date = (raw.get("first_air_date") if is_tv else raw.get("release_date")) or "未知"
    title_zh = (raw.get("name") if is_tv else raw.get("title")) or (
        raw.get("original_name") if is_tv else raw.get("original_title")
    ) or "未知作品"
    title_en = (raw.get("original_name") if is_tv else raw.get("original_title")) or title_zh

    return {
        "tmdb_id": f"{'tv' if is_tv else 'movie'}_{raw.get('id')}",
        "media_type": media_type,
        "title_zh": title_zh,
        "title_en": title_en,
        "release_date": release_date,
        "genres": genres,
        "vote_average": round(float(raw.get("vote_average") or 0.0), 2),
        "doc_type": "tmdb_live",
        "source": "tmdb_live",
        "rerank_score": 1.0,
        "matched_evidence": f"[{release_date}] {overview}" if overview else f"[{release_date}] TMDB 全球实时检索命中",
    }


def search_tmdb_by_title(query: str, media_type: str = "both", limit: int = 5) -> list[dict]:
    """按片名/剧名实时搜索全球电影与电视剧（media_type: 'movie' | 'tv' | 'both'）"""
    headers = _get_headers()
    if not headers or not query.strip():
        return []

    types_to_search = ["movie", "tv"] if media_type == "both" else [media_type]
    combined: list[dict] = []

    for mtype in types_to_search:
        try:
            resp = requests.get(
                f"{TMDB_BASE_URL}/search/{mtype}",
                headers=headers,
                params={
                    "query": query.strip(),
                    "language": "zh-CN",
                    "include_adult": "false",
                    "page": 1,
                },
                timeout=10,
            )
            resp.raise_for_status()
            results = resp.json().get("results") or []
            per_limit = max(2, limit // len(types_to_search)) if media_type == "both" else limit
            combined.extend(_format_media_item(r, media_type=mtype) for r in results[:per_limit])
        except Exception as e:
            print(f"⚠️ [TMDB 实时搜索/{mtype}] 搜索失败: {e}")

    # 按评分/相关度微调排序，优先返回有简介和较高评分的结果
    return combined[:limit]


def _adapt_genres_for_tv(genre_ids: list[int] | None) -> list[int] | None:
    if not genre_ids:
        return None
    adapted = []
    for gid in genre_ids:
        mapped = MOVIE_TO_TV_GENRE.get(gid, gid)
        if mapped not in adapted:
            adapted.append(mapped)
    return adapted


def discover_tmdb_movies(
    with_genres: list[int] | None = None,
    without_genres: list[int] | None = None,
    original_language: str | None = None,
    media_type: str = "movie",
    min_vote_average: float = 7.2,
    min_vote_count: int = 200,
    limit: int = 6,
) -> list[dict]:
    """按类型、避雷类型、语言、评分实时发现全球高分电影或电视剧（media_type: 'movie' | 'tv' | 'both'）"""
    headers = _get_headers()
    if not headers:
        return []

    types_to_query = ["movie", "tv"] if media_type == "both" else [media_type]
    all_items: list[dict] = []

    for mtype in types_to_query:
        w_genres = _adapt_genres_for_tv(with_genres) if mtype == "tv" else with_genres
        wo_genres = _adapt_genres_for_tv(without_genres) if mtype == "tv" else without_genres
        v_count = min(min_vote_count, 100) if mtype == "tv" else min_vote_count

        params: dict[str, str | int | float] = {
            "language": "zh-CN",
            "sort_by": "vote_average.desc",
            "vote_count.gte": v_count,
            "vote_average.gte": min_vote_average,
            "include_adult": "false",
            "page": 1,
        }
        if w_genres:
            params["with_genres"] = ",".join(str(g) for g in w_genres)
        if wo_genres:
            params["without_genres"] = ",".join(str(g) for g in wo_genres)
        if original_language:
            params["with_original_language"] = original_language.strip().lower()

        try:
            resp = requests.get(
                f"{TMDB_BASE_URL}/discover/{mtype}",
                headers=headers,
                params=params,
                timeout=10,
            )
            resp.raise_for_status()
            results = resp.json().get("results") or []
            if not results and v_count > 30:
                params["vote_count.gte"] = 30
                params["vote_average.gte"] = 6.5
                resp = requests.get(
                    f"{TMDB_BASE_URL}/discover/{mtype}",
                    headers=headers,
                    params=params,
                    timeout=10,
                )
                resp.raise_for_status()
                results = resp.json().get("results") or []
            per_limit = max(3, limit // len(types_to_query)) if media_type == "both" else limit
            all_items.extend(_format_media_item(r, media_type=mtype) for r in results[:per_limit])
        except Exception as e:
            print(f"⚠️ [TMDB 实时发现/{mtype}] 筛选失败: {e}")

    return all_items[:limit]
