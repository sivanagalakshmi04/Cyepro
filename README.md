# Hyundai Automotive AI Assistant (RAG Consultant)

An AI-powered Hyundai Automotive Consultant web application built with **FastAPI**, **SQLite**, and **Retrieval-Augmented Generation (RAG)**. The assistant explains Hyundai vehicle specifications, compares models and variants side-by-side, recommends vehicles based on customer requirements, and cites exact brochure sources without inventing specifications.

---

## Key Features

1. **Secure Authentication**
   - Email-and-password registration and login using **PBKDF2-HMAC-SHA256** password hashing (200,000 iterations) and **HS256 JWT** tokens (HTTP-only cookie + Bearer header).
   - All document management and AI chat APIs are restricted to authenticated users.
   - Pre-seeded reviewer demo account:
     - **Email:** `consultant@hyundai-assistant.com`
     - **Password:** `Hyundai@2026`

2. **PDF Brochure Management & Automatic Indexing**
   - Upload Hyundai PDF brochures with optional vehicle model override (or automatic model detection from PDF content/filename).
   - Displays document name, vehicle model, upload date, page/chunk counts, and real-time processing status (`pending` → `processing` → `indexed` / `failed`).
   - Built-in PDF viewer, indexed chunk inspector, and document deletion.
   - Pre-loaded with 4 multi-page Hyundai India brochures on first startup (**Alcazar**, **Creta**, **i20**, and **Aura**).

3. **RAG-Powered AI Automotive Consultant**
   - Hybrid **BM25 + TF-IDF Cosine Similarity** retrieval with **model-aware balanced retrieval** so multi-vehicle comparisons (e.g., *Alcazar vs Creta*, *i20 vs Aura*) retrieve balanced excerpts from every requested brochure.
   - Supports **Google Gemini**, **OpenAI**, and **Groq** via `.env` or session-level UI settings, plus a **zero-key grounded extractive RAG fallback** so the app works reliably out of the box.
   - Strict grounding guardrails: cites `[Source: <Document Name>, Page <Page>]`, renders structured Markdown comparison tables, and explicitly refuses when uploaded brochures do not support an answer.

---

## Tech Stack

- **Backend:** Python 3.11, FastAPI, Uvicorn, SQLite
- **PDF & RAG Engine:** `pypdf`, `reportlab`, custom BM25 + TF-IDF hybrid retriever + Gemini/OpenAI/Groq REST integration
- **Frontend:** Responsive HTML5/CSS3/Vanilla JS SPA with Markdown table rendering and collapsible source citations

---

## Local Setup Instructions

### 1. Clone the Repository
```bash
git clone https://github.com/sivanagalakshmi04/Cyepro.git
cd Cyepro
```

### 2. Create a Virtual Environment & Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 3. Configure Environment Variables (Optional)
```bash
cp .env.example .env
```
Edit `.env` to optionally add a `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `GROQ_API_KEY` (the application also works out-of-the-box without external keys using built-in grounded extractive RAG).

### 4. Run the Application
```bash
uvicorn app.main:app --reload --port 8000
```
Open **http://localhost:8000** in your browser.

### 5. Run Automated Tests
```bash
pytest -v
```

---

## Deployment Guide

### Option A: Deploy on Render (Recommended — Free Tier)
1. Push this repository to GitHub (`https://github.com/sivanagalakshmi04/Cyepro`).
2. Sign in to [Render](https://render.com) → **New +** → **Blueprint** (or **Web Service**).
3. Connect the `Cyepro` repository (`render.yaml` is pre-configured).
4. Optionally add `GEMINI_API_KEY` in Render Environment Variables.
5. Click **Apply / Create Web Service** — your live URL will be ready in ~2 minutes.

### Option B: Deploy on Hugging Face Spaces (Docker)
1. Create a new Space on [Hugging Face Spaces](https://huggingface.co/spaces) selecting **Docker** as the SDK.
2. Push this repository (`Dockerfile` exposes port `7860` automatically).

---

## Project Structure

```
├── app/
│   ├── auth.py            # PBKDF2 password hashing & JWT auth dependencies
│   ├── config.py          # Environment & storage configuration
│   ├── database.py        # SQLite schema & CRUD helpers
│   ├── main.py            # FastAPI routes (auth, documents, chat, static SPA)
│   ├── pdf_processor.py   # PDF text extraction, section detection & chunking
│   ├── rag.py             # Hybrid BM25/TF-IDF retrieval & grounded LLM/extractive synthesis
│   └── seed_brochures.py  # Generates & indexes Alcazar, Creta, i20 & Aura PDFs on first run
├── static/
│   ├── index.html         # Responsive SPA markup
│   ├── styles.css         # Hyundai-inspired Midnight Navy & Electric Blue UI
│   └── app.js             # Frontend auth, document management & AI chat client
├── tests/
│   └── test_app.py        # Pytest suite for auth, PDF indexing, RAG & grounding
├── Dockerfile
├── render.yaml
├── requirements.txt
└── README.md
```
