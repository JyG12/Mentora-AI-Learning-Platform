# AI Service

Flask service that wraps the Claude API. The [backend](../backend) calls this service; nothing else should talk to the LLM provider directly.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then paste your Anthropic API key into .env
```

## Run

```bash
source .venv/bin/activate
python app.py
```

Runs on http://localhost:8001.

## Endpoints

| Method | Path      | Description                                             |
| ------ | --------- | ------------------------------------------------------- |
| GET    | `/health` | Health check                                            |
| POST   | `/chat`   | `{"messages": [{"role": "user", "content": "hi"}]}` → `{"reply": "..."}` |
