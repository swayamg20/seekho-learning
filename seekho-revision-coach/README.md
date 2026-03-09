# Seekho Revision Coach

An AI-powered revision for Seekho's video learning platform. It tracks what a learner has watched, generates personalized recaps and quizzes, schedules spaced-repetition recall, and recommends the next video based on mastery gaps.

**[High-Level Design Document](https://claude.ai/public/artifacts/a61a1626-58a9-4472-ad86-fc1d54145b76)**

## How it works

1. **Video processing** — GPT-5.2 extracts concepts from each video transcript and builds a knowledge map
2. **Adaptive quizzing** — Quiz difficulty adjusts based on the learner's current mastery (MCQ for beginners, scenario-based for advanced)
3. **Mastery tracking** — Scores decay over time using an exponential forgetting curve; correct answers consolidate memory and slow the decay
4. **Spaced repetition** — Recall questions are scheduled at intervals proportional to memory strength
5. **Recommendations** — Unwatched videos are scored by concept gap (50%), prerequisite readiness (30%), and forgetting urgency (20%)

## Setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

Copy the env file and add your OpenAI key:

```bash
cp .env.example .env
```

```
OPENAI_API_KEY=sk-your-key-here
OPENAI_MODEL=gpt-4o
SEEKHO_DB_PATH=seekho.db
```

## Running

```bash
uvicorn app.main:app --reload --port 8000
```

- Web UI: http://localhost:8000
- API docs (Swagger): http://localhost:8000/docs

### First time usage

1. Create a learner (Setup tab)
2. Click "Process All Videos" — this calls GPT-4o to extract concepts from the 6 seeded videos (takes ~30s)
3. Pick a video, mark it watched — you'll get a recap + quiz
4. Answer quiz questions, check the dashboard for mastery scores and recommendations

## Simulation

```bash
python simulate.py
```

Simulates 3 learner profiles over 5 days to show how different engagement patterns affect retention:

| Learner | Watches | Quizzes | Recall | Accuracy |
|---------|---------|---------|--------|----------|
| Aarav (Diligent) | all | yes | yes | 75% |
| Priya (Casual) | all | no | no | 50% |
| Rahul (Moderate) | all | yes | no | 60% |

Outputs a comparison table to stdout and saves detailed metrics to `simulation_results.json`.

## API Endpoints

| Method | Endpoint | What it does |
|--------|----------|-------------|
| POST | `/api/learners` | Create a learner |
| POST | `/api/videos/process-all` | Process all video transcripts |
| POST | `/api/session/start` | Mark video watched, get recap + quiz |
| POST | `/api/quiz/answer` | Submit quiz answer |
| GET | `/api/recall/{learner_id}` | Get due recall questions |
| POST | `/api/recall/answer` | Submit recall answer |
| GET | `/api/recommend/{learner_id}` | Get next video recommendation |
| GET | `/api/metrics/{learner_id}` | Learner dashboard metrics |
| GET | `/api/metrics/comparison` | Compare all learners |

## Tech stack

- **Backend**: FastAPI + SQLite
- **LLM**: OpenAI GPT-4o (concept extraction, quiz generation, answer evaluation, recaps)
- **Frontend**: Single-page HTML/JS app (no framework)

## Future improvements

- **Async everywhere** — switch to async SQLite (aiosqlite) and async OpenAI calls so the server doesn't block on LLM responses
- **Pre-computed question banks** — generate and cache questions at video processing time instead of hitting the LLM on every quiz request
- **PostgreSQL + Redis** — swap SQLite for Postgres, keep hot mastery profiles in Redis for fast reads
- **Cheaper LLM routing** — use a lighter model (e.g. gemini-flash) for straightforward tasks like MCQ evaluation, reserve the main model for concept extraction and scenario grading
- **Background workers** — offload video processing and recall scheduling to a task queue (Celery/RQ) instead of doing it inline in the request
- **Batch mastery decay** — run decay recalculation as a periodic job rather than computing it on every read
