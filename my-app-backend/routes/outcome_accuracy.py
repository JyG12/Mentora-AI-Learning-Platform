"""How accurately learning outcomes are extracted (outcome_accuracy.py).

  GET /api/outcome-accuracy   admin: {overall, by_prompt_version, outlines, edits_tracked}

For the team, not students: precision and recall of the outcome extraction,
worked out from what students kept, reworded, dropped and added. The same
report prints as a table with `python -m scripts.outcome_accuracy`.
"""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify

import outcome_accuracy
from auth import require_admin

bp = Blueprint("outcome_accuracy", __name__)


@bp.get("/api/outcome-accuracy")
@require_admin
def report():
    try:
        result = outcome_accuracy.load()
    except Exception:
        current_app.logger.exception("Could not build the outcome accuracy report")
        return jsonify({"error": "Unable to build the report. Please try again."}), 502
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response
