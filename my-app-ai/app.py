"""AI service.

Wraps the Claude API behind a small HTTP interface so the backend
never talks to the LLM provider directly.
"""

import os

import anthropic
from dotenv import load_dotenv
from flask import Flask, jsonify, request

load_dotenv()

MODEL = "claude-opus-5"
SYSTEM_PROMPT = "You are a helpful assistant for this application. Be concise."

app = Flask(__name__)
client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment


@app.get("/health")
def health():
    return jsonify({"status": "ok", "service": "ai", "model": MODEL})


@app.post("/chat")
def chat():
    """Accept {"messages": [{"role": "user"|"assistant", "content": "..."}]}
    and return {"reply": "..."}."""
    payload = request.get_json(silent=True)
    messages = (payload or {}).get("messages")
    if not messages:
        return jsonify({"error": "Request body must include 'messages'"}), 400

    try:
        response = client.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM_PROMPT,
            messages=messages,
        )
    except anthropic.AuthenticationError:
        return jsonify({"error": "Invalid ANTHROPIC_API_KEY"}), 500
    except anthropic.RateLimitError:
        return jsonify({"error": "Rate limited by the Claude API, try again shortly"}), 429
    except anthropic.APIStatusError as e:
        return jsonify({"error": f"Claude API error ({e.status_code})"}), 502
    except anthropic.APIConnectionError:
        return jsonify({"error": "Could not reach the Claude API"}), 502

    if response.stop_reason == "refusal":
        return jsonify({"error": "The model declined to answer this request"}), 200

    reply = "".join(block.text for block in response.content if block.type == "text")
    return jsonify({"reply": reply, "model": response.model})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8001)), debug=True)
