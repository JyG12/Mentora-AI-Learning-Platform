"""Run separately with python -m ai_service.app, or register embeddings_bp."""

import hmac
import os

from flask import Blueprint, Flask, current_app, jsonify, request

from chunking import EMBEDDING_MODEL, EMBEDDING_DIMENSIONS, DEFAULT_MAX_CHARS, validate_embedding

embeddings_bp = Blueprint("embeddings", __name__)


@embeddings_bp.post("/embeddings")
def embeddings():
    token = os.environ.get("AI_SERVICE_TOKEN")
    if not token:
        return jsonify(error="Embedding service is not configured"), 503
    supplied = request.headers.get("Authorization", "")
    if not hmac.compare_digest(supplied.encode(), f"Bearer {token}".encode()):
        return jsonify(error="Unauthorized"), 401
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error="Expected a JSON object"), 400
    texts = payload.get("texts")
    task = payload.get("task_type", "RETRIEVAL_DOCUMENT")
    if (not isinstance(texts, list) or not 1 <= len(texts) <= 32
            or any(not isinstance(t, str) or not t.strip() or len(t) > DEFAULT_MAX_CHARS for t in texts)
            or task not in ("RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY")):
        return jsonify(error="Expected 1-32 nonempty texts of at most 2000 characters and a retrieval task type"), 400
    if not os.environ.get("GEMINI_API_KEY"):
        return jsonify(error="Embedding service is not configured"), 503
    try:
        from google import genai
        from google.genai import types

        with genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options=types.HttpOptions(timeout=90000)) as client:
            result = client.models.embed_content(
                model=EMBEDDING_MODEL, contents=texts,
                config=types.EmbedContentConfig(
                    task_type=task, output_dimensionality=EMBEDDING_DIMENSIONS,
                ),
            )
        vectors = [validate_embedding(e.values) for e in result.embeddings]
        if len(vectors) != len(texts):
            raise ValueError("Incorrect embedding count")
    except Exception:
        current_app.logger.exception("Embedding generation failed")
        return jsonify(error="Embedding generation failed"), 502
    return jsonify(model=EMBEDDING_MODEL, dimensions=EMBEDDING_DIMENSIONS, embeddings=vectors)


def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 512 * 1024
    app.register_blueprint(embeddings_bp)
    return app


if __name__ == "__main__":
    from dotenv import load_dotenv

    load_dotenv("ai_service/.env.local")
    create_app().run(host="127.0.0.1", port=int(os.environ.get("AI_PORT", "8001")))
