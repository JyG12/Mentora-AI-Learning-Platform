# Backend

Person 4's chunking/embedding implementation and team integration steps: [PERSON4.md](PERSON4.md).

Flask API server. Handles requests from the frontend and does the AI work (reading uploads, building study decks, Protege chat) with the server's Gemini key, see `gemini.py`. Users never bring their own key.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env.local
```

Set `GEMINI_API_KEY` (Google AI Studio; the key's Google Cloud project must have the Gemini API enabled), `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and `SUPABASE_SECRET_KEY` in `.env.local` (Supabase project → Settings → API Keys). The secret key stays server-side: the backend uses it to create and read `public.users` rows because, with Auth0, Supabase cannot identify the caller. The backend loads `.env.local` first and keeps the existing `.env` fallback.

### Auth0

Authentication is [Auth0](https://auth0.com); the frontend keeps its own login and registration forms and the backend calls Auth0's Authentication API for it. Fill in `AUTH0_DOMAIN`, `AUTH0_CLIENT_ID` and `AUTH0_CLIENT_SECRET` (Auth0 dashboard → Applications → your app → Settings) in `.env.local`, and `AUTH0_CONNECTION` if the database connection is not the default `Username-Password-Authentication`.

On the Auth0 application, **Settings → Advanced → Grant Types** must have **Password** ticked (the backend uses the password-realm grant for `/api/login`), and the database connection must be enabled for the application (**Connections** tab). Password reset emails send users to Auth0's own reset page; nothing needs to be registered for that.

Then apply the migrations, in this order (the file names do not sort into it):

```bash
for f in 20260916000000_users_auth0 20260915000200_documents_chunks 20260916000000_chunk_pipeline 20260916000001_pdf_ingestion 20260915000100_storage_buckets 20260923000000_course_plan 20260923000100_classrooms 20260923000200_protege_sessions 20260923000300_ingestion_result 20260923000000_calendar_events 20260923000001_calendar_event_type 20260923000002_google_calendar 20260924000000_calendar_event_types 20260924000100_calendar_event_color; do
  psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f migrations/$f.sql
done
```

Then the later ones, in file-name order: `20261004000000_assessment_format`, `20261004000100_content_week_range`, `20261007000000_quiz_sessions`, `20261013000000_week_progress` (the quiz-only views behind `GET /api/classrooms/<id>/progress`) and `20261013000100_assessment_events` (`calendar_events.assessment_id`, which ties an assessment to its calendar event so a date changed in either place reaches the other). Without `psql`, paste each file into the Supabase SQL Editor.

`users_auth0` switches `users.user_id` to the Auth0 user id; `documents_chunks` adds the documents / extractions / chunks tables (pgvector), `chunk_pipeline` the RPCs that write and search them, and `storage_buckets` the private buckets for originals and large extraction payloads. `pdf_ingestion` is for the async job tracking not built yet. Without the buckets, uploads still store their text and chunks; the response then carries `original_error`. `course_plan` adds the tables below, `classrooms` the columns the classroom pages need, and `protege_sessions` the teach-back sessions plus the `topic_mastery` view.

### Course plan and question bank (`20260923000000_course_plan.sql`)

The whiteboard design, keyed by module + teaching week so re-uploading a syllabus never orphans anything:

| Table | One row per | Filled by |
| ----- | ----------- | --------- |
| `module_weeks` | module × teaching week (1–13): lecture topic, tutorial topic, links to that week's uploads, `confirmed` | AI from the course outline; edited and confirmed by the student |
| `assessments` | planned quiz / midterm / final / assignment: week, weight, `due_date` (null until confirmed) | AI from the course outline; date confirmed by the student |
| `module_contents.summary`, `question_types`, `question_trends`, `week_confirmed` | every upload | AI when the upload is read |
| `learning_outcomes.teaching_week` | outcome | AI, tied to a week when the outline says so |
| `questions` | generated MCQ / flashcard / short answer, with its source upload, week and outcome | AI (deck synthesis) or the student |
| `attempts` | every answer a student gives, `score` 0..1 | the app |
| `user_week_mastery` (view) | student × module × week: latest score per question, averaged | derived |

Filled today: uploads are filed under their type (below), the syllabus fills `module_weeks` + `assessments` + `learning_outcomes` as soon as it is uploaded, every other upload gets its `summary` and week (below), decks go to `questions`, Evaluation answers to `attempts`, and teach-back to `protege_sessions`.

### Course plan (`routes/plan.py`)

A course outline says what each teaching week covers and when the assessments fall. `gemini.extract_course_plan` reads it once and the student corrects it, which is the charter's editable checklist:

| Route | Does |
| ----- | ---- |
| `GET /api/classrooms/<id>/plan` | the weekly plan and assessments |
| `POST /api/classrooms/<id>/plan/extract` | read the module's course outline into them |
| `PUT /api/classrooms/<id>/plan` | the student's edits, stored `confirmed` |
| `PATCH /api/classrooms/<id>/plan/weeks/<n>` | edit one week's topics or set `confirmed`; only the fields sent change |
| `PATCH /api/classrooms/<id>/plan/assessments/<assessment_id>` | edit one assessment, set its `due_date`, or set `confirmed` |

Uploading a `course_outline` reads it into the plan straight away (`course_plan.build_from_outline`, called from `/api/upload`); `plan/extract` is for re-reading it. Like chunking this is best effort: if Gemini cannot read the outline the upload still succeeds, with `plan_built: false` and a `plan_error` saying why.

Every other upload (`lecture_notes`, `tutorial`, `quiz`, `midterm`, `final`) gets `gemini.analyse_upload`: a short `summary`, a `week_number`, and for tutorials and past papers `question_types` and `question_trends`, all saved on its `module_contents` row. A "Week N" in the filename wins over the AI's guess; otherwise the AI matches the document against the plan's weekly topics. Lecture notes and tutorials are then linked from that week's `module_weeks.lecture_content_id` / `tutorial_content_id` (newest upload wins; the row is created if no outline has been read yet). Past papers are joined to the plan by `week_number` only. The upload response carries `analysed` and `analysis`, or `analysis_error`.

A PATCH that changes a field also sets `confirmed: true`, unless the body sends `confirmed: false`, so a re-extraction never overwrites what the student typed. Invalid values are a 400, not silently dropped.

Everything AI writes arrives `confirmed = false`, and a re-extraction skips any row the student has already confirmed, so correcting the plan is always safe. The prompt is told to leave `due_date` null unless the outline states a real calendar date: a blank the student fills beats a wrong date they never notice. The outline's learning outcomes arrive as `status='pending', source='ai'` for the Outcomes tab to confirm or dismiss; a dismissed one is kept as a tombstone so the next extraction does not suggest it again.

### Learning outcome accuracy (`20261011000400_outcome_accuracy.sql`)

How well outcomes are extracted from course outlines, worked out from what students do with them (`outcome_accuracy.py`). For the team, not shown to students.

| Student did | Means | Counts as |
| ----------- | ----- | --------- |
| left an AI outcome as written | AI was right | kept |
| reworded it | right idea, wrong words | edited |
| dropped it (dismissed tombstone) | AI was wrong | dropped |
| typed their own after the outline | AI missed it | added |

- **precision** = (kept + edited) / (kept + edited + dropped): how much of what it found was right
- **recall** = (kept + edited) / (kept + edited + added): how much of the real list it found
- **exact** = kept / (kept + edited + dropped): right *and* worded right

Outcomes arrive already accepted, so an untouched list looks perfect either way: only **reviewed** outlines (something dropped, reworded, added or ticked off) are counted; the rest are listed separately. Every extracted outcome stores `ai_text` (what the AI wrote) and `prompt_version` (the model plus a fingerprint of `PLAN_PROMPT`, so it changes by itself when the prompt is edited), which splits the report by prompt to compare a change before and after.

```bash
python -m scripts.outcome_accuracy          # a table, read-only
curl -H "Authorization: Bearer $TOKEN" http://localhost:8000/api/outcome-accuracy   # JSON, ADMIN_EMAILS only
```

Blind spot: clearing the whole list at once deletes the AI's outcomes rather than dismissing them, so those drops are not seen. Without the migration, extraction still works (outcomes are saved without the two columns) and the report treats rewording as kept.

### Study planner (`schedule.py`, `routes/schedule.py`)

The charter's adaptive scheduling engine. `POST /api/schedule/generate` scores everything worth revising into one queue across the student's modules (`schedule.build_queue`: an assessment within 28 days pulls by `weight / (days + 1)`, a topic pulls by `1 - mastery`, never-assessed topics count as half known), then places one block a day for the next fortnight in the first free slot between 9am and 9pm local that no calendar event occupies (`schedule.plan_revision`). Each pick's score decays so consecutive days rotate topics. Blocks are ordinary `calendar_events` rows typed `Revision` whose description starts with `[protege-plan]`, which is how a rerun finds and replaces its own future blocks and nothing else. The block length defaults to the profile's `daily_goal_minutes`.

`GET /api/deadlines` is the same data read the other way: dated assessments from every module's plan, plus the calendar events saved with the type `Quiz`, `Exam` or `Deadline` (Google's included), for the Tests & Deadlines page. Each row carries `event_type`, the type as saved, beside the page's coarser `type`.

### NTU academic calendar (`20261011000200_academic_calendar.sql`)

The calendar page labels every view with the NTU week it shows: 5-11 Oct 2026 is "Week 8 · AY26/27 S1". NTU publishes one academic calendar a year and every student has the same one, so an admin enters it once and it is stored once (`academic_semesters`, `academic_weeks`, `academic_holidays`). The calendar states periods ("Teaching Weeks 1-7: 10 Aug - 27 Sep"); `academic_calendar.py` cuts them into dated weeks (Week 0 if there is one, Weeks 1-13, Recess, Revision, Exam weeks) and reports anything that does not add up.

| Route | Does |
| ----- | ---- |
| `GET /api/academic-calendar` | every stored semester with its weeks, holidays and short name (`AY26/27 S1`) |
| `POST /api/academic-calendar` | admin only (`ADMIN_EMAILS`): the calendar PDF as `file` (read by Gemini), or the periods as JSON; `dry_run=true` previews |

```bash
# Preview what Gemini read, check the weeks and warnings, then save it.
curl -H "Authorization: Bearer $TOKEN" -F file=@"AY2026-27 Academic Calendar.pdf" -F dry_run=true http://localhost:8000/api/academic-calendar
curl -H "Authorization: Bearer $TOKEN" -F file=@"AY2026-27 Academic Calendar.pdf" http://localhost:8000/api/academic-calendar
```

Without Gemini, send the periods as JSON instead:

```json
{"academic_year": "2026/2027", "semesters": [{"name": "Semester 1", "periods": [
  {"week_type": "teaching", "first_teaching_week": 1, "last_teaching_week": 7, "start_date": "2026-08-10", "end_date": "2026-09-27"},
  {"week_type": "recess", "start_date": "2026-09-28", "end_date": "2026-10-04"},
  {"week_type": "teaching", "first_teaching_week": 8, "last_teaching_week": 13, "start_date": "2026-10-05", "end_date": "2026-11-15"}
]}]}
```

Re-entering a semester replaces its weeks and keeps its id. The planner (`schedule.py`) still dates "Week N" from the workspace start date with recess after week 7; switching it to these weeks is a follow-up.

### Evaluation and Protege Mode (`20260923000200_protege_sessions.sql`)

The loop the adaptive features depend on. Both modes produce a 0..1 score for a module and teaching week, and `topic_mastery` averages them, so teaching a topic counts the same as answering its questions:

```
Evaluation answer -> attempts         -> user_week_mastery -\
                                                             topic_mastery -> dashboard, gate, resurfacing
Teach-back        -> protege_sessions ----------------------/
```

**Protege Mode is the student teaching, not the AI tutoring.** Each turn runs two agents in order (`gemini.py`):

1. `protege_invigilate` marks the explanation against the module's retrieved passages and returns `{understanding, accurate, inaccuracies, gaps, complete, feedback}`. Structured output; never shown verbatim.
2. `protege_group_turn` writes the replies of 1 to 3 classmates who have not studied the topic, in one call. The lead (rotating each answer) asks about the first gap the invigilator found; the others may react or add one question.

#### Mentora AI chat settings (`20261024000000_protege_settings.sql`)

The Chat settings overlay (spec: `MENTORA_SETTINGS.md`) stores one `protege_settings` row per student per module: how many classmates take part (the first N of three, all three always kept; a row saved with a fourth reads as three), creativity (the classmates' temperature), answers per topic, and each classmate's name, personality, length and challenge level. The choices and their prompt wording live in `protege_catalogue.py`. No row means the defaults, which match the chat from before settings: one curious classmate called Mentora. Settings never reach `protege_invigilate`, so scores mean the same for everyone. Each classmate message in a transcript carries `agent` (`a1`-`a3`) and the `name` it had then; older messages without `agent` are `a1`.

When the overlay closes with classmates added or removed, `POST /api/protege/chat/members` compares the chat's stored members (`opening.members` on its first topic) with the settings and appends `leave` and `join` entries to the live topic, written by `protege_member_lines` or, if that fails, the catalogue's fallback lines. Calling it twice adds nothing. Entries with `event` are not teaching: marking, recaps, the answer count and lead rotation skip them; only the classmates' own call sees them.

Topics are ranked weakest-first from `topic_mastery`, so a forgotten week 2 topic outranks a fresh week 7 one: teach-back is the spaced-repetition mechanism. The Evaluation gate is advisory, per the charter, `locked` explains what to revise but a session can always be started.

`/api/chat` keeps the older tutor persona, where the AI answers the student, and is unchanged.


#### Resurfacing (`20261011000300_protege_resurface.sql`)

Teach-back is the spaced-repetition mechanism, so the AI student does not stay on the topic it was given. Once the student has taught it well (at least two turns, and the invigilator finds it complete, or 80%+ with no gaps), the AI student asks about one earlier topic from the same module that is below 80%: weakest scored first, then never practised. It links the question to what was just said where it can ("wait, is that the diffusion thing from week 3?").

- That part is marked against the earlier topic's materials for up to three answers, then handed back with a thank-you.
- It is saved as its own completed teach-back for the earlier week (`resurfaced_from` points at the session), so `topic_mastery` counts it for that week and the session's own score is untouched. Nothing is saved if the student never answers or leaves.
- At most once per session. The state lives in `protege_sessions.resurface`; the AI student's question is marked in the transcript with `resurface: {topic, teaching_week}`.

### Filing an upload under its type

`/api/upload` now splits each document into the type-specific table from `20260902000001_content_type_details.sql`, reading the sequence number and teaching week off the filename (`ingest.infer_filing`, best effort and correctable later):

| `content_type` | Detail table | Filled |
| -------------- | ------------ | ------ |
| `course_outline` | none | produces `learning_outcomes` instead |
| `lecture_notes` | `lecture_notes` | `lecture_number` from "Lecture 4", "L04" |
| `tutorial` | `tutorials` | `tutorial_number` from "Tutorial 2", "Tut2", else the week |
| `quiz` | `quizzes` | `quiz_number` from "Quiz 3" |
| `midterm`, `final` | `exams` | `content_type` distinguishes them; dates come from the syllabus or the student |

`module_contents.week_number` is set from a "Week N" in the filename (1-13 only), which is what lets `questions.teaching_week` and therefore per-week mastery be attributed.

### Classrooms (`20260923000100_classrooms.sql`)

A classroom in the frontend is a `modules` row. The migration adds what the classroom pages show and edit, and `routes/classrooms.py` reads and writes it:

| Table | Added | Used by |
| ----- | ----- | ------- |
| `modules` | `name` (display title; the code when null), `color` (folder colour), `last_accessed_at` | the classrooms page and folder cards |
| `learning_outcomes` | `module_id` (now the owner; `content_id` is optional provenance), `completed` (the tick) | the Outcomes tab |
| `module_contents` | `excerpt` (generated: first 6000 chars of `body`), `topics` (what the deck was built around) | the Materials tab, Protege chat grounding, re-synthesis |
| `documents` | `page_count` | the material row's "N pages" |
| `questions` | (unchanged) one row per MCQ / flashcard / short answer, keyed by the upload it came from | the Evaluation tab's deck |

### Upload pipeline

Reading a course document takes tens of seconds and sometimes minutes, so
`/api/upload` does not do it inline. It resolves the module, records an
`ingestions` row, hands the work to a two-slot pool (`ingestion_jobs.py`) and
returns `202` immediately. The browser polls `/api/ingestions/<id>`:

```
pending -> extracting -> saving -> done
                               \-> failed
```

`result` on a finished job is exactly the payload the route used to return
inline, so `src/lib/upload.ts` hides the polling and its callers are unchanged.

Anything that can be decided cheaply still answers on the POST: an unreadable
format is a `415`, an empty file a `400`, someone else's module a `403`. Only
the reading itself is deferred.

**A job does not survive a restart.** A Render redeploy or idle spin-down kills
in-flight work and there is no external queue to recover it, so rather than
leave a row claiming to be extracting forever, `sweep_stale` fails anything
untouched for fifteen minutes and the poll route calls it. The student sees a
failed upload they can retry, which is the honest outcome.


`/api/upload` reads the file with Gemini, files it under the caller's module (`ingest.py`: `module_contents` → `documents` → `document_extractions`), keeps the original in the private `originals` bucket and the extraction JSON inline or in the `extractions` bucket by size (`storage.py`), splits the markdown into page/block JSON (`chunking.markdown_to_payload`), chunks it (`chunking.chunk_payload`), embeds every chunk with `text-embedding-005` and stores them through the `replace_extraction_chunks` RPC. `/api/chat` embeds the question and calls `match_chunks` over the module's documents, so Protege answers from the closest passages. Chunking is best effort: an embedding failure leaves the document stored and is reported as `chunking_error`.

## Run

```bash
source .venv/bin/activate
python app.py
```

Runs on http://localhost:8000.

### Deployment timeouts (`gunicorn.conf.py`)

Reading a course PDF with Gemini takes tens of seconds and sometimes minutes.
Gunicorn kills a worker after **30 seconds** by default, so uploads failed on
Render while working locally, where `python app.py` runs the Flask development
server with no such limit.

`gunicorn.conf.py` sets the timeout to 600s, matching
`routes/upload.py`'s `EXTRACT_TIMEOUT_SECONDS`, the frontend proxy in
`server.js` and the browser client, so every layer now waits the same amount.
Gunicorn reads that file automatically, which matters because a Render service
created from the dashboard ignores `render.yaml` entirely.

It also runs one worker with eight threads. One worker because the free plan
has 512MB and each is a full copy of the app; threads because a single sync
worker is blocked for the whole of an upload, including the health check, which
Render eventually reads as a dead service and restarts, killing the upload it
was in the middle of.

Uploads are asynchronous now (below), so no request is held open for an
extraction any more. The timeout stays as a safety net for the other routes.

## Endpoints

| Method | Path          | Description                              |
| ------ | ------------- | ---------------------------------------- |
| GET    | `/api/health` | Health check                             |
| GET    | `/api/todos`  | Read rows from the Supabase `todos` table |
| POST   | `/api/chat`   | Bearer token; `{"messages": [{role: user\|assistant, content}], "context": "..."}` → `{"reply"}` from Protege, grounded in `context` |
| POST   | `/api/synthesise` | Bearer token; `{text, difficulty?, module_id?}` → `{mcq, fc, sa, topics, difficulty, style}`. `difficulty` is `easy`/`medium`/`hard`; with `module_id` the questions follow the style of that module's tutorials and past papers (`question_types`/`question_trends` read at upload) |
| GET    | `/api/classrooms/<id>/question-styles` | Bearer token → `{question_types, question_trends, sources}`: how the module examines, from its tutorial and past-paper uploads |
| GET    | `/api/home` | Bearer token; `?tz_offset_minutes=` → the dashboard in one call: `profile`, `stats` (mastery average, topics by state, answers and teach-backs this week, study streak, outcomes, uploads, decks), `activity` (14 daily counts), `today` (events), `next_block`, `upcoming` (dated assessments), `resurface` (weakest module-weeks with the last missed question), `mastery`, `recent_materials`, `modules` |
| GET    | `/api/streak` | Bearer token; `?tz_offset_minutes=` → `{streak_days, study_days_total, studied_today, last7}`: the run of days with a quiz answer or finished teach-back (one ending yesterday still stands), every such day, whether today counts, and the last 7 days' counts oldest first. For the top bar's 🔥 |
| GET    | `/api/deadlines` | Bearer token; `?tz_offset_minutes=` → `{deadlines}`: every dated assessment across the caller's modules (a week is turned into a date when the workspace has a `start_date`) plus calendar events typed `Quiz`, `Exam` or `Deadline` from yesterday to 120 days ahead, soonest first. Each row: `id`, `name`, `type` (`Exam`/`Assignment`), `event_type` (`Quiz`/`Exam`/`Deadline`), `date`, `starts_at`, `ends_at`, `all_day`, `module_id`, `module_code`, `weight_percent`, `inferred`, `confirmed`, `source` (`plan`/`app`/`google`) |
| POST   | `/api/schedule/generate` | Bearer token; `{days?, block_minutes?, day_start_hour?, day_end_hour?, tz_offset_minutes?}` → `{events, milestones, removed, queue}`: one revision block a day in the first free slot, on the topic that most needs it (upcoming assessments by closeness and weight, then weakest mastery across modules). Replaces its own future blocks (tagged `[protege-plan]`), adds an all-day marker per dated assessment, pushes to Google when connected |
| POST   | `/api/upload` | Bearer token; `multipart/form-data` with `file`, `content_type` and optional `module_id` → the document as markdown, plus `plan_built`/`plan` (outline) or `analysed`/`analysis` (other uploads), or the matching `*_error` |
| GET    | `/api/dashboard` | Bearer token → `{profile, workspaces}`, each workspace with its `modules`; only the caller's own rows |
| GET    | `/api/classrooms` | Bearer token → `{classrooms}`: the caller's modules with `outcomes`, `materials`, the newest upload's `extract` and the stored `deck` (each deck item carries its `id`) |
| POST   | `/api/classrooms` | Bearer token; `{name, code, color?}` → `{classroom}` (201) in the caller's workspace; 409 when the code is already used there |
| PATCH  | `/api/classrooms/<id>` | Bearer token; `{name?, color?, touch?}` → `{classroom}`; `touch` sets `last_accessed_at` |
| DELETE | `/api/classrooms/<id>` | Bearer token → deletes the classroom and everything filed under it |
| PUT    | `/api/classrooms/<id>/outcomes` | Bearer token; `{outcomes: [{outcome_id?, text, completed}]}` (the whole checklist, in order) → `{outcomes}` with ids |
| PUT    | `/api/classrooms/<id>/deck` | Bearer token; `{content_id?, mcq, fc, sa, topics}` → `{deck}`: replaces the questions generated from that upload and returns the classroom's whole deck |
| POST   | `/api/attempts` | Bearer token; `{question_id, score, answer?, mode?}` (`score` 0..1) → `{attempt, mastery}` with the caller's refreshed mastery |
| POST   | `/api/mark` | Bearer token; `{question_id, answer}` → `{score, covered, missing, feedback, mastery}`: Gemini marks a short answer against its model answer and records the attempt |
| PATCH  | `/api/me` | Bearer token; `{full_name?, school?, year_of_study?, first_module?, daily_goal_minutes?, reminder_time?}` → `{user, profile}` |
| GET    | `/api/mastery` | Bearer token → `{mastery, weak}`: mastery per module and week (weakest first) and the recently missed questions |
| GET    | `/api/protege/topics` | Bearer token; `?module_id=` → `{topics, active}`: what the student may teach, weakest first, each with `locked` and a `reason` |
| POST   | `/api/protege/session` | Bearer token; `{module_id, topic, teaching_week?}` → `{session, resumed}`; resumes the module's unfinished session |
| POST   | `/api/protege/turn` | Bearer token; `{session_id, explanation}` → `{reply, replies, assessment, session, finished}`: the invigilator marks, then the classmates reply (`replies`, lead first; `reply` is the lead's) |
| POST   | `/api/protege/chat/members` | Bearer token; `{module_id}` → `{session, joined, left}` (classmate ids): join/leave entries on the live topic after a settings change; 409 with no live chat |
| GET    | `/api/protege/settings` | Bearer token; `?module_id=` → `{settings, defaults, limits, catalogue}`: the Mentora AI chat settings (defaults when none saved) |
| PATCH  | `/api/protege/settings` | Bearer token; `{module_id, settings}` (partial; classmates matched by id) → the GET shape; 400 `{error, field}` on an invalid value |
| DELETE | `/api/protege/settings` | Bearer token; `?module_id=` → the GET shape with the defaults: reset |
| POST   | `/api/protege/end` | Bearer token; `{session_id, complete?}` → `{session, mastery_recorded}`; completing scores the topic, abandoning does not |
| GET    | `/api/classrooms/<id>/plan` | Bearer token → `{weeks, assessments}`: the weekly plan and assessment schedule |
| POST   | `/api/classrooms/<id>/plan/extract` | Bearer token; `{content_id?}` → reads the course outline into the plan, leaving confirmed rows alone |
| PUT    | `/api/classrooms/<id>/plan` | Bearer token; `{weeks?, assessments?}` → the student's corrections, stored confirmed |
| PATCH  | `/api/classrooms/<id>/plan/weeks/<n>` | Bearer token; `{lecture_topic?, tutorial_topic?, confirmed?}` → `{week}` |
| PATCH  | `/api/classrooms/<id>/plan/assessments/<assessment_id>` | Bearer token; `{name?, kind?, teaching_week?, due_date?, weight_percent?, confirmed?}` → `{assessment}`; null clears week, date or weight |
| GET    | `/api/calendar/events` | Bearer token → the caller's events overlapping `?start`/`?end` |
| POST   | `/api/calendar/events` | Create an event |
| PATCH  | `/api/calendar/events/<event_id>` | Update the fields sent |
| DELETE | `/api/calendar/events/<event_id>` | Delete an event |
| POST   | `/api/integrations/google/connect` | → `{url}` for Google's consent screen |
| GET    | `/api/integrations/google/callback` | Google's redirect target (no Bearer token) |
| GET    | `/api/integrations/google` | Whether Google is connected, and as whom |
| DELETE | `/api/integrations/google` | Revoke at Google and forget the grant |

### Auth (`auth.py`)

All Auth0 calls happen here; the frontend only talks to these routes. Successful login/register/refresh return `{token, refresh_token, expires_at, user}`; the frontend sends `Authorization: Bearer <token>` on later requests. The token is the Auth0 ID token (an RS256 JWT), which the backend verifies against the tenant's JWKS without calling Auth0. Errors are `{"error": "..."}` with a 4xx status.

| Method | Path                    | Body / header                                    | Description |
| ------ | ----------------------- | ------------------------------------------------ | ----------- |
| POST   | `/api/register`         | `name, email, password, school, year, module, goal, time` | Sign up: creates the Auth0 user (profile fields also kept as `user_metadata`) and inserts the `public.users` row. Always returns `confirmation_required: true` (201) with no tokens: Auth0 emails a verification link and the account cannot log in until it is clicked. |
| POST   | `/api/login`            | `email, password`                                | Sign in (Auth0 password-realm grant). 403 until the email is verified. |
| POST   | `/api/logout`           | `refresh_token` (optional)                       | Revoke the refresh token. |
| POST   | `/api/refresh`          | `refresh_token`                                  | New tokens; 401 when the frontend must log in again. |
| POST   | `/api/forgot-password`  | `email`                                          | Auth0 emails a reset link to its own reset page. Never reveals whether the account exists. |
| GET    | `/api/me`               | Bearer token                                     | Current user plus their `public.users` profile row. |

Protect any other route with the `require_auth` decorator from `auth.py`; it puts the token claims on `g.user` and the Auth0 user id (`users.user_id`) on `g.user_id`.

### `/api/upload`

```bash
curl -H "Authorization: Bearer $TOKEN" \
  -F "file=@course-overview.pdf" -F "content_type=course_outline" \
  http://localhost:8000/api/upload
```

`content_type` is one of the `module_contents` kinds (`course_outline`,
`lecture_notes`, `tutorial`, `quiz`, `midterm`, `final`); the frontend has one
upload slot per kind. `module_id` is sent when the classroom came from
`/api/dashboard`. Both are echoed back, with the caller's `user_id`:

```json
{
  "filename": "course-overview.pdf",
  "content_type": "course_outline",
  "module_id": null,
  "user_id": "auth0|...",
  "markdown": "# ...",
  "pages": 10,
  "partial": false,
  "formulas": { "found": 6, "filled": 6, "no_image": 0, "failed": 0 }
}
```

Gemini reads the file (PDF, image, or text; `extractor: "gemini"` in the
response) and returns it as Markdown with `<!-- page N -->` markers and maths
as `$$...$$`. Without `GEMINI_API_KEY` the file is streamed to the docling ai
service's `/extract` at `AI_SERVICE_URL` instead (`extractor: "ai-service"`).
Files are capped at 50MB and nothing is stored yet — the request blocks for the
whole extraction, which can run to a minute or two per document, so the
frontend needs a spinner rather than an optimistic wait.

Word, PowerPoint and Excel files skip Gemini, which cannot read them natively.
Two readers can, both in process and both emitting the same `<!-- page N -->`
markers so chunking keeps page numbers whichever ran:

| Reader | `extractor` | Ships | Reads |
| ------ | ----------- | ----- | ----- |
| `office_extract.py` | `office` | by default, ~46MB | the file's own XML, via python-docx / python-pptx / openpyxl |
| `docling_extract.py` | `docling` | optional, several GB | layout models, plus formula recognition on PDFs |

`/api/upload` prefers docling when its extras are installed and falls back to
the light reader otherwise, so office uploads work on Render's free plan as
well as locally. For office documents the light reader is not much of a
compromise: an `.docx` is a zip of XML that already says what every paragraph
and cell contains, so reading it is more faithful than inferring it from a
rendered page. docling earns its keep on PDFs, where there is no such
structure, and on equations saved as pictures. PowerPoint slides and Excel sheets are pages; Word has no
page model in docling, so a `.docx` comes back as a single page 1. If one page
fails to render it is marked in the Markdown and the response says
`partial: true` rather than losing the document.

**docling is optional and not installed by default.** It depends on PyTorch,
which does not fit Render's free plan, so it lives in a separate file:

```bash
pip install -r requirements.txt -r requirements-docling.txt
```

Without it the backend runs normally and office uploads fall back to
`office_extract.py`; everything else is unaffected. Pre-2007 binary formats (`.doc`,
`.ppt`, `.xls`) are refused with a `415` telling the student to re-save as the
`x` format, whether or not docling is installed: that is a fact about the file,
not about the deployment. `docling_extract.py` imports
cleanly either way, so nothing else needs to know. Formulas docling locates but
cannot decode are read by `mfr.py` (`breezedeus/pix2text-mfr`, downloaded from
the Hugging Face Hub on first use) and reported in the `formulas` counts.

The async pipeline this becomes — Supabase storage, an `ingestions` job row and
a polled status endpoint — is designed in
`migrations/20260916000001_pdf_ingestion.sql` and not built yet.

### Original and extraction storage (`storage.py`)

Needs `SUPABASE_SECRET_KEY` and `migrations/20260915000100_storage_buckets.sql`, which creates the private `originals` and `extractions` buckets. Paths are `{workspace_id}/{module_id}/{document_id}/{filename}` (originals) and `{workspace_id}/{module_id}/{document_id}/{extraction_id}.json` (extractions).

Never read `document_extractions.payload` / `payload_uri` or the buckets directly; go through `storage.py`:

- `upload_original(content_id, filename, data, mime_type=, uploaded_by=, retain_original=)`: stores the file and returns the new `documents` row.
- `save_extraction_payload(extraction_id, payload)`: stores JSON inline up to `EXTRACTION_INLINE_MAX_BYTES` (default 1 MB), otherwise in the `extractions` bucket. Does not change `status` / `is_active` / `completed_at`.
- `get_extraction_payload(extraction_id)`: returns the JSON wherever it lives, or `None` if nothing is saved.
- `set_retain_original(document_id, retain)` / `refresh_cleanup_eligibility(document_id)`: set or clear `documents.cleanup_eligible_at`. Never delete anything. Call `refresh_cleanup_eligibility` after activating an extraction version.
### Calendar (`routes/calendar.py`)

The student's calendar, for CalendarView. **One merged list**: events created in
the app and events imported from the student's Google Calendar come back
together from the same endpoint, and the frontend does not talk to Google at
all. `source` says where an event came from — it is a label, not a branch.

All four routes need `Authorization: Bearer <token>`, are scoped to the caller,
and answer `no-store`. Errors are `{"error": "..."}`: 400 for a bad field
(message is safe to show), 401/403 for auth, 403 for editing an imported Google
event, 404 for an event that is not the caller's, 502 if Supabase is unreachable.

Apply `migrations/20260923000000_calendar_events.sql`,
`...0001_calendar_event_type.sql` and `...0002_google_calendar.sql` before using
them.

An event (`user_id` is never returned — it is always you):

```json
{
  "event_id": "9f1c...",
  "workspace_id": null,
  "module_id": null,
  "title": "CS2040 Lecture",
  "description": null,
  "location": "LT7",
  "starts_at": "2026-09-23T09:00:00+00:00",
  "ends_at": "2026-09-23T11:00:00+00:00",
  "all_day": false,
  "type": "Lecture",
  "color_id": null,
  "source": "app",
  "google_event_id": null,
  "created_at": "2026-09-23T04:10:22.118+00:00",
  "updated_at": "2026-09-23T04:10:22.118+00:00"
}
```

`type` is one of `Lecture`, `Tutorial`, `Quiz`, `Exam`, `Deadline`, `Revision`,
default `Lecture`. Adding one means a migration: the column is a Postgres enum.

`color_id` is the event's colour, `"1"` to `"24"`, or `null` for the calendar's
default. It is separate from `type`. `"1"` to `"11"` are Google's own event
colorIds (Lavender, Sage, Grape, Flamingo, Banana, Tangerine, Peacock,
Graphite, Blueberry, Basil, Tomato) and sync with Google both ways. `"12"` to
`"24"` (Radicchio, Cherry Blossom, Pumpkin, Mango, Pistachio, Avocado,
Eucalyptus, Cobalt, Citron, Wisteria, Amethyst, Birch, Cocoa) are the rest of
Google Calendar's 24-colour picker; Google's API does not accept them on an
event, so they are stored here and Google shows the nearest of the eleven
(`google_calendar.APP_COLOR_GOOGLE_FALLBACK`). Recolouring such an event in
Google replaces the colour here. Needs `20261013000000_calendar_event_color_24.sql`.

`source` is `app` (created here — editable, and written through to Google) or
`google` (imported — **read-only**, see below).

**`GET /api/calendar/events?start=&end=[&workspace_id=]`** — one visible range
per request. `start` and `end` are required ISO-8601 timestamps; the range is
half-open, `[start, end)`, and at most 400 days.

```json
{ "events": [ ... ], "truncated": false, "google": { "connected": true, "email": "you@gmail.com" } }
```

Events are returned if they **overlap** the range, not only if they fit inside
it (`starts_at < end && ends_at > start`), so an event that began last week and
runs into this one still draws. Ordered by `starts_at`. `truncated` is `true`
when the 1000-event cap was hit — narrow the range rather than paint a month
with events silently missing.

This is also where Google is polled: the window is synced before the list is
built (see [Google Calendar](#google-calendar)). `google` reports that half:

| `google` | Meaning |
| -------- | ------- |
| `{"connected": false}` | Never connected. Only the app's own events. |
| `{"connected": false, "reauthorize": true}` | The student revoked access at Google. Show "Reconnect". |
| `{"connected": true, "email": "..."}` | Synced this request. |
| `{"connected": true, "email": "...", "stale": true}` | Google was unreachable; the events shown are the last known copy. |

A Google outage never fails the request and never empties the calendar.

**`POST /api/calendar/events`** → `201 {"event": {...}, "google": {...}}`. Only
`title` and `starts_at` are required; an absent `ends_at` becomes one hour
later, or one day for `all_day`. `workspace_id` and `module_id` are optional and
must be your own (400 otherwise).

```bash
curl -X POST http://localhost:8000/api/calendar/events \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"title": "CS2040 Lecture", "starts_at": "2026-09-23T09:00:00Z",
       "ends_at": "2026-09-23T11:00:00Z", "location": "LT7", "type": "Lecture"}'
```

**`PATCH /api/calendar/events/<event_id>`** → `200 {"event": {...}, "google": {...}}`.
Send only the fields that changed; anything omitted is left alone, and an
explicit `null` clears an optional field. An unknown field is a 400 rather than
a silent drop.

Sending `starts_at` without `ends_at` **moves the event and keeps its
duration** — dragging an event in a calendar moves it, it does not stretch it.
An explicit `ends_at` always wins, and `ends_at` before `starts_at` is still a
400.

**`DELETE /api/calendar/events/<event_id>`** → `204` with no body, or 404 if it
is already gone.

On writes, `google` is `{"synced": true, "connected": true}` when the change
reached Google. When `synced` is false a `reason` says why:
`not_connected` (no Google account linked), `unavailable` (linked, but Google
could not be reached), or `never_synced` (the event had never reached Google in
the first place). The local write has already succeeded in every
case — losing the student's event because Google blinked would be worse than an
event that syncs on the next write. `DELETE` returns 204 with no body, so a
failed Google delete is logged and reconciled on the next range fetch.

#### Imported events are read-only

`PATCH` and `DELETE` on an event with `source: "google"` return **403**. The
`calendar.events` scope would technically let us edit anything on the student's
calendar, and a bug of ours must not be able to delete an exam that came from
the school's feed. Events the student created in our app stay editable and are
written through to Google.

#### Times

Timestamps are stored as `timestamptz` and always returned in UTC. A timestamp
sent without an offset is read as UTC, so send the offset (`...+08:00` or a
trailing `Z`) and let the frontend render in the user's zone. The interval is
half-open, `[starts_at, ends_at)`, and `ends_at` must be after `starts_at`.
`all_day` is a display flag only: an all-day event is still a real interval.

Writes to Google always name a timezone explicitly — the student's Google
calendar timezone, read at connect time and stored. It is never hardcoded.
Google's all-day events use `date` rather than `dateTime`, with an exclusive end
date; that is mapped onto `all_day` in both directions.

## Google Calendar

The **backend** owns the Google relationship, not the browser. A browser cannot
hold a refresh token, so a student would re-consent roughly hourly and nothing
would sync while the page was shut. The backend holds the refresh token,
mirrors the student's Google events into `calendar_events`, and writes events
created in the app back to their calendar.

Code: `google_calendar.py` (OAuth + a thin Calendar v3 client),
`google_sync.py` (import reconciliation and write-through),
`routes/integrations.py` (the four HTTP routes).

### Setup

Google Cloud Console → APIs & Services → enable **Google Calendar API**, then
Credentials → **OAuth client ID** (Web application). Set in `.env.local` locally
and in the Render dashboard for the deploy (they are in `render.yaml` as
`sync: false`, so they are never committed):

| Variable | What it is |
| -------- | ---------- |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | The OAuth client. |
| `GOOGLE_REDIRECT_URI` | `<backend origin>/api/integrations/google/callback`. |
| `GOOGLE_TOKEN_ENCRYPTION_KEY` | Fernet key encrypting stored tokens at rest. |
| `ALLOWED_RETURN_ORIGINS` | Comma-separated origins the callback may redirect back to. |

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Rotating `GOOGLE_TOKEN_ENCRYPTION_KEY` invalidates every stored token: students
have to reconnect.

**Redirect URIs are matched exactly**, not by prefix. Register the local backend
URL and the deployed Render URL as two separate entries:

```
http://localhost:8000/api/integrations/google/callback
https://<service>.onrender.com/api/integrations/google/callback
```

In development the browser hits the backend callback **directly** — the
frontend's `/api` proxy is not in that path, so the registered URI is the
backend's own origin and port.

`/api/health` reports which of these are set (never their values).

### The connect flow

1. `POST /api/integrations/google/connect` with
   `{"return_to": "<absolute frontend URL the student is on>"}` and a Bearer
   token → `{"url": "https://accounts.google.com/o/oauth2/v2/auth?..."}`.
   This route **builds a URL and nothing else** — it never calls Google. The
   frontend should refuse any URL not on `https://accounts.google.com/`.
2. The browser goes there. Scopes are
   `openid email https://www.googleapis.com/auth/calendar.events`, with
   PKCE S256, `access_type=offline` and `prompt=consent` — without the last one
   a returning student is sent back with no refresh token and the integration
   dies an hour later.

   `calendar.events` is the only scope that touches the calendar; `openid` and
   `email` exist purely to learn which account was connected, and are
   non-sensitive (they do not make the verification review stricter).

   **Do not reach for `GET /calendars/primary` to read the account email or
   timezone.** `calendars.get` is not covered by `calendar.events` and answers
   `403 Request had insufficient authentication scopes`. The email comes from
   the `id_token`, and the calendar timezone from the `timeZone` field on the
   events list response — both available under the scopes above. Widening to
   `calendar.readonly` for one convenience call would enlarge the review for
   no gain.
3. Google redirects to `GET /api/integrations/google/callback`. This is a
   top-level browser GET with **no Authorization header**, so `state` is the
   only thing tying the grant to a user: it is an HS256-signed token with a
   10-minute TTL, backed by a single-use row holding the PKCE verifier and the
   vetted `return_to`. Tampered, expired, unknown and replayed state are all
   refused with a 400 and no redirect — if state does not hold up there is no
   safe destination to send the browser to.
4. On success the callback stores the (encrypted) refresh token, the Google
   account email and the calendar timezone, then redirects to
   `return_to?calendar=connected`. On failure it redirects to
   `return_to?calendar=error&reason=...`.

`reason` is one of `unavailable`, `no_code`, `not_configured`, or **whatever
OAuth error code Google itself returned** — usually `access_denied` when the
student pressed Cancel, but occasionally something else such as
`admin_policy_enforced`. Handle the common ones and keep a default case; the
set is not closed.

`return_to` is checked against `ALLOWED_RETURN_ORIGINS` when the flow starts
**and** again before the redirect. Without that this endpoint would be an open
redirect carrying our domain's name.

`GET /api/integrations/google` → `{"connected", "email", "connected_at"}`, plus
`"reauthorize": true` once a grant has been lost, so the button can say
"Reconnect" rather than "Connect".

`DELETE /api/integrations/google` revokes at Google **first**, then deletes the
row — dropping the row alone would leave a live grant in the student's account
with nothing in our UI able to remove it. Returns `{"connected": false,
"revoked": <bool>}`; `revoked: false` means Google would not confirm and the
grant may still be listed at `myaccount.google.com/permissions`.

### Sync strategy, and what it does not do

Google is polled **on the range fetch**. There is no background worker and no
push notification channel, deliberately: Render's free tier sleeps the service
after 15 minutes idle, so a scheduled job would not run and Google's channels
(which expire and need renewing) could never be renewed. The consequence is that
**nothing syncs while nobody is looking at the calendar** — a change made in
Google appears the next time the student opens the affected range, not sooner.

Each poll reconciles the requested window, and **Google wins**: the two
calendars are meant to show the same thing.

- New Google events are mirrored in with `source: "google"`.
- Changed events are updated — **including events we created ourselves**. Move
  an app event in Google Calendar and the change lands here on the next poll of
  a window containing it. Only the display fields are overwritten
  (`title`, `description`, `location`, `starts_at`, `ends_at`, `all_day`), so
  `type`, `source` and the workspace and module links survive a sync.
- An event Google reports as `status: "cancelled"` is deleted here, **app
  events included**. Deleting in Google deletes here.
- An event merely *absent* from a window is deleted only when it is an imported
  one (`source: "google"`). An app event missing from a window has usually just
  been moved elsewhere in time, and deleting it would destroy the only copy
  rather than a mirror that can be rebuilt.

Events we wrote carry an `extendedProperties.private` marker. It no longer
suppresses the update — only the *insert*, so Google's echo of an event the
student has since deleted here cannot resurrect it, and our own events never
arrive relabelled as read-only imports. Recurring events arrive expanded
(`singleEvents=true`), so the grid gets instances.

**`sync_token` is stored but unused.** The Calendar API refuses `syncToken`
together with `timeMin`/`timeMax`, and range polling needs the window — so
incremental sync and this strategy are mutually exclusive. The column is there
for a future background sync; the 410-GONE handling it would need is
implemented in `google_calendar.py` but is not on any current code path.

Google's rate limits (`429`, `403 rateLimitExceeded`) are retried with backoff
inside the request.

### Before this ships to a cohort

`calendar.events` is a **sensitive scope**. Until the OAuth consent screen is
verified by Google, the app is capped at roughly 100 manually-added test users,
and read+write draws a stricter review than read-only would. Verification takes
weeks, so start it early if this is going past a handful of testers.
