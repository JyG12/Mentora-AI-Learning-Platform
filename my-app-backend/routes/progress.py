"""Week progress route: one module's thirteen weeks of quizzes, ticked or not.

  GET /api/classrooms/<module_id>/progress?tz_offset_minutes=
      -> {module_id, workspace_id, semester_start, current_week, weeks_due,
          weeks: [{week, title, questions, quiz, behind}], behind,
          thresholds}

The numbers come from progress.py, which the weekly to-dos (routes/home.py)
read too.
"""

from __future__ import annotations

from datetime import datetime, timezone

from flask import Blueprint, current_app, g, jsonify

import progress
from auth import require_auth
from routes.schedule import _modules, local_day, tz_offset_arg

bp = Blueprint("progress", __name__)


@bp.get("/api/classrooms/<module_id>/progress")
@require_auth
def module_progress(module_id: str):
    try:
        modules, workspaces = _modules(g.user_id)
        module = modules.get(module_id)
        if module is None:
            return jsonify({"error": "That module is not yours."}), 404
        today = local_day(datetime.now(timezone.utc), tz_offset_arg())
        result = progress.load(g.user_id, {module_id: module}, workspaces, today)[module_id]
    except Exception:
        current_app.logger.exception("Could not load week progress for %s", module_id)
        return jsonify({"error": "Unable to load your progress. Please try again."}), 502
    result["workspace_id"] = module["workspace_id"]
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response
