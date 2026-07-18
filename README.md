# Mars Agentic Colony

A small Mars colony management prototype for OpenAI Build Week. You are Mission Director: four AI faction advisors propose actions each turn, and you choose which plans to authorize. The game resolves outcomes deterministically so decisions stay understandable.

## Core loop

1. Review colony resources, weather, map, rover, and agent proposals.
2. Select any advisor proposals you want to accept.
3. Advance the turn: buildings/actions apply, upkeep and weather resolve, then agents propose again.

## Run locally

Requires Python 3.10+.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn backend.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The prototype works offline using deterministic fallback proposals.

To enable OpenAI calls, copy `.env.example` values into your shell environment before starting the server:

```bash
export OPENAI_API_KEY="your-key-here"
export OPENAI_MODEL="gpt-5.6-terra"
```

`backend/main.py` contains the isolated Responses API helper and TODO comments. The requested model name is configurable, so it can be updated without changing game logic.

## GPT-5.6 Terra integration points

1. `suggest_actions_with_gpt56`: each faction receives a compact state snapshot and returns 1–2 JSON action proposals.
2. `generate_weather_event_with_gpt56`: optional event narration; numeric weather effects stay deterministic.
3. `explain_state_with_gpt56`: Mission Control answers player questions from the current state.

All three gracefully fall back if no API key is set or a response cannot be parsed.

## Files

- `backend/main.py` — Pydantic game models, FastAPI endpoints, deterministic simulation, and optional GPT functions.
- `frontend/index.html` — judge-friendly single-page layout.
- `frontend/app.js` — API calls, rendering, selections, and interaction.
- `frontend/styles.css` — responsive Mars control-room styling.
- `.env.example` — where to configure the OpenAI model and API key in your environment.

## Build Week notes

- Add your API key only through environment variables; never commit it.
- For Devpost, capture the `/feedback` session ID from this Codex task and include it with your submission materials.
