import json
import os
from pathlib import Path
import requests
from dotenv import load_dotenv

# 加载 .env 中的环境变量
load_dotenv()
TOKEN = os.getenv("TMDB_READ_ACCESS_TOKEN")

if not TOKEN:
    raise ValueError("未找到 TMDB_READ_ACCESS_TOKEN，请检查 .env 文件！")

HEADERS = {
    "accept": "application/json",
    "Authorization": f"Bearer {TOKEN}",
}

# 初始 5 部测试片单 (TMDB 电影 ID)
TEST_MOVIE_IDS = [
    27205,   # 盗梦空间 (Inception)
    157336,  # 星际穿越 (Interstellar)
    1124,    # 致命魔术 (The Prestige)
    496243,  # 寄生虫 (Parasite)
    76,      # 爱在黎明破晓前 (Before Sunrise)
]


def fetch_movie_data(movie_id: int) -> dict:
    base_url = f"https://api.themoviedb.org/3/movie/{movie_id}"

    # 1. 拉取中文基础信息（片名、简介、类型）
    zh_resp = requests.get(
        base_url, headers=HEADERS, params={"language": "zh-CN"}, timeout=15
    )
    zh_resp.raise_for_status()
    zh_data = zh_resp.json()

    # 2. 拉取英文关键词与真实影评（用于后续“抽象氛围找片”引擎）
    en_resp = requests.get(
        base_url,
        headers=HEADERS,
        params={"language": "en-US", "append_to_response": "keywords,reviews"},
        timeout=15,
    )
    en_resp.raise_for_status()
    en_data = en_resp.json()

    # 提取关键词和前 5 条较高质量的真实影评
    keywords = [kw["name"] for kw in en_data.get("keywords", {}).get("keywords", [])]
    reviews = [
        {
            "author": r.get("author"),
            "rating": r.get("author_details", {}).get("rating"),
            "content": r.get("content", "").strip(),
        }
        for r in en_data.get("reviews", {}).get("results", [])[:5]
        if r.get("content")
    ]

    return {
        "tmdb_id": movie_id,
        "title_zh": zh_data.get("title"),
        "title_en": en_data.get("title"),
        "release_date": zh_data.get("release_date"),
        "runtime": zh_data.get("runtime"),
        "vote_average": zh_data.get("vote_average"),
        "genres": [g["name"] for g in zh_data.get("genres", [])],
        "overview_zh": zh_data.get("overview"),
        "keywords": keywords,
        "reviews": reviews,
    }


def main():
    output_path = Path("data/processed/movies_tmdb.json")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    all_movies = []
    for mid in TEST_MOVIE_IDS:
        try:
            movie = fetch_movie_data(mid)
            all_movies.append(movie)
            print(
                f"✅ 已拉取《{movie['title_zh']}》({movie['title_en']}) "
                f"| 标签: {len(movie['keywords'])} 个 | 影评: {len(movie['reviews'])} 条"
            )
        except Exception as e:
            print(f"❌ 拉取 ID {mid} 失败: {e}")

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(all_movies, f, ensure_ascii=False, indent=2)

    print(f"\n🎉 全部完成！数据已保存至: {output_path}")


if __name__ == "__main__":
    main()