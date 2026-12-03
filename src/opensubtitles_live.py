import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

OPENSUBTITLES_BASE_URL = "https://api.opensubtitles.com/api/v1"
USER_AGENT = "ClipOracle v1.0"


def is_opensubtitles_configured() -> bool:
    return bool(os.getenv("OPENSUBTITLES_API_KEY", "").strip())


def _get_headers() -> dict | None:
    api_key = os.getenv("OPENSUBTITLES_API_KEY", "").strip()
    if not api_key:
        return None
    return {
        "Api-Key": api_key,
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "_", name).strip("_")
    return cleaned[:48] or "movie"


def download_subtitle_for_movie(
    tmdb_id: int | str,
    title_en: str,
    title_zh: str = "",
    media_type: str = "movie",
    save_dir: Path = Path("data/subtitles"),
) -> Path | None:
    """
    通过 OpenSubtitles REST API v1 自动按 TMDB ID / 片名搜索并下载最佳 .srt 字幕。
    返回保存后的本地 .srt 路径；若未配置 API Key 或未找到字幕则返回 None。
    """
    headers = _get_headers()
    if not headers:
        return None

    # 清洗 tmdb_id（兼容 'movie_27205' 或纯数字 27205）
    raw_id_str = str(tmdb_id)
    numeric_id = int(re.sub(r"\D+", "", raw_id_str)) if re.search(r"\d+", raw_id_str) else None

    params: dict[str, str | int] = {
        "languages": "en,zh-cn,zh-tw",
        "order_by": "download_count",
        "order_direction": "desc",
    }
    if numeric_id and media_type == "movie":
        params["tmdb_id"] = numeric_id
    else:
        params["query"] = title_en or title_zh

    try:
        search_resp = requests.get(
            f"{OPENSUBTITLES_BASE_URL}/subtitles",
            headers=headers,
            params=params,
            timeout=15,
        )
        search_resp.raise_for_status()
        items = search_resp.json().get("data") or []

        # 如果按 tmdb_id 没搜到，回退到按英文片名搜索
        if not items and "tmdb_id" in params and (title_en or title_zh):
            params.pop("tmdb_id", None)
            params["query"] = title_en or title_zh
            search_resp = requests.get(
                f"{OPENSUBTITLES_BASE_URL}/subtitles",
                headers=headers,
                params=params,
                timeout=15,
            )
            search_resp.raise_for_status()
            items = search_resp.json().get("data") or []

        if not items:
            print(f"⚠️ [OpenSubtitles] 未找到《{title_zh or title_en}》的可用字幕。")
            return None

        # 优先选择英文字幕（与现有切片管线一致），其次中文字幕
        chosen_file_id = None
        for lang_pref in ("en", "zh-cn", "zh-tw"):
            for it in items:
                attrs = it.get("attributes") or {}
                files = attrs.get("files") or []
                if attrs.get("language") == lang_pref and files:
                    chosen_file_id = files[0].get("file_id")
                    break
            if chosen_file_id:
                break

        if not chosen_file_id:
            first_files = (items[0].get("attributes") or {}).get("files") or []
            if first_files:
                chosen_file_id = first_files[0].get("file_id")

        if not chosen_file_id:
            return None

        # 请求下载链接
        dl_resp = requests.post(
            f"{OPENSUBTITLES_BASE_URL}/download",
            headers=headers,
            json={"file_id": chosen_file_id},
            timeout=15,
        )
        dl_resp.raise_for_status()
        dl_link = dl_resp.json().get("link")
        if not dl_link:
            return None

        # 拉取 .srt 文件内容并落盘
        srt_resp = requests.get(dl_link, timeout=20)
        srt_resp.raise_for_status()

        save_dir.mkdir(parents=True, exist_ok=True)
        id_prefix = numeric_id if numeric_id is not None else "live"
        filename = f"{id_prefix}_{_safe_filename(title_en or title_zh)}.srt"
        out_path = save_dir / filename
        out_path.write_bytes(srt_resp.content)
        print(f"📥 [OpenSubtitles] 已自动下载字幕并保存至: {out_path}")
        return out_path
    except Exception as e:
        print(f"⚠️ [OpenSubtitles] 自动下载字幕失败: {e}")
        return None
