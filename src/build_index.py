import json
import pickle
import re
import time
from pathlib import Path

import jieba
from fastembed import TextEmbedding
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from rank_bm25 import BM25Okapi

EMBED_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
VECTOR_DIM = 384
BATCH_SIZE = 64


def tokenize(text: str) -> list[str]:
    """中英文混合分词：去除标点，统一转小写，供 BM25 使用"""
    clean = re.sub(r"[^\w\u4e00-\u9fff]+", " ", text.lower())
    return [tok.strip() for tok in jieba.cut(clean) if tok.strip()]


def embed_texts(embedder: TextEmbedding, texts: list[str]) -> list[list[float]]:
    """使用本地 FastEmbed 模型批量生成向量并打印进度"""
    total = len(texts)
    vectors: list[list[float]] = []

    for idx, vec in enumerate(embedder.embed(texts, batch_size=BATCH_SIZE), start=1):
        vectors.append(vec.tolist())
        if idx % 300 == 0 or idx == total:
            print(f"   已向量化: {idx} / {total}")

    return vectors


def recreate_collection(qdrant: QdrantClient, name: str):
    if qdrant.collection_exists(name):
        qdrant.delete_collection(name)
    qdrant.create_collection(
        collection_name=name,
        vectors_config=VectorParams(size=VECTOR_DIM, distance=Distance.COSINE),
    )


def build_subtitle_indexes(qdrant: QdrantClient, embedder: TextEmbedding):
    print("\n🎬 [Path A] 开始构建台词时间轴双路索引 (BM25 + Qdrant)...")
    chunks = json.loads(Path("data/processed/subtitles_chunks.json").read_text(encoding="utf-8"))
    texts = [c["text"] for c in chunks]

    # 1. 构建并保存 BM25 索引
    print("   正在进行中英混合分词并构建 BM25...")
    tokenized_corpus = [tokenize(t) for t in texts]
    bm25 = BM25Okapi(tokenized_corpus)
    bm25_path = Path("data/processed/bm25_subtitles.pkl")
    with open(bm25_path, "wb") as f:
        pickle.dump({"bm25": bm25, "chunks": chunks}, f)
    print(f"   ✅ BM25 索引已保存至: {bm25_path}")

    # 2. 构建 Qdrant 向量索引
    print("   正在使用本地 FastEmbed 向量化台词切片...")
    vectors = embed_texts(embedder, texts)
    recreate_collection(qdrant, "subtitles_chunks")

    points = [
        PointStruct(id=idx, vector=vec, payload=chunk)
        for idx, (chunk, vec) in enumerate(zip(chunks, vectors))
    ]
    for i in range(0, len(points), 200):
        qdrant.upsert(collection_name="subtitles_chunks", points=points[i : i + 200])

    print(f"   ✅ Qdrant `subtitles_chunks` 写入完成，共 {len(points)} 条向量！")


def build_vibe_index(qdrant: QdrantClient, embedder: TextEmbedding):
    print("\n🌌 [Path B] 开始构建电影氛围与影评索引 (Qdrant)...")
    movies = json.loads(Path("data/processed/movies_tmdb.json").read_text(encoding="utf-8"))

    vibe_docs = []
    for m in movies:
        base_meta = {
            "tmdb_id": m["tmdb_id"],
            "title_zh": m["title_zh"],
            "title_en": m["title_en"],
            "genres": m["genres"],
            "vote_average": m["vote_average"],
            "release_date": m["release_date"],
        }

        # 文档类型 1：电影综合档案（片名 + 类型 + 标签 + 简介）
        profile_text = (
            f"片名：{m['title_zh']} ({m['title_en']})\n"
            f"类型：{', '.join(m['genres'])}\n"
            f"关键词标签：{', '.join(m['keywords'])}\n"
            f"剧情简介：{m['overview_zh']}"
        )
        vibe_docs.append({**base_meta, "doc_type": "profile", "text": profile_text})

        # 文档类型 2：每条真实影评（截断至 1800 字符防止过长稀释语义）
        for r in m.get("reviews", []):
            review_text = (
                f"Movie: {m['title_en']} ({m['title_zh']})\n"
                f"Keywords: {', '.join(m['keywords'][:10])}\n"
                f"Review: {r['content'][:1800]}"
            )
            vibe_docs.append({**base_meta, "doc_type": "review", "text": review_text})

    print(f"   共整理 {len(vibe_docs)} 条氛围与影评文档，开始向量化...")
    vectors = embed_texts(embedder, [d["text"] for d in vibe_docs])
    recreate_collection(qdrant, "movie_vibes")

    points = [
        PointStruct(id=idx, vector=vec, payload=doc)
        for idx, (doc, vec) in enumerate(zip(vibe_docs, vectors))
    ]
    qdrant.upsert(collection_name="movie_vibes", points=points)
    print(f"   ✅ Qdrant `movie_vibes` 写入完成，共 {len(points)} 条向量！")


def main():
    start_time = time.perf_counter()
    print(f"🚀 正在加载本地多语言向量模型: {EMBED_MODEL} ...")
    embedder = TextEmbedding(model_name=EMBED_MODEL)

    qdrant_path = Path("data/qdrant_db")
    qdrant_path.mkdir(parents=True, exist_ok=True)
    qdrant = QdrantClient(path=str(qdrant_path))
    try:
        build_subtitle_indexes(qdrant, embedder)
        build_vibe_index(qdrant, embedder)
        elapsed = time.perf_counter() - start_time
        print(f"\n🎉 双路知识库索引全部构建完成！总耗时: {elapsed:.2f} 秒")
    finally:
        qdrant.close()


if __name__ == "__main__":
    main()
