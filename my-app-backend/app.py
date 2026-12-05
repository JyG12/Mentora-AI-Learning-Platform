"""Backend API server.

Serves the frontend's API requests. AI work (document extraction, deck
synthesis, Protege chat) is done with the server's Gemini key in gemini.py;
the frontend never holds an AI key of its own.
"""

import os

from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask_cors import CORS

from auth import auth_bp
from routes.academic_calendar import bp as academic_calendar_bp
from routes.ai import bp as ai_bp
from routes.classrooms import bp as classrooms_bp
from routes.evaluation import bp as evaluation_bp
from routes.plan import bp as plan_bp
from routes.progress import bp as progress_bp
from routes.outcome_accuracy import bp as outcome_accuracy_bp
from routes.protege import bp as protege_bp
from routes.home import bp as home_bp
from routes.notifications import bp as notifications_bp
from routes.tasks import bp as tasks_bp
from routes.schedule import bp as schedule_bp
from routes.calendar import bp as calendar_bp
from routes.timetable import bp as timetable_bp
from routes.focus import bp as focus_bp
from routes.friends import bp as friends_bp
from routes.rooms import bp as rooms_bp
from routes.shop import bp as shop_bp
from routes.dashboard import bp as dashboard_bp
from routes.integrations import bp as integrations_bp
from routes.upload import MAX_UPLOAD_BYTES
from routes.upload import bp as upload_bp
from supabase_client import get_supabase

load_dotenv(".env.local")
load_dotenv()

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES
CORS(app)  # allow the Vite dev server (localhost:5173) to call this API
app.register_blueprint(auth_bp)  # /api/register, /api/login, /api/logout, ...
app.register_blueprint(upload_bp)
app.register_blueprint(dashboard_bp)
app.register_blueprint(classrooms_bp)  # /api/classrooms: the modules tables behind the classroom pages
app.register_blueprint(evaluation_bp)  # /api/attempts, /api/mastery: the evaluation loop
app.register_blueprint(plan_bp)  # /api/classrooms/<id>/plan: the weekly plan and assessments
app.register_blueprint(progress_bp)  # /api/classrooms/<id>/progress: which weeks are done
app.register_blueprint(outcome_accuracy_bp)  # /api/outcome-accuracy: how well outcomes are extracted
app.register_blueprint(protege_bp)  # /api/protege/*: teach-back with the student and invigilator agents
app.register_blueprint(ai_bp)  # /api/synthesise, /api/chat
app.register_blueprint(home_bp)  # /api/home: the dashboard in one request
app.register_blueprint(notifications_bp)
app.register_blueprint(tasks_bp)
app.register_blueprint(schedule_bp)  # /api/deadlines, /api/schedule/generate: the revision planner
app.register_blueprint(calendar_bp)  # /api/calendar/events
app.register_blueprint(timetable_bp)  # /api/calendar/timetable: Import timetable from STARS
app.register_blueprint(focus_bp)  # /api/focus: the focus timer's blocks and the mascot's XP
app.register_blueprint(friends_bp)  # /api/friends: name#tags, friend requests, friends' focus time
app.register_blueprint(rooms_bp)  # /api/rooms: study rooms, friends each on their own timer
app.register_blueprint(shop_bp)  # /api/shop: focus coins spent on the mascot
app.register_blueprint(integrations_bp)  # /api/integrations/google
app.register_blueprint(academic_calendar_bp)  # /api/academic-calendar: NTU teaching weeks


@app.get("/api/health")
def health():
    """Liveness plus a config check: which required variables are set
    (never their values), so a misconfigured deploy is obvious."""
    configured = {
        name: bool(os.environ.get(name))
        for name in (
            "AUTH0_DOMAIN",
            "AUTH0_CLIENT_ID",
            "AUTH0_CLIENT_SECRET",
            "NEXT_PUBLIC_SUPABASE_URL",
            "NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY",
            "SUPABASE_SECRET_KEY",
            "GEMINI_API_KEY",
            "GOOGLE_CLIENT_ID",
            "GOOGLE_CLIENT_SECRET",
            "GOOGLE_REDIRECT_URI",
            "GOOGLE_TOKEN_ENCRYPTION_KEY",
            "ALLOWED_RETURN_ORIGINS",
        )
    }
    return jsonify({"status": "ok", "service": "backend", "configured": configured})


@app.get("/api/todos")
def todos():
    """Return todos from Supabase."""
    try:
        response = get_supabase().table("todos").select("*").execute()
    except Exception:
        app.logger.exception("Supabase todos query failed")
        return jsonify({"error": "Unable to load todos"}), 502

    return jsonify(response.data)


@app.errorhandler(413)
def too_large(_):
    if request.path == "/api/me/avatar":
        return jsonify({"error": "That photo is larger than 2 MB. Please choose a smaller one."}), 413
    limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return jsonify({"error": f"File is larger than {limit_mb}MB"}), 413


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=True)
