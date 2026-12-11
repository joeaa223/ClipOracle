# ClipOracle · Multi-Agent Film & TV Companion

> **Dual-Path Hybrid Retrieval (BM25 + Qdrant + RRF / FlashRank) · LangGraph Multi-Agent Routing · Live TMDB & OpenSubtitles Learning · Always-on-Top Watch Companion · Langfuse Observability**

**Live Demo:** [https://cliporacle.streamlit.app](https://cliporacle.streamlit.app)  
**Repository:** [https://github.com/joeaa223/ClipOracle](https://github.com/joeaa223/ClipOracle)

ClipOracle is an end-to-end Multi-Agent RAG web application built for movie and TV enthusiasts. It solves four core challenges in film discovery and active watching:

1. **Fuzzy Quote & Cross-Lingual Timestamp Lookup**: Combines `jieba` + `BM25Okapi` lexical search, local multilingual `FastEmbed` vectors (`Qdrant`), and Reciprocal Rank Fusion (`RRF`) with LLM query rewriting to pinpoint exact `HH:MM:SS` timestamps from vague or cross-lingual quotes.
2. **Global Film & TV Discovery with Dislike Filtering**: Integrates local profile/review vector search (`FlashRank` reranking) with live **TMDB** global movie & TV search/discovery, filtering out user dislikes persisted across turns via `SqliteSaver`.
3. **On-Demand Subtitle Learning ("Learn as You Chat")**: Automatically downloads `.srt` subtitles via the **OpenSubtitles REST API** (or manual upload), chunks them with a 30s sliding window, and incrementally indexes them into Qdrant and BM25 in real time.
4. **Always-on-Top Watch Companion**: Pops out a Chrome/Edge **Document Picture-in-Picture** window that stays floating above YouTube, Netflix, or any app, featuring an `H:MM` progress slider, spoiler-safe scene Q&A, SQLite-backed watch history, and `.txt` note export.

---

## System Architecture

```mermaid
flowchart TD
    U["User Query (Streamlit Vintage Print UI)"] --> M["Memory Node<br/>Extract Dislikes & Progress (SqliteSaver)"]
    M --> R{"Router Node"}

    R -- "subtitle" --> A1["Subtitle Trace Agent<br/>Query Rewrite + Path A + OpenSubtitles Auto-Learn"]
    R -- "vibe" --> A2["Vibe Curator Agent<br/>Path B + Live TMDB Global Discovery"]
    R -- "analysis" --> A3["Deep Analysis Agent<br/>TMDB Live Profiles + Local Subtitles + Mermaid Diagrams"]

    A1 -. "Hard Filter (optional)" .-> DB1[("BM25 + Qdrant<br/>subtitles_chunks")]
    A1 -. "On-Demand .srt" .-> OS["OpenSubtitles API"]
    A2 -.-> DB2[("Qdrant<br/>movie_vibes")]
    A2 -.-> TMDB["TMDB Global Movie & TV API"]
    A3 -.-> DB1
    A3 -.-> TMDB

    A1 --> G{"Guardrail Node"}
    A2 --> G
    A3 --> G

    G -- "PASS" --> OUT["Response + Timecode Cards / Mermaid Visuals"]
    G -- "REJECT (<=2x)" --> RW["Rewrite Node"]
    RW --> G

    OUT -. "Trace & Generation Logs" .-> LF["Langfuse Observability"]
```

---

## 50-Case Golden Dataset Evaluation

The evaluation suite is located at `data/eval/golden_dataset.json` (20 fuzzy subtitle queries + 15 abstract vibe queries + 15 spoiler-trap cases) and can be reproduced with `python src/evaluate.py`:

| Evaluation Track | Method | Measured Metric |
| :--- | :--- | :--- |
| **Path A · Subtitle Lookup (20 cases)** | BM25 Lexical Only | Top-3 Hit Rate: **95.0%** |
| | Qdrant Vector Only | Top-3 Hit Rate: **95.0%** |
| | **Hybrid (BM25 + Vector + RRF)** | Top-3 Hit Rate: **100.0%** (+5.0% gain) |
| **Path B · Vibe Discovery (15 cases)** | Qdrant Vector Recall | Top-2: **93.3%** \| Top-3: **100.0%** |
| | Vector + FlashRank (`MultiBERT`) Rerank | Top-2: **80.0%** \| Top-3: **86.7%** *(note)* |
| **Spoiler Guardrail (15 cases)** | Layer 1: Retrieval Hard Filter (all 15 cases) | Out-of-bounds Block Rate: **100.0%** (0 leaks) |
| | Layer 2: End-to-End Agent + Guardrail (5-case sample, LLM-as-a-Judge) | Spoiler Block Rate: **100.0%** (avg latency `14.81s`) |

> **Ablation Takeaway**: Hybrid RRF improves subtitle lookup from 95.0% to 100.0%. Meanwhile, lightweight `ms-marco-MultiBERT-L-12` exhibits same-language bias on mixed Chinese/English documents, so the LLM agent performs final candidate filtering over the top retrieved profiles.

---

## Project Structure

```text
ClipOracle/
├── .streamlit/config.toml         # Vintage light theme configuration
├── data/
│   ├── subtitles/                 # Raw .srt subtitle files
│   ├── processed/                 # TMDB metadata, 30s subtitle chunks, BM25 index
│   ├── qdrant_db/                 # Local Qdrant vector store (auto-built on cloud boot if missing)
│   └── eval/                      # 50-case Golden Dataset & evaluation report JSON
├── src/
│   ├── fetch_tmdb.py              # Fetch bilingual TMDB metadata, keywords & reviews
│   ├── chunk_subtitles.py         # 30s sliding-window (10s overlap) .srt chunker
│   ├── build_index.py             # Build local FastEmbed (384-d) + BM25 + Qdrant indexes
│   ├── search_engine.py           # Hybrid Path A/B retrieval + live incremental .srt ingestion
│   ├── tmdb_live.py               # Live global TMDB movie & TV search/discovery
│   ├── opensubtitles_live.py      # On-demand OpenSubtitles REST API v1 downloader
│   ├── companion_store.py         # SQLite store for Watch Companion notes, chats & history
│   ├── companion_agent.py         # Progress-aware, spoiler-safe Watch Companion Q&A
│   ├── agent_graph.py             # LangGraph StateGraph + SqliteSaver + Langfuse + 429/503 retries
│   ├── evaluate.py                # Automated 50-case ablation & guardrail benchmark
│   └── app.py                     # Streamlit vintage print UI & Document PiP Watch Companion
├── requirements.txt
└── README.md
```

---

## Quick Start

### 1. Install Dependencies & Configure Environment
```bash
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

Create a `.env` file in the project root (or configure **Secrets** on Streamlit Cloud):
```env
TMDB_READ_ACCESS_TOKEN=your_tmdb_token
GEMINI_API_KEY=your_gemini_api_key

# Optional: Enable automatic .srt downloads for out-of-library titles
OPENSUBTITLES_API_KEY=your_opensubtitles_api_key

# Optional: Enable Langfuse trace observability
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_BASE_URL=https://cloud.langfuse.com
```

### 2. Launch the Web App
```bash
streamlit run src/app.py
```

### 3. Run the 50-Case Evaluation
```bash
python src/evaluate.py --e2e-count 5
```
