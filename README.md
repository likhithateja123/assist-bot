# OmniAgent — Universal Embeddable AI Agent Platform

OmniAgent is a production-grade, multi-tenant, embeddable AI Agent platform that integrates into any website, web app, or mobile app via a lightweight **Shadow DOM** JavaScript widget or REST/SSE API.

## Architecture

- **`supabase/migrations/20261231000001_omniagent_schema.sql`** — PostgreSQL + `pgvector` schema with HNSW cosine index, `tsvector` GIN full-text index, Reciprocal Rank Fusion (`hybrid_match_documents` RPC), Row Level Security (RLS), and `golden_qa` priority boost.
- **`backend/`** — Python 3.12+ / FastAPI backend featuring:
  - Per-tenant **Fernet-encrypted BYOK** LLM router (`Gemini`, `OpenRouter`, `OpenAI`, `Anthropic`, custom OpenAI-compatible) with SSE streaming and automatic HTTP 429 fallback.
  - **Automated extraction & ingestion pipeline**: `sitemap.xml` / RSS discovery, BeautifulSoup4 semantic Markdown extraction (strips nav/footer/scripts/cookie banners), Playwright SPA fallback, PDF/DOCX/TXT/MD/CSV parsing, ~600-token recursive header-preserving chunking (~120 overlap), and SHA-256 incremental re-crawl deduplication via APScheduler.
  - **Hybrid RAG & Anti-Hallucination Engine**: Dense vector + sparse full-text RRF search, strict grounding prompt requiring clickable `(url)` citations, confidence threshold refusal, and automatic logging to `knowledge_gaps`.
  - **Continuous Self-Learning Loop**: Message feedback (thumbs up/down + note), knowledge gap queue, AI answer drafting, and one-click promotion to high-priority Golden Q&A vectors.
- **`widget/`** — Zero-dependency Vanilla JS embeddable widget using **Shadow DOM** isolation (built/served at `/static/widget.js`).
- **`dashboard/`** — Clean, minimalist React + Vite + Tailwind CSS Admin Dashboard for managing platforms, BYOK keys, knowledge ingestion, self-learning gaps, and a live SSE playground.

## Quick Start

### 1. Environment Variables
```bash
cp .env.example .env
# Generate a valid Fernet encryption key:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# Paste it into ENCRYPTION_KEY in .env
```

### 2. Database (Supabase or Local Docker)
- **Supabase:** Run [20261231000001_omniagent_schema.sql](supabase/migrations/20261231000001_omniagent_schema.sql) in the Supabase SQL Editor, then set `DATABASE_URL` in `.env`.
- **Local Docker:** `docker compose up -d db` automatically initializes `pgvector` and runs the migration.

### 3. Backend (FastAPI)
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate      # Windows (or source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 4. Admin Dashboard (React + Vite)
```bash
cd dashboard
npm install
npm run dev
```
Open `http://localhost:5173`.

### 5. Embed on Any Website
Copy the snippet from **Platforms & Embed**:
```html
<script
  src="https://YOUR_API_HOST/static/widget.js"
  data-platform-key="pk_live_xxxxx"
  async
></script>
```
Try [widget/demo.html](widget/demo.html) to verify Shadow DOM isolation against aggressive host CSS.

## Running Tests
```bash
pytest backend/tests/test_core.py -v
```
