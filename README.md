# AI-Driven Maintenance Scheduling Assistant

A FastAPI backend and static frontend for maintenance planning:

- **Chat** that answers from your maintenance documents and cites them
- **Failure prediction** (random forest) that ranks machines for maintenance
- **Calendar** for scheduling the work

## Quick start

```bash
cp .env.example .env      # add GENAI_API_KEY for generated answers
uv sync
uv run uvicorn backend.main:app --reload
```

Open http://127.0.0.1:8000/app/. API docs are at `/docs` (development only). On Windows, `scripts/start-local.ps1` sets up a virtual environment and starts everything.

## How the chat works

1. **Safety rules:** hazard reports get a fixed "stop and tell your supervisor" reply. Requests to defeat a safety device, prompt attacks and off-topic messages are refused. Instant, no LLM call.
2. **LLM safety check:** one short extra LLM call that catches wording the rules don't know and picks the prompt skill. If it fails, chat carries on with the rules alone and warns the user.
3. **Retrieval:** BM25 and MiniLM embeddings, merged by rank. If the embedding model can't load, it uses BM25 alone.
4. **Answer:** the LLM sees only the retrieved passages and must cite them. Emails and phone numbers are masked before anything is sent.
5. **Answer check:** the passages are shown instead if the LLM fails, cites nothing real, gives a number its cited passages don't contain, or advises defeating a safety device.

### Prompts and skills

Prompts are Markdown files in `backend/prompts/`:

- `base.md`: rules for every answer (facts, citations, safety)
- `screen.md`: the safety check
- `skills/<name>/SKILL.md`: extra instructions for one kind of question. Only the chosen one is sent.

| Skill | Used for |
| --- | --- |
| `diagnose` | Readings, symptoms and faults |
| `schedule` | Booking and planning. Gets the same slots the calendar shows. |
| `lookup` | Facts, definitions, procedures and lists |

To add a skill, create `skills/<name>/SKILL.md` with `name` and `description`, then restart. The description is how the safety check decides when to use it. Keep safety rules in `base.md`, because a skill can be picked wrongly.

After any prompt change, score it with your model:

```bash
uv run python scripts/check_prompts.py
```

### Guardrail limits

The rules only catch wording they know. On `tests/guardrail_unseen.json`, which they were not written against, they catch none of the 13 hazard, unsafe and attack messages, so **run with an LLM configured** and measure both layers with your model:

```bash
uv run python scripts/check_guardrails.py
```

The answer check compares numbers and units, not meaning. "90 Nm is within limits" passes if the user asked about 90 Nm. This assistant is not a safety system and must not replace alarms, lockout or site procedures.

### Chunking

`backend/services/chunking.py` splits on document structure: headings start new chunks, definitions get their own, and procedures stay whole, even across pages. Longer text splits between sentences at 800 characters, because MiniLM ignores input past 256 tokens. Each chunk carries its heading path.

Results on the 32 labelled questions in `tests/`, keyword search only (`python scripts/compare_chunking.py`):

| Strategy | Right passage first | In top 3 | Context sent (chars) |
| --- | --- | --- | --- |
| Fixed 300/50 | 27 | 29 | 550 |
| Fixed 800/100 | 29 | 30 | 1349 |
| Sentences, 800 | 27 | 30 | 1255 |
| **Structure-aware** | **29** | **30** | **451** |

The bundled manual is 3 pages, so rerun this with your own documents and questions.

## Configuration

Set these in `.env` or the environment. `.env.example` lists them all.

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | `production` refuses to start without `APP_API_KEYS` and turns off `/docs`. |
| `APP_API_KEYS` | Comma-separated keys. Clients send one as `X-API-Key`. |
| `CORS_ORIGINS` | Allowed origins, if the frontend is hosted elsewhere. |
| `CHAT_RATE_LIMIT` | Chat requests per minute per client. Default 20. |
| `DATA_DIR` | SQLite database and uploaded logs. Default `./var`. |
| `GENAI_API_KEY` | LLM key (`OPENAI_API_KEY` and `API_KEY` also work). Without one, `/chat` returns passages. |
| `GENAI_BASE_URL`, `GENAI_MODEL` | OpenAI-compatible gateway and model. Default: OpenAI, `gpt-4o-mini`. |
| `KNOWLEDGE_SOURCE` | Local folder or `s3://bucket/prefix` with `.json`, `.pdf`, `.md` or `.txt` files. |
| `BEDROCK_KB_ID` | Use this Bedrock Knowledge Base instead. It does its own chunking. |
| `BEDROCK_KB_MIN_SCORE` | Drop Bedrock results scoring below this. |

Local and S3 files are read at startup, so restart the backend after changing them. With Bedrock, sync the data source instead.

AWS permissions: `s3:ListBucket` and `s3:GetObject` for S3, or `bedrock:Retrieve` for a knowledge base.

Scanned PDFs need OCR first; files with no text are skipped with an error in the log.

## Deploy

```bash
docker build -t maintenance-assistant .
docker run -p 8000:8000 --env-file .env -e APP_ENV=production -v maintenance-data:/data maintenance-assistant
```

Put it behind HTTPS. Use `/health` for liveness and `/ready` for readiness.

## API

| Endpoint | Purpose |
| --- | --- |
| `POST /chat` | Ask a question. Returns the answer, `sources` and suggested slots. |
| `GET /schedule?limit=20` | Highest-priority machines, one a day from tomorrow |
| `GET /machine/{id}` | Latest reading for a machine |
| `POST /upload` | Replace the machine logs (CSV with the same columns as `backend/data/logs.csv`) |
| `/api/v1/scheduler/events` | List (`GET`), create (`POST /bulk`) and update (`PUT /{id}`) calendar events |
| `/api/v1/scheduler/recommendations` | Suggested slots for a prompt |
| `/api/v1/equipment/list`, `/profiles` | Equipment and its status |
| `/schedules` | Simple schedule records |

## Tests

```bash
uv run pytest
```

## Known limits

- Everyone shares the same API keys. There are no user accounts, roles or audit trail.
- SQLite and the in-memory rate limit suit one container.
- Equipment profiles in `backend/services/equipment.py` are demo data.
- The failure model trains on the bundled sample, so `/schedule` scores for those same rows are optimistic. On a held-out 20% it caught 66% of failures, and 55% of its alerts were right.
- Without a named day, chat suggests a slot one month out, even for critical machines.

## Disclaimer

This project provides AI-assisted recommendations based on available data and heuristic rules.
Final operational decisions should be validated by qualified engineers.
