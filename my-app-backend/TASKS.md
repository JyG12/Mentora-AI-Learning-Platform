# Personal tasks

Today's tasks now loads and saves through Flask/Supabase. Completion remains
checked on reload and on another device after that device reloads the list.
Tasks persist until explicitly deleted; they do not reset automatically each day.

## Database setup

Apply `migrations/20261011000100_tasks.sql` once in the Supabase SQL Editor,
after the initial schema and `users_auth0` migrations. Coordinate applying it
with the teammate managing your shared database. Restart Flask afterward to
load the registered tasks blueprint. This migration is independent of notifications.

The table uses Auth0 text user IDs, a cascading owner FK, generated UUIDs,
completion and creation/update timestamps, length checks, an owner index, and
an update-timestamp trigger. RLS is enabled with no browser policies or grants.
The backend service role accesses rows; every read/update/delete filters by the
verified token subject, and creation always uses that subject.

## API

All endpoints require an Auth0 Bearer token and return `Cache-Control: no-store`.

| Method | Endpoint | Body / response |
| --- | --- | --- |
| GET | `/api/tasks?limit=100&offset=0` | `{tasks: [...], has_more: boolean}` |
| POST | `/api/tasks` | `{title, meta?, completed?}` -> 201 `{task: {...}}` |
| PATCH | `/api/tasks/<uuid>` | Any of `{title, meta, completed}` -> `{task: {...}}` |
| DELETE | `/api/tasks/<uuid>` | 204 |
| POST | `/api/tasks/import` | `{tasks: [{id, t, meta, done}, ...]}` -> 204 |

Rows expose `task_id`, `title`, `meta`, `completed`, `created_at`, `updated_at`.
Titles must be nonempty, title/meta are at most 500 characters, and completed
must be a boolean. Limit is 1–100 and offset is nonnegative. Invalid inputs
return 400, missing/other users' task IDs return 404, and database errors return 502.

## Browser migration and failures

The frontend offers **Import saved tasks** if this account has old browser tasks.
Import uses deterministic per-account UUIDs and ignores duplicates, so retrying
does not duplicate tasks or overwrite newer completion changes. The client
clears its legacy copy only after import and reload succeed. Newly signed-in
accounts start with an empty database task list, not demo tasks.

Task controls wait for server confirmation. Failed saves display an error and
leave existing task state unchanged. A failed initial load disables editing and
offers retry; it never silently falls back to browser-only persistence.

## Validation

Run `.venv\Scripts\python.exe -m unittest discover -s tests -p test_tasks.py`.
Tests use an in-memory database substitute; applying SQL and testing real
Supabase credentials are separate deployment checks.
