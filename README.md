# AI-Driven Maintenance Scheduling Assistant

## Overview

This repository contains a FastAPI backend and a static frontend for maintenance planning in manufacturing scenarios.

The system combines:

- RAG-based maintenance chat
- ML failure probability prediction (RandomForest)
- Calendar-oriented schedule recommendations and event management

## What Is Implemented

### 1. Maintenance Chat + Guardrails

- Endpoint: POST /chat
- Hybrid retrieval (BM25 + MiniLM embeddings, merged by rank) over the guidelines and the PDF manual
- Answers only from retrieved passages and returns its citations in `sources`
- Knowledge comes from a local folder, an S3 prefix or a Bedrock Knowledge Base (see Configuration)
- Adds domain guardrails:
  - Blocks irrelevant queries (for example food/shopping topics)
  - Handles greetings/thanks with safe short responses
  - Appends a safety disclaimer to valid domain answers

### 2. Failure Prediction + Scheduling

- Endpoint: GET /schedule
- Reads backend/data/logs.csv
- Trains or loads backend/models/trained_model.pkl
- Computes failure probability and a priority score
- Returns a generated maintenance schedule

### 3. Scheduler APIs (Calendar Data)

Implemented routes include:

- GET /api/v1/scheduler/events (also /api/mvp/scheduler/events)
- POST /api/v1/scheduler/recommendations (also /api/mvp/scheduler/recommendations and /recommendations)
- POST /api/v1/scheduler/events/bulk (also /api/mvp/scheduler/events/bulk)
- PUT /api/v1/scheduler/events/{event_id} (also /api/mvp/scheduler/events/{event_id})
- GET /api/v1/scheduler/state (also /api/mvp/scheduler/state)
- PATCH /api/v1/scheduler/state (also /api/mvp/scheduler/state)

Validation currently enforces future-date scheduling for bulk create and update operations.

### 4. Equipment Metadata APIs

- GET /api/v1/equipment/list (also /api/mvp/equipment/list)
- GET /api/v1/equipment/profiles (also /api/mvp/equipment/profiles)

### 5. Basic Schedule CRUD (In-Memory)

From backend/api/schedules.py:

- GET /schedules
- POST /schedules
- DELETE /schedules/{schedule_id}

## Frontend

Files in frontend/:

- index.html: dashboard/landing page
- scheduler.html: calendar + chat drawer UI
- app.js: API integration and interactive behavior
- styles.css: theme and layout styling

Notes:

- The calendar UI is custom-rendered in JavaScript (not FullCalendar).
- The frontend expects the backend at http://127.0.0.1:8000.

## Project Structure (Current)

```
.
├── backend/
│   ├── main.py
│   ├── train_model.py
│   ├── api/
│   │   ├── routes.py
│   │   ├── schedules.py
│   │   └── schemas.py
│   ├── services/
│   │   ├── rag.py
│   │   ├── ml_model.py
│   │   ├── scheduler.py
│   │   └── guardrails.py
│   ├── utils/
│   │   └── helpers.py
│   ├── data/
│   │   ├── logs.csv
│   │   ├── guidelines.json
│   │   └── maintenance_manual.pdf
│   └── models/
├── frontend/
│   ├── index.html
│   ├── scheduler.html
│   ├── app.js
│   └── styles.css
├── pyproject.toml
├── requirements.txt
└── README.md
```

## Setup

### Prerequisites

- Python 3.12+

### Quick Start (Windows, one command)

From project root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/start-local.ps1
```

This script will:

- Create .venv if missing
- Install dependencies from requirements.txt
- Start backend on 127.0.0.1:8000
- Start frontend static server on 127.0.0.1:5500

### 1. Install dependencies

Using pip:

```bash
pip install -r requirements.txt
```

Or using pyproject.toml tooling of your choice.

### 2. Configuration

Copy `.env.example` to `.env` and fill in what you need.

| Variable | Purpose |
| --- | --- |
| `GENAI_API_KEY` (or `OPENAI_API_KEY`, `API_KEY`) | LLM key. Without one, `/chat` returns the retrieved passages. |
| `GENAI_BASE_URL` | URL of an OpenAI-compatible gateway. Blank means OpenAI. |
| `GENAI_MODEL` | Model name. Default `gpt-4o-mini`. |
| `KNOWLEDGE_SOURCE` | Local folder or `s3://bucket/prefix`. Default `backend/data`. |
| `BEDROCK_KB_ID` | Use this Bedrock Knowledge Base instead of `KNOWLEDGE_SOURCE`. |
| `BEDROCK_KB_MIN_SCORE` | Drop Bedrock results scoring below this. Default `0`. |

Local and S3 files (`.json` guidelines and `.pdf` manuals) are read at startup, so restart the backend after changing them. With Bedrock, sync the data source instead.

AWS permissions: `s3:ListBucket` and `s3:GetObject` for S3, or `bedrock:Retrieve` for a knowledge base.

### 3. Run backend

```bash
uvicorn backend.main:app --reload
```

Health checks:

- GET /
- GET /health

### 4. Run frontend

Open frontend/index.html in your browser (or serve frontend/ with any static server).

Example static server:

```bash
python -m http.server 5500 --bind 127.0.0.1 --directory frontend
```

## Known Gaps / Clarifications

- PDF export of chat is not implemented in the current codebase.
- The README previously referenced chat.html and script.js; current frontend uses scheduler.html and app.js.
- package.json in frontend/ references server.js, but server.js is not present.
- `tests/` covers the RAG pipeline (`python -m pytest`, needs `pytest httpx moto[s3]`). The root `test_*.py` files are older manual scripts.

## Example Queries

- Which machines need urgent maintenance?
- Schedule maintenance for Pump-02 next week.
- Why is Pump-02 considered high risk?

## Disclaimer

This project provides AI-assisted recommendations based on available data and heuristic rules.
Final operational decisions should be validated by qualified engineers.
