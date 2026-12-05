"""Gunicorn settings for the deployed backend.

Gunicorn reads this file automatically when it starts in this directory, so it
applies whether the service runs `gunicorn app:app` from the Render dashboard
or the fuller command in render.yaml. That matters: a service created from the
dashboard ignores render.yaml entirely, and the settings below are the ones
that make uploads work at all.

The problem they solve: reading a course PDF with Gemini takes tens of seconds
and sometimes minutes. Gunicorn's default worker timeout is 30 seconds, so on
Render the worker was killed mid-extraction and the upload failed, while the
same request worked locally under the Flask development server, which has no
such timeout.
"""

import os

# Match routes/upload.py's EXTRACT_TIMEOUT_SECONDS, which is also what the
# frontend proxy (server.js) and the browser client already allow. Every layer
# now waits the same 10 minutes instead of gunicorn quietly cutting it to 30s.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", 600))

# One worker: the free plan has 512MB and each worker is a full copy of the app.
workers = int(os.environ.get("WEB_CONCURRENCY", 1))

# Threads, so a long upload does not block everything else in that one worker.
# Without them the health check below cannot be answered during an extraction,
# and Render eventually reads the service as dead and restarts it, killing the
# upload it was in the middle of. The work is waiting on Gemini and Supabase,
# not on the CPU, so threads are the right shape for it.
threads = int(os.environ.get("GUNICORN_THREADS", 8))

# Let an in-flight upload finish on a redeploy rather than cutting it off at
# the default 30s; Render sends SIGTERM and waits before forcing the issue.
graceful_timeout = int(os.environ.get("GUNICORN_GRACEFUL_TIMEOUT", 120))

# Render captures stdout, so this puts request logs in the service log.
accesslog = "-"
errorlog = "-"

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
