import json
import pickle
import re
from pathlib import Path

import jieba
from fastembed import TextEmbedding
from flashrank import Ranker, RerankRequest
from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue, PointStruct, Range
from rank_bm25 import BM25Okapi

from chunk_subtitles import build_sliding_chunks, parse_srt

# 必须和 build_index.py 使用同一个向量模型，否则向量空间对不上！
EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def tokenize(text: str) -> list[str]:
    """分词函数：必须和建库时一模一样，保证 BM25 词表对齐"""
    clean = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text.lower())
    return [tok.strip() for tok in jieba.cut(clean) if tok.strip()]


class CineSearchEngine:
    def __init__(self):
        print("⏳ 正在加载本地向量模型与索引...")
        # 1. 加载本地多语言 Embedding 模型（首次已在建库时下载过，这次直接读缓存）
        self.embedder = TextEmbedding(model_name=EMBED_MODEL)

        # 2. 连接本地 Qdrant 向量数据库
        self.qdrant = QdrantClient(path="data/qdrant_db")

        # 3. 加载 BM25 索引和原始台词列表
        with open(Path("data/processed/bm25_subtitles.pkl"), "rb") as f:
            data = pickle.load(f)
            self.bm25 = data["bm25"]
            self.chunks = data["chunks"]
        print("✅ 引擎加载完成！\n")

        # 4. 加载多语言 Reranker 精排模型（首次运行会自动下载，约 100MB+）
        self.ranker = Ranker(model_name="ms-marco-MultiBERT-L-12")

    def close(self):
        """程序结束时安全关闭数据库"""
        self.qdrant.close()

    @staticmethod
    def _is_spoiler_chunk(chunk: dict, watched_progress: dict[str, float | str]) -> bool:
        """判断单条字幕切片是否超出用户当前观影进度（仅对数值秒数进度生效）"""
        title = chunk["title_zh"]
        limit = watched_progress.get(title)
        if isinstance(limit, (int, float)) and chunk["start_seconds"] > limit:
            return True
        return False

    @staticmethod
    def _build_qdrant_spoiler_filter(watched_progress: dict[str, float | str]) -> Filter | None:
        """为 Qdrant 构建检索层硬过滤条件：屏蔽超出进度的切片"""
        if not watched_progress:
            return None
        must_not_conditions = [
            Filter(
                must=[
                    FieldCondition(key="title_zh", match=MatchValue(value=title)),
                    FieldCondition(key="start_seconds", range=Range(gt=float(max_sec))),
                ]
            )
            for title, max_sec in watched_progress.items()
            if isinstance(max_sec, (int, float))
        ]
        return Filter(must_not=must_not_conditions) if must_not_conditions else None

    def search_subtitles(
        self,
        query: str,
        top_k: int = 5,
        recall_k: int = 20,
        watched_progress: dict[str, float] | None = None,
    ) -> list[dict]:
        """Path A：BM25 + Qdrant 向量检索 + RRF 融合（支持检索层防剧透硬过滤）"""
        progress = watched_progress or {}

        # --- 第一路：BM25 字面关键词召回（跳过剧透切片）---
        query_tokens = tokenize(query)
        bm25_scores = self.bm25.get_scores(query_tokens)
        sorted_indices = sorted(
            range(len(bm25_scores)),
            key=lambda i: bm25_scores[i],
            reverse=True,
        )
        bm25_hits = []
        for i in sorted_indices:
            if bm25_scores[i] <= 0:
                break
            chunk = self.chunks[i]
            if self._is_spoiler_chunk(chunk, progress):
                continue
            bm25_hits.append(chunk)
            if len(bm25_hits) >= recall_k:
                break

        # --- 第二路：Qdrant 语义向量召回（数据库级硬过滤）---
        query_vec = next(self.embedder.embed([query])).tolist()
        qdrant_filter = self._build_qdrant_spoiler_filter(progress)
        vec_response = self.qdrant.query_points(
            collection_name="subtitles_chunks",
            query=query_vec,
            query_filter=qdrant_filter,
            limit=recall_k,
        )
        vec_hits = [point.payload for point in vec_response.points]

        # --- 第三步：RRF（倒数排名融合）---
        rrf_k = 60
        scores: dict[str, float] = {}
        chunk_map: dict[str, dict] = {}

        for rank, item in enumerate(bm25_hits, start=1):
            cid = item["chunk_id"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            chunk_map[cid] = item

        for rank, item in enumerate(vec_hits, start=1):
            cid = item["chunk_id"]
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank)
            chunk_map[cid] = item

        sorted_cids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)[:top_k]

        results = []
        for cid in sorted_cids:
            item = chunk_map[cid].copy()
            item["rrf_score"] = round(scores[cid], 4)
            results.append(item)
        return results

    def search_movies_by_vibe(
        self,
        query: str,
        top_k: int = 3,
        recall_k: int = 20,
        exclude_tmdb_ids: list[int] | None = None,
    ) -> list[dict]:
        """Path B：Qdrant 向量初筛 Top-20 + FlashRank 精排 + 按电影去重"""
        exclude_set = set(exclude_tmdb_ids or [])

        # --- 第一步：Qdrant 向量初筛 Top-20 ---
        query_vec = next(self.embedder.embed([query])).tolist()
        vec_response = self.qdrant.query_points(
            collection_name="movie_vibes",
            query=query_vec,
            limit=recall_k,
        )

        # 整理成 FlashRank 要求的 passages 格式（同时跳过需要排除的电影）
        passages = []
        for point in vec_response.points:
            payload = point.payload
            if payload["tmdb_id"] in exclude_set:
                continue
            passages.append(
                {
                    "id": point.id,
                    "text": payload["text"],
                    "meta": payload,
                }
            )

        if not passages:
            return []

        # --- 第二步：FlashRank 交叉编码精排 ---
        rerank_req = RerankRequest(query=query, passages=passages)
        reranked = self.ranker.rerank(rerank_req)

        # --- 第三步：按电影 tmdb_id 去重，保留每部电影得分最高的依据 ---
        seen_movies = set()
        results = []
        for item in reranked:
            meta = item["meta"]
            mid = meta["tmdb_id"]
            if mid in seen_movies:
                continue
            seen_movies.add(mid)
            results.append(
                {
                    "tmdb_id": mid,
                    "title_zh": meta["title_zh"],
                    "title_en": meta["title_en"],
                    "genres": meta["genres"],
                    "vote_average": meta["vote_average"],
                    "doc_type": meta["doc_type"],
                    "rerank_score": round(float(item["score"]), 4),
                    "matched_evidence": meta["text"][:160].replace("\n", " "),
                }
            )
            if len(results) >= top_k:
                break

        return results

    def get_indexed_titles(self) -> set[str]:
        """动态返回当前本地精确字幕库已收录的全部中文片名"""
        return {c["title_zh"] for c in self.chunks if c.get("title_zh")}

    def get_indexed_movies_summary(self) -> list[tuple[str, str, int]]:
        """返回本地精确字幕库清单: [(title_zh, title_en, chunk_count), ...]"""
        stats: dict[str, tuple[str, int]] = {}
        for c in self.chunks:
            zh = c.get("title_zh", "")
            en = c.get("title_en", zh)
            if zh not in stats:
                stats[zh] = (en, 1)
            else:
                stats[zh] = (stats[zh][0], stats[zh][1] + 1)
        return [(zh, en, cnt) for zh, (en, cnt) in stats.items()]

    def get_subtitles_around_time(
        self,
        title: str,
        current_seconds: float,
        window_before: float = 120.0,
        window_after: float = 15.0,
    ) -> list[dict]:
        """伴看小窗专用：提取用户当前进度条附近 [-120s, +15s] 内的精确字幕片段"""
        target = title.strip().lower()
        low = max(0.0, current_seconds - window_before)
        high = current_seconds + window_after
        matched = [
            c
            for c in self.chunks
            if (
                str(c.get("title_zh", "")).strip().lower() == target
                or str(c.get("title_en", "")).strip().lower() == target
            )
            and low <= float(c.get("start_seconds", 0.0)) <= high
        ]
        matched.sort(key=lambda c: float(c.get("start_seconds", 0.0)))
        return matched

    def ingest_subtitle_file(self, srt_path: Path, movie_meta: dict) -> int:
        """
        边聊边学核心方法：将新下载或上传的 .srt 字幕实时切分、向量化并增量热入库。
        同时更新内存与磁盘上的 Qdrant + BM25 + subtitles_chunks.json，返回新增切片数。
        """
        title_zh = movie_meta["title_zh"]
        if title_zh in self.get_indexed_titles():
            print(f"ℹ️ [增量学习] 《{title_zh}》已在本地精确字幕库中，跳过重复入库。")
            return 0

        entries = parse_srt(srt_path)
        if not entries:
            print(f"⚠️ [增量学习] 字幕文件未能解析出有效台词: {srt_path}")
            return 0

        raw_id = str(movie_meta.get("tmdb_id", "live"))
        clean_id = int(re.sub(r"\D+", "", raw_id)) if re.search(r"\d+", raw_id) else abs(hash(title_zh)) % 10**7
        normalized_meta = {
            "tmdb_id": clean_id,
            "title_zh": title_zh,
            "title_en": movie_meta.get("title_en") or title_zh,
        }
        new_chunks = build_sliding_chunks(entries, normalized_meta)
        if not new_chunks:
            return 0

        print(f"🧠 [边聊边学] 正在为《{title_zh}》增量向量化 {len(new_chunks)} 个时间轴切片...")
        texts = [c["text"] for c in new_chunks]
        vectors = [vec.tolist() for vec in self.embedder.embed(texts, batch_size=64)]

        start_id = len(self.chunks)
        points = [
            PointStruct(id=start_id + idx, vector=vec, payload=chunk)
            for idx, (chunk, vec) in enumerate(zip(new_chunks, vectors))
        ]
        for i in range(0, len(points), 200):
            self.qdrant.upsert(collection_name="subtitles_chunks", points=points[i : i + 200])

        # 更新内存 chunks 与 BM25，并持久化回磁盘
        self.chunks.extend(new_chunks)
        tokenized_corpus = [tokenize(c["text"]) for c in self.chunks]
        self.bm25 = BM25Okapi(tokenized_corpus)

        bm25_path = Path("data/processed/bm25_subtitles.pkl")
        with open(bm25_path, "wb") as f:
            pickle.dump({"bm25": self.bm25, "chunks": self.chunks}, f)

        chunks_json_path = Path("data/processed/subtitles_chunks.json")
        chunks_json_path.write_text(
            json.dumps(self.chunks, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"✅ [边聊边学] 《{title_zh}》已永久入库！新增 {len(new_chunks)} 条切片（总库 {len(self.chunks)} 条）。")
        return len(new_chunks)


_SHARED_ENGINE: CineSearchEngine | None = None


def get_shared_engine() -> CineSearchEngine:
    """进程级单例：防止 Streamlit 热重载时重复打开本地 Qdrant 导致文件锁冲突"""
    global _SHARED_ENGINE
    if _SHARED_ENGINE is None:
        _SHARED_ENGINE = CineSearchEngine()
    return _SHARED_ENGINE


# --- 本地测试入口 ---
if __name__ == "__main__":
    engine = CineSearchEngine()
    try:
        test_queries = [
            "Are you watching closely",
            "别让我走墨菲",
            "you want to be fooled",
        ]
        for q in test_queries:
            print(f"🔍 测试查询：{q}")
            hits = engine.search_subtitles(q, top_k=3)
            for idx, h in enumerate(hits, start=1):
                print(
                    f"   {idx}. 《{h['title_zh']}》 {h['start_time']} ~ {h['end_time']} "
                    f"(RRF: {h['rrf_score']})"
                )
                print(f"      台词: {h['text'][:100]}...")
            print("-" * 60)

        print("\n🌌 === 开始测试 Path B（氛围找片 + Rerank 重排）===\n")
        vibe_queries = [
            "烧脑、多层梦境、盗窃潜意识的科幻悬疑片",
            "两个年轻人在欧洲城市相遇、彻夜聊天的浪漫文艺爱情片",
            "揭露贫富差距、黑色幽默、充满阶层讽刺的高级反转电影",
        ]
        for q in vibe_queries:
            print(f"🎭 氛围需求：{q}")
            movies = engine.search_movies_by_vibe(q, top_k=3)
            for idx, m in enumerate(movies, start=1):
                print(
                    f"   {idx}. 《{m['title_zh']}》({m['title_en']}) | "
                    f"评分: {m['vote_average']} | Rerank分: {m['rerank_score']} | 来源: {m['doc_type']}"
                )
                print(f"      命中依据: {m['matched_evidence']}...")
            print("-" * 60)
    finally:
        engine.close()