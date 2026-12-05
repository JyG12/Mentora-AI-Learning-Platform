# Notifications API

Apply `migrations/20261011000000_notifications.sql` once in the Supabase SQL
Editor after the initial schema and Auth0 user-ID migration. Coordinate this
with the teammate managing the shared database. This change does not apply it
automatically. The migration enables RLS with no browser policies; only the
backend service role accesses the table.

All endpoints require `Authorization: Bearer <Auth0 ID token>` and use the
verified user's ID. Responses have `Cache-Control: no-store`.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/api/notifications?limit=50&offset=0&unread=false` | `{notifications: [...], has_more: boolean}`; newest first |
| PATCH | `/api/notifications/<uuid>/read` | `{notification: {...}}`; preserves an existing read timestamp |
| PATCH | `/api/notifications/read-all` | 204; marks all unread notifications belonging to the caller |
| DELETE | `/api/notifications/<uuid>` | 204; permanently dismisses the caller's notification |

PATCH requests need no body. List limit is 1–100; offset is nonnegative.
Unknown or other users' IDs return 404; malformed IDs/parameters return 400;
missing authentication returns 401; database failures return JSON with 502.

Rows returned contain `notification_id`, `module_id`, `title`, `message`,
`type`, `read_at`, and `created_at`. A null `read_at` means unread.

Notification production and frontend integration are separate work. Backend
event handlers can insert rows using the service role, supplying the recipient
`user_id`, `title`, `message`, and `type`, with optional `module_id`. Producers
must derive the recipient from the verified user/job owner and check that any
module belongs to that user. There is deliberately no public creation endpoint.

Run API tests with `.venv\Scripts\python.exe -m unittest discover -s tests -p test_notifications.py`.
These use a fake database; they do not validate a deployed Supabase schema.
