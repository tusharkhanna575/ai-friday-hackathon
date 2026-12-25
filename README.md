# AI Maintenance Scheduling Assistant

[![CI](https://github.com/tusharkhanna575/ai-friday-hackathon/actions/workflows/ci.yml/badge.svg)](https://github.com/tusharkhanna575/ai-friday-hackathon/actions/workflows/ci.yml)
[![CodeQL](https://github.com/tusharkhanna575/ai-friday-hackathon/actions/workflows/codeql.yml/badge.svg)](https://github.com/tusharkhanna575/ai-friday-hackathon/actions/workflows/codeql.yml)

Ask a question about factory equipment and get an answer from the maintenance documents, with sources. The app also ranks machines by failure risk and schedules the work on a calendar.

It started as a team hackathon prototype with [Rohitsonvane88](https://github.com/Rohitsonvane88). It suits demos and learning, and is **not a safety system**. See [Known limits](#known-limits).

**Contents:** [Local setup](#local-setup) · [How it works](#how-it-works) · [Design decisions](#design-decisions) · [Configuration](#configuration) · [Deploy](#deploy) · [API](#api) · [Contributing](#contributing) · [Known limits](#known-limits)

## Local setup

You need [Git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/getting-started/installation/). uv installs Python 3.12 if you don't have it.

**1. Get the code and dependencies**

```bash
git clone https://github.com/tusharkhanna575/ai-friday-hackathon.git
cd ai-friday-hackathon
uv sync
```

The first `uv sync` downloads PyTorch, so it can take a few minutes.

**2. Create your settings file**

```bash
cp .env.example .env                 # macOS or Linux
Copy-Item .env.example .env          # Windows PowerShell
```

Set `GENAI_API_KEY` in `.env`. For an OpenAI-compatible gateway, also set `GENAI_BASE_URL` and `GENAI_MODEL`. Without a key the app still runs, but it shows the matching passages instead of a written answer. Never commit `.env`.

**3. Start it**

```bash
uv run uvicorn backend.main:app --reload
```

| Open | For |
| --- | --- |
| http://127.0.0.1:8000/app/ | Dashboard |
| http://127.0.0.1:8000/app/scheduler.html | Calendar and chat |
| http://127.0.0.1:8000/docs | API docs |
| http://127.0.0.1:8000/ready | `ready` once the documents are loaded |

**4. Check it works.** In the chat, ask "Is 65 Nm of torque dangerous?" The answer should mention the 60 Nm limit and list its sources.

### If something goes wrong

| What you see | What to do |
| --- | --- |
| Replies start with "Most relevant entries in the knowledge base" | The LLM isn't answering, or its answer failed a check. The server log says which. |
| "The safety check couldn't read this question" | The LLM call failed or returned an unexpected label. Check the key, URL and model name. |
| Log says `Embedding model unavailable` | The model couldn't download from Hugging Face. Search still works, on keywords only. |
| The browser asks for an API key | `APP_API_KEYS` is set. Enter one of those keys. |
| Port 8000 is in use | Add `--port 8001` to the start command and use that port in the links. |

## How it works

```mermaid
flowchart TD
    Q[Question] --> R{Safety rules}
    R -->|hazard, unsafe, attack, off-topic| F[Fixed reply]
    R -->|ok| L{LLM safety check}
    L -->|flagged| F
    L -->|picks a skill| S[Search: BM25 + embeddings]
    D[(Documents: folder, S3 or Bedrock KB)] --> S
    S -->|nothing found| N[Says so]
    S --> A[LLM answers from the passages]
    A --> C{Answer check}
    C -->|cited, numbers match| O[Answer with sources]
    C -->|fails| P[Shows the passages instead]
```

| Path | Contents |
| --- | --- |
| `backend/api/` | Routes, request models, API keys and rate limit |
| `backend/services/` | Chunking, retrieval, guardrails, RAG, failure model, storage |
| `backend/prompts/` | Prompts and skills, as Markdown |
| `backend/data/` | Sample documents and machine logs |
| `frontend/` | Dashboard and calendar, in plain HTML, CSS and JavaScript |
| `tests/` | Tests and labelled question sets |
| `scripts/` | Scoring scripts, and a Windows start script |

## Design decisions

| Decision | Why | Cost, and when to change it |
| --- | --- | --- |
| **BM25 and embeddings together** | BM25 finds exact terms such as "HDF" or "60 Nm". Embeddings find paraphrases. | Two rankings to combine. Reciprocal rank fusion does it by rank, because the two scores aren't on the same scale. |
| **Chunks follow document structure** | Fixed sizes cut definitions and procedures in half. See the results below. | Relies on recognisable headings. Unstructured text falls back to sentences. |
| **800-character chunks** | MiniLM ignores input past 256 tokens, about 1,000 characters. | Change it if you change the embedding model. |
| **No vector database** | The sample has 32 passages. Keyword search over 10,000 took 23 ms in a test. | Vectors are rebuilt at every start. Move to a vector store or Bedrock KB when that gets slow. |
| **Rules, then an LLM safety check** | Rules are instant and work when the LLM is down, but they caught 0 of 13 unseen hazard, unsafe and attack messages. | One extra LLM call per question. |
| **Prompts split into skills** | Only the instructions for this kind of question are sent, and each can be tested alone. The safety check picks the skill, so it adds no call. | A wrong pick gives a weaker answer. Safety rules stay in `base.md` for that reason. |
| **Failed answers become passages** | A wrong limit is worse than a plain quote from the manual. | Some good answers are rejected, such as ones that convert units. |
| **SQLite** | No server to run, and events survive a restart. | One host only. `storage.py` is the only file to replace for Postgres. |
| **Shared API keys** | Simple protection for a demo. | No users or roles. Use SSO before real use. |

### Chunking results

32 labelled questions, keyword search only (`uv run python scripts/compare_chunking.py`):

| Strategy | Right passage first | In top 3 | Context sent (chars) |
| --- | --- | --- | --- |
| Fixed 300/50 | 27 | 29 | 550 |
| Fixed 800/100 | 29 | 30 | 1349 |
| Sentences, 800 | 27 | 30 | 1255 |
| **Structure-aware** | **29** | **30** | **451** |

The retriever was tuned on 20 of these questions, and the manual is only 3 pages. Test again with your own documents.

### Prompts and skills

- `base.md`: rules for every answer (facts, citations, safety)
- `screen.md`: the safety check
- `skills/diagnose`: readings, symptoms and faults
- `skills/schedule`: booking and planning, using the same slots the calendar shows
- `skills/lookup`: facts, definitions, procedures and lists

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

## Contributing

Everyone is welcome to suggest changes.

### Ways to help

| You want to | Do this |
| --- | --- |
| Report a bug | Open an [issue](https://github.com/tusharkhanna575/ai-friday-hackathon/issues) with the steps, what you expected and what happened. Remove keys and personal data from logs. |
| Report a security problem | Don't open a public issue. Use **Report a vulnerability** on the [Security tab](https://github.com/tusharkhanna575/ai-friday-hackathon/security), or contact the owner if it isn't there. |
| Suggest a feature | Open an issue first, so we can agree on it before you build it. |
| Improve an answer | Add the question to `tests/answer_cases.json`, then change the prompt. |
| Report a missed hazard | Add the message to `tests/guardrail_cases.json`, then add a rule. Keep `guardrail_unseen.json` for scoring only, and never write rules to match it. |
| Add a skill | Create `backend/prompts/skills/<name>/SKILL.md` with `name` and `description`, then restart. The description decides when it is used. |

Only submit documents, data and code you have the right to publish. No company-internal URLs, manuals or customer data.

### Make a change

Without write access, fork the repo first and clone your fork.

```bash
git checkout -b fix/short-description
# make the change and add a test for it
uv run ruff check .
uv run pylint backend scripts
uv run pytest --cov
git commit -am "Fix the calendar date for weekly jobs"
git push -u origin fix/short-description
```

Then open a pull request into `main` that says what changed, why, and how you tested it.

If you changed a prompt or guardrail, also run these with your LLM key and paste the totals into the pull request. CI can't, because it has no key:

```bash
uv run python scripts/check_prompts.py
uv run python scripts/check_guardrails.py
```

### Checks on every pull request

| Check | Fails when | Required to merge |
| --- | --- | --- |
| `lint` | Ruff or Pylint finds anything (Pylint must score 10/10), or the JavaScript doesn't parse | Yes |
| `test` | A test fails, or coverage drops below 90% | Yes |
| `image` | The Docker image doesn't build | Yes |
| `CodeQL` | It finds an error, or a security problem rated high or critical | Yes |
| `sonarqube` | The SonarQube Cloud scan can't run. It is skipped if no token is set. | No |

Pylint and Ruff settings are in `pyproject.toml`. If a Pylint rule is wrong for one line, disable it there with a comment saying why.

### Branch protection

The rules for `main` are in `.github/rulesets/main.json`:

- Changes go through a pull request. No direct pushes.
- All required checks pass, on a branch that is up to date with `main`.
- Review comments are resolved.
- No force pushes, and `main` can't be deleted.
- No bypass, including for admins.

No approval is required, because GitHub doesn't let you approve your own pull request and there is one maintainer. When a second joins, set `required_approving_review_count` to 1.

The file does nothing by itself. A repo admin turns it on once, after these workflows are on `main`: **Settings > Rules > Rulesets > New ruleset > Import a ruleset**, then choose the file. If you rename a CI job, update the ruleset too, or pull requests will wait forever for the old name.

### SonarQube Cloud

Optional, and set up once by the repo owner:

1. Sign in to [SonarQube Cloud](https://sonarcloud.io) with GitHub and import this repo.
2. Turn off **Automatic Analysis** in the project's Administration settings. It conflicts with the CI scan.
3. Check that the organization and project key match `sonar-project.properties`.
4. Create a token, and add it to the GitHub repo as an Actions secret named `SONAR_TOKEN`.

Pull requests from forks skip the scan, because GitHub doesn't share secrets with them.

## Known limits

- Everyone shares the same API keys. There are no user accounts, roles or audit trail.
- SQLite and the in-memory rate limit suit one container.
- Equipment profiles in `backend/services/equipment.py` are demo data.
- The failure model trains on the bundled sample, so `/schedule` scores for those same rows are optimistic. On a held-out 20% it caught 66% of failures, and 55% of its alerts were right.
- Without a named day, chat suggests a slot one month out, even for critical machines.
- The safety rules only catch wording they know, and the answer check compares numbers, not meaning. "90 Nm is within limits" passes if the user asked about 90 Nm. Never use this in place of alarms, lockout or site procedures.

## Disclaimer

This project provides AI-assisted recommendations based on available data and heuristic rules.
Final operational decisions should be validated by qualified engineers.
