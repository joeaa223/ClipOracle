import json
import re
from pathlib import Path

WINDOW_SIZE = 30.0  # 每个切片覆盖 30 秒
STEP_SIZE = 20.0    # 每次向前滑动 20 秒（保留 10 秒重叠，防止台词被截断）

TIME_PATTERN = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)
TAG_PATTERN = re.compile(r"<[^>]+>|\{[^}]+\}")


def read_text_with_fallback(path: Path) -> str:
    """自动兼容 UTF-8 / UTF-8-BOM / GBK / Latin-1 等常见字幕编码"""
    for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别字幕文件编码: {path}")


def to_seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def fmt_time(seconds: float) -> str:
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def parse_srt(path: Path) -> list[dict]:
    """解析 .srt 文件为带起止秒数的台词列表"""
    content = read_text_with_fallback(path).replace("\r\n", "\n")
    blocks = re.split(r"\n\s*\n", content.strip())
    entries = []

    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if len(lines) < 2:
            continue

        # 寻找包含时间轴的那一行
        time_idx = None
        match = None
        for i, line in enumerate(lines[:2]):
            m = TIME_PATTERN.search(line)
            if m:
                time_idx = i
                match = m
                break
        if not match:
            continue

        start_sec = to_seconds(*match.groups()[:4])
        end_sec = to_seconds(*match.groups()[4:])
        raw_text = " ".join(lines[time_idx + 1 :])
        clean_text = TAG_PATTERN.sub("", raw_text).strip()
        clean_text = re.sub(r"\s+", " ", clean_text)

        if clean_text:
            entries.append(
                {"start": start_sec, "end": end_sec, "text": clean_text}
            )
    return entries


def build_sliding_chunks(entries: list[dict], movie_meta: dict) -> list[dict]:
    """按 30 秒滑动窗口（10 秒重叠）聚合字幕"""
    if not entries:
        return []

    max_time = entries[-1]["end"]
    win_start = 0.0
    chunks = []
    last_text = ""

    while win_start <= max_time:
        win_end = win_start + WINDOW_SIZE
        window_items = [
            e for e in entries if win_start <= e["start"] < win_end
        ]

        if window_items:
            combined_text = " ".join(item["text"] for item in window_items)
            if combined_text != last_text:
                actual_start = window_items[0]["start"]
                actual_end = window_items[-1]["end"]
                chunks.append(
                    {
                        "chunk_id": f"{movie_meta['tmdb_id']}_{len(chunks)}",
                        "tmdb_id": movie_meta["tmdb_id"],
                        "title_zh": movie_meta["title_zh"],
                        "title_en": movie_meta["title_en"],
                        "start_seconds": round(actual_start, 2),
                        "start_time": fmt_time(actual_start),
                        "end_time": fmt_time(actual_end),
                        "text": combined_text,
                    }
                )
                last_text = combined_text

        win_start += STEP_SIZE

    return chunks


def main():
    tmdb_path = Path("data/processed/movies_tmdb.json")
    sub_dir = Path("data/subtitles")
    output_path = Path("data/processed/subtitles_chunks.json")

    movies = json.loads(tmdb_path.read_text(encoding="utf-8"))
    movie_map = {m["tmdb_id"]: m for m in movies}

    srt_files = sorted(sub_dir.glob("*.srt"))
    if not srt_files:
        print("⚠️ data/subtitles/ 目录下还没有 .srt 文件，请先放入字幕文件！")
        return

    all_chunks = []
    for srt_path in srt_files:
        prefix = srt_path.name.split("_")[0]
        if not prefix.isdigit() or int(prefix) not in movie_map:
            print(f"⏭️ 跳过 {srt_path.name}（文件名未以已知 TMDB ID 开头）")
            continue

        movie_meta = movie_map[int(prefix)]
        entries = parse_srt(srt_path)
        chunks = build_sliding_chunks(entries, movie_meta)
        all_chunks.extend(chunks)
        print(
            f"✅ 《{movie_meta['title_zh']}》解析 {len(entries)} 条原字幕 -> 切分为 {len(chunks)} 个时间轴窗口"
        )

    output_path.write_text(
        json.dumps(all_chunks, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n🎉 全部完成！共生成 {len(all_chunks)} 个台词切片，已保存至: {output_path}")


if __name__ == "__main__":
    main()