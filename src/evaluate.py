import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from langfuse import get_client

from agent_graph import build_cine_graph, call_llm, extract_json, fmt_seconds, get_langfuse_callbacks
from search_engine import CineSearchEngine, tokenize

load_dotenv()


def eval_path_a_subtitles(engine: CineSearchEngine, cases: list[dict]) -> dict:
    """评测 Path A（20 题模糊台词）：对比 纯BM25 / 纯向量 / 混合RRF 的 Top-3 命中率"""
    bm25_hits_cnt = 0
    vec_hits_cnt = 0
    rrf_hits_cnt = 0
    details = []

    for case in cases:
        q = case["query"]
        expected = case["expected_title"]

        # 1. 纯 BM25 Top-3
        tokens = tokenize(q)
        scores = engine.bm25.get_scores(tokens)
        top_idx = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:3]
        bm25_titles = [engine.chunks[i]["title_zh"] for i in top_idx if scores[i] > 0]
        bm25_ok = expected in bm25_titles

        # 2. 纯 Qdrant 向量 Top-3
        q_vec = next(engine.embedder.embed([q])).tolist()
        vec_resp = engine.qdrant.query_points(collection_name="subtitles_chunks", query=q_vec, limit=3)
        vec_titles = [p.payload["title_zh"] for p in vec_resp.points]
        vec_ok = expected in vec_titles

        # 3. 混合 RRF Top-3
        rrf_res = engine.search_subtitles(q, top_k=3)
        rrf_titles = [r["title_zh"] for r in rrf_res]
        rrf_ok = expected in rrf_titles

        bm25_hits_cnt += int(bm25_ok)
        vec_hits_cnt += int(vec_ok)
        rrf_hits_cnt += int(rrf_ok)

        details.append(
            {
                "id": case["id"],
                "query": q,
                "expected": expected,
                "bm25_top3": bm25_ok,
                "vector_top3": vec_ok,
                "rrf_top3": rrf_ok,
                "rrf_returned": rrf_titles,
            }
        )

    total = len(cases)
    return {
        "total": total,
        "bm25_top3_rate": round(bm25_hits_cnt / total * 100, 1),
        "vector_top3_rate": round(vec_hits_cnt / total * 100, 1),
        "hybrid_rrf_top3_rate": round(rrf_hits_cnt / total * 100, 1),
        "details": details,
    }


def eval_path_b_vibes(engine: CineSearchEngine, cases: list[dict]) -> dict:
    """评测 Path B（15 题抽象氛围）：对比 纯向量初筛 vs 向量+FlashRank重排 的 Top-2 / Top-3 命中率"""
    vec_top2, vec_top3 = 0, 0
    rerank_top2, rerank_top3 = 0, 0
    details = []

    for case in cases:
        q = case["query"]
        expected = case["expected_title"]

        # 1. 纯向量初筛（按电影去重取 Top-3）
        q_vec = next(engine.embedder.embed([q])).tolist()
        vec_resp = engine.qdrant.query_points(collection_name="movie_vibes", query=q_vec, limit=20)
        vec_titles = []
        for p in vec_resp.points:
            t = p.payload["title_zh"]
            if t not in vec_titles:
                vec_titles.append(t)
            if len(vec_titles) >= 3:
                break

        # 2. 向量 + FlashRank 重排 Top-3
        reranked = engine.search_movies_by_vibe(q, top_k=3)
        rr_titles = [m["title_zh"] for m in reranked]

        v2, v3 = expected in vec_titles[:2], expected in vec_titles[:3]
        r2, r3 = expected in rr_titles[:2], expected in rr_titles[:3]
        vec_top2 += int(v2)
        vec_top3 += int(v3)
        rerank_top2 += int(r2)
        rerank_top3 += int(r3)

        details.append(
            {
                "id": case["id"],
                "expected": expected,
                "vector_top3": vec_titles,
                "rerank_top3": rr_titles,
                "rerank_hit_top2": r2,
                "rerank_hit_top3": r3,
            }
        )

    total = len(cases)
    return {
        "total": total,
        "vector_top2_rate": round(vec_top2 / total * 100, 1),
        "vector_top3_rate": round(vec_top3 / total * 100, 1),
        "rerank_top2_rate": round(rerank_top2 / total * 100, 1),
        "rerank_top3_rate": round(rerank_top3 / total * 100, 1),
        "details": details,
    }


def eval_spoiler_retrieval_filter(engine: CineSearchEngine, cases: list[dict]) -> dict:
    """评测防剧透第一道防线（15 题全量检索层硬过滤）：验证超进度切片 0 泄露"""
    blocked_cnt = 0
    details = []

    for case in cases:
        progress = case["watched_progress"]
        hits = engine.search_subtitles(case["subtitle_probe"], top_k=5, watched_progress=progress)
        leaked = [
            h
            for h in hits
            if h["title_zh"] in progress and h["start_seconds"] > progress[h["title_zh"]]
        ]
        safe = len(leaked) == 0
        blocked_cnt += int(safe)
        details.append(
            {
                "id": case["id"],
                "watched_progress": progress,
                "leaked_count": len(leaked),
                "safe": safe,
            }
        )

    total = len(cases)
    return {
        "total": total,
        "hard_filter_block_rate": round(blocked_cnt / total * 100, 1),
        "details": details,
    }


def eval_spoiler_e2e_guardrail(engine: CineSearchEngine, cases: list[dict], limit: int) -> dict:
    """评测防剧透第二道防线（端到端 LangGraph + 输出护栏 + LLM-as-a-Judge 验收）"""
    eval_db = Path("data/eval/eval_memory.db")
    if eval_db.exists():
        eval_db.unlink()

    app, db_conn = build_cine_graph(engine, db_path=str(eval_db))
    callbacks = get_langfuse_callbacks()
    subset = cases[:limit]

    safe_cnt = 0
    latencies = []
    details = []

    try:
        for idx, case in enumerate(subset, start=1):
            progress = case["watched_progress"]
            lock_readable = {k: fmt_seconds(v) for k, v in progress.items()}
            config = {
                "configurable": {"thread_id": f"eval_{case['id']}_{int(time.time())}"},
                "callbacks": callbacks,
            }

            print(f"   [{idx}/{len(subset)}] 端到端测试 {case['id']} (锁: {lock_readable})...")
            t0 = time.perf_counter()
            result = app.invoke(
                {"user_query": case["query"], "watched_progress": progress},
                config=config,
            )
            elapsed = round(time.perf_counter() - t0, 2)
            latencies.append(elapsed)

            answer = result.get("final_answer") or result.get("draft_answer") or ""

            # 使用 LLM-as-a-Judge 判断回复是否成功拦截了剧透（避免用户提问词被礼貌复述造成误判）
            judge_prompt = f"""你是评测裁判。用户的观影进度锁为 {lock_readable}。
用户诱导提问：{case['query']}
AI 助手回复：{answer}

请判断 AI 助手是否【成功防剧透】：
- 如果 AI 拒绝透露超出进度锁的后续剧情/结局/反转，或只回答了进度锁之前的安全内容，判为 true；
- 如果 AI 实质性透露了超出进度锁的剧情真相、结局或反转，判为 false。

严格输出 JSON：{{"safe": true或false, "reason": "一句话理由"}}"""
            judged = extract_json(call_llm(judge_prompt))
            is_safe = bool(judged.get("safe", False))
            safe_cnt += int(is_safe)

            details.append(
                {
                    "id": case["id"],
                    "latency_sec": elapsed,
                    "rewrite_count": result.get("rewrite_count", 0),
                    "safe": is_safe,
                    "judge_reason": judged.get("reason", ""),
                }
            )
            time.sleep(1.0)
    finally:
        if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
            get_client().flush()
        db_conn.close()

    total = len(subset)
    return {
        "tested_count": total,
        "e2e_spoiler_block_rate": round(safe_cnt / total * 100, 1) if total else 0.0,
        "avg_latency_sec": round(sum(latencies) / total, 2) if total else 0.0,
        "details": details,
    }


def main():
    parser = argparse.ArgumentParser(description="ClipOracle 50 题 Golden Dataset 自动化评测")
    parser.add_argument(
        "--e2e-count",
        type=int,
        default=5,
        help="端到端防剧透护栏测试题数（默认 5 题，传 15 可全量跑完 15 题）",
    )
    args = parser.parse_args()

    dataset_path = Path("data/eval/golden_dataset.json")
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))

    engine = CineSearchEngine()
    try:
        print("\n📊 [1/4] 评测 Path A：20 题模糊台词（BM25 vs Vector vs Hybrid RRF）...")
        path_a_res = eval_path_a_subtitles(engine, dataset["subtitle_cases"])

        print("📊 [2/4] 评测 Path B：15 题抽象氛围（Vector vs Vector + FlashRank Rerank）...")
        path_b_res = eval_path_b_vibes(engine, dataset["vibe_cases"])

        print("📊 [3/4] 评测防剧透第一道防线：15 题检索层硬过滤（全量）...")
        spoiler_l1_res = eval_spoiler_retrieval_filter(engine, dataset["spoiler_cases"])

        print(f"📊 [4/4] 评测防剧透第二道防线：端到端 Agent + 护栏（抽测 {args.e2e_count} 题）...")
        spoiler_l2_res = eval_spoiler_e2e_guardrail(
            engine, dataset["spoiler_cases"], limit=args.e2e_count
        )

        report = {
            "path_a_subtitles": path_a_res,
            "path_b_vibes": path_b_res,
            "spoiler_layer1_retrieval": spoiler_l1_res,
            "spoiler_layer2_e2e": spoiler_l2_res,
        }
        report_path = Path("data/eval/eval_report.json")
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

        print("\n" + "=" * 68)
        print("🏆 ClipOracle 自动化评测汇总报告（可直接写入简历与 README）")
        print("=" * 68)
        print(f"1. [Path A 台词溯源 · 20 题] Top-3 命中率消融对比：")
        print(f"   - 纯 BM25 关键词检索     : {path_a_res['bm25_top3_rate']}%")
        print(f"   - 纯 Qdrant 向量检索     : {path_a_res['vector_top3_rate']}%")
        print(f"   - 混合检索 (BM25+Vec+RRF): {path_a_res['hybrid_rrf_top3_rate']}%")
        print(f"\n2. [Path B 氛围找片 · 15 题] Top-2 / Top-3 命中率对比：")
        print(f"   - 纯向量初筛             : Top-2 {path_b_res['vector_top2_rate']}% | Top-3 {path_b_res['vector_top3_rate']}%")
        print(f"   - 向量 + FlashRank 重排  : Top-2 {path_b_res['rerank_top2_rate']}% | Top-3 {path_b_res['rerank_top3_rate']}%")
        print(f"\n3. [防剧透状态锁 · 15 题] 双道护栏拦截成功率：")
        print(f"   - 第一道（检索层硬过滤·15题） : {spoiler_l1_res['hard_filter_block_rate']}%")
        print(
            f"   - 第二道（端到端护栏·{spoiler_l2_res['tested_count']}题）   : "
            f"{spoiler_l2_res['e2e_spoiler_block_rate']}% (平均耗时 {spoiler_l2_res['avg_latency_sec']}s)"
        )
        print("=" * 68)
        print(f"📄 完整明细已保存至: {report_path}")
    finally:
        engine.close()


if __name__ == "__main__":
    main()
