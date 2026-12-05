# Frontend

React + TypeScript app built with Vite: Mentora, the NTU study platform behind an email/password
login. A single-page build: `index.html` boots `src/main.tsx` and everything else is React.
All auth and data go to the [backend](../my-app-backend) via `/api/*` on the same origin,
proxied to `BACKEND_URL` by `vite.config.ts` in dev and by `server.js` in production.

## Setup

```bash
npm install
```

## Run

```bash
npm run dev
```

Runs on http://localhost:5173.

Sign-in posts to `/api/*` on the same origin, which Vite proxies to `BACKEND_URL`
(default `http://localhost:8000`). Without a backend there, login fails with a `502`
and an `ECONNREFUSED` in the Vite log. Either start the backend locally (`python app.py`
in `my-app-backend`; its `.env.local` needs the `AUTH0_*` and Supabase variables from
`.env.example`, and must not use port 5000, which macOS AirPlay Receiver already holds),
or develop against the deployed one by putting this in `.env.local` (gitignored):

```
BACKEND_URL=https://my-app-backend-yjom.onrender.com
```

Use **Register account** on the login page if you don't have an account. Email confirmation
is mandatory: click the link Auth0 sends before logging in.

## Build

```bash
npm run build
```

## How it fits together

```
src/
  App.tsx          <LoginPage authedView={StudyApp} />: the whole composition root
  StudyApp.tsx     the signed-in platform: ToastProvider > AppProvider > Rail + Topbar + views
  views/
    LoginPage      log in / register / forgot password (owns the session)
    HomeView, ClassroomsView, CreateSetView, ModuleView,
    CalendarView, DeadlinesView, NotifsView
    module/        Materials, Plan, Outcomes, Evaluation, Protege tabs
  components/      Rail, Topbar, Modal, FolderCard, DeadlineRow, Orb, icons
  modals/          Event, EventDetail, Prep, Connect (AI key), Settings
  state/           AppProvider + AppContext, ToastProvider + ToastContext
  lib/             auth, ai, dashboard, classrooms, evaluation, plan, protege, upload, deadlines, schedule,
                   calendarEvents, googleCalendar, eventColors, localSynth, pdf, format
  data/seedData.ts demo classrooms, tasks, deadlines, events, notifications
  styles/          base.css (global reset) + theme.css (design tokens, scoped to .ntu-app)
```

`LoginPage` owns the session and only renders `StudyApp` once one exists, so the auth gate
lives in one place. `StudyApp` seeds the user's name, school and year from the profile row
the backend returns, falling back to the demo student for anything registration did not
collect. **Log out** at the bottom of the rail hands control back to `LoginPage`.

## Auth

All of it goes through the Flask backend (`src/lib/auth.ts`); the browser never talks to
Auth0 or Supabase directly.

- The page posts to `/api/register`, `/api/login`, `/api/logout`, `/api/refresh`,
  `/api/forgot-password` and `/api/me`. `API_BASE` is empty on purpose: both the Vite dev
  server and `server.js` proxy `/api/*` to the backend.
- On success the backend returns `token` (an Auth0 ID token) and `refresh_token`. They are
  stored in `localStorage` (`authToken` / `authRefreshToken`) and the token is sent as
  `Authorization: Bearer <token>` on every request. A 401 triggers one `/api/refresh` and a
  retry; if that fails the tokens are cleared.
- **Login** posts email and password, then reads `/api/me` for the profile row before
  rendering the app.
- **Registration** posts the form fields (`name, email, password, school, year, module, goal,
  time`); the backend creates the Auth0 user and the `public.users` profile row. Auth0 emails
  a verification link and the backend refuses to log the account in until it is clicked, so
  sign-up always shows a "check your inbox" message and switches to the login tab.
- **Forgot password** asks the backend to send a reset link. Auth0 emails it and the new
  password is chosen on Auth0's own reset page, after which the user comes back here to log
  in. There is no in-app reset form.
- On load, a stored token is verified with `/api/me` (the page shows "Restoring your
  session..." meanwhile), so an already-signed-in visitor goes straight to the app. A 401 or
  403 (unverified email) clears the stored tokens; a backend that is asleep or unreachable
  leaves them in place so a reload can retry.
- **Cold starts.** Both services run on Render's free tier and sleep after 15 minutes idle;
  the backend takes 30-50s to wake. Requests wait up to 60s, the login page pings
  `/api/health` as soon as it mounts, and `server.js` pings the backend when it boots, so
  the two wake-ups overlap instead of stacking on the user's first login.

## Deploy (Render)

The frontend deploys as a Render **Web Service** (Node), defined in `render.yaml`.
`server.js` serves the built page from `dist/` and proxies `/api/*` to the Flask backend
(`BACKEND_URL`), so the browser only talks to this origin and any server-side routes of the
frontend's own can be added there.

1. Push to `master` (the branch named in `render.yaml`).
2. In the Render dashboard: **New → Blueprint**, connect the `A1ish4/my-app-frontend` GitHub
   repo, and **Apply**. Render runs `npm ci --include=dev && npm run build`, starts
   `npm start`, and health-checks `/health`. Later pushes to `master` redeploy automatically.
3. Auth is Auth0 and runs entirely through the backend, so nothing on the frontend side needs
   registering. Make sure the `my-app-backend` Render service has the `AUTH0_*` and
   `SUPABASE_SECRET_KEY` variables from its `.env.example`.

To run the production server locally: `npm run build && BACKEND_URL=http://localhost:8000 npm start`
(port 3000 unless `PORT` is set).

## Where the classroom data lives

Every classroom is a `modules` row in Supabase, read and written only through the
backend (`src/lib/classrooms.ts` ↔ `routes/classrooms.py`), the same way the profile
comes from `/api/dashboard` (`src/lib/dashboard.ts`). When the app opens,
`useDashboardSync` loads both and fills app state:

| On the page | Backend call | Table |
| ----------- | ------------ | ----- |
| Classroom folders (name, code, colour, last accessed) | `GET /api/classrooms`, `PATCH …/<id>` on open | `modules` |
| Create study set | `POST /api/classrooms` | `modules` |
| Outcomes tab (add, tick, edit, delete, re-extract) | `PUT …/<id>/outcomes` via `persistOutcomes` | `learning_outcomes` |
| Materials tab file list, Protege's document excerpt | `POST /api/upload`, then read back with the classroom | `module_contents`, `documents` |
| Evaluation deck after a synthesis | `PUT …/<id>/deck` via `persistDeck` | `questions` |
| Every quiz, flashcard and short answer | `POST /api/attempts` via `recordAnswer` | `attempts` |
| Mastery bars on Home | `GET /api/mastery` on load, refreshed from each answer | `topic_mastery` view |
| Protege Mode teach-back | `GET/POST /api/protege/*` | `protege_sessions` |
| Plan tab: weekly topics and assessments | `GET/PUT …/<id>/plan`, `POST …/plan/extract` | `module_weeks`, `assessments` |

The demo classrooms in `data/seedData.ts` only show while the user has no real
classroom; they have no `moduleId`, so edits to them are not saved. Creating the first
study set replaces them.

## Protege Mode

The Protege tab is the charter's protege effect: **the student teaches and the AI learns**, which
is the inverse of a tutor chat. The student picks a topic, explains it in their own words, and the
backend runs two agents on each turn. An invigilator marks the explanation against the module's
materials, then an AI student who has not studied the topic asks about the first gap it found.
Only the AI student is visible in the conversation; the invigilator appears as the progress bar
and the "still to cover" list.

Finishing a session records the invigilator's score as mastery for that topic, so teaching counts
alongside quizzes. Leaving records nothing, so walking away can never lower a score. Topics are
offered weakest-first, including from earlier weeks, which is how revision resurfaces. A topic
below the mastery bar is marked locked with a reason, but it can still be taught: the charter's
gate delays rather than blocks.

## The Plan tab

What each teaching week covers and when assessments fall, read off the course outline. An outline
upload triggers the read automatically; the Plan tab can also re-run it.

Everything arrives as a suggestion, marked with a yellow edge until the student confirms it.
Editing a row confirms it, and re-reading the outline afterwards leaves confirmed rows alone, so
correcting the plan is always safe. A due date is filled in only where the outline stated an
actual date, so a blank means the student still needs to supply it rather than that the app
guessed.

The outline's learning outcomes arrive in the Outcomes tab as suggestions to keep or drop.
Dropping one stops it being suggested again.

## Uploads

The file picker takes PDFs, images, text, and Word, PowerPoint and Excel. The backend decides
what reads each one: Gemini for PDFs, images and text, and docling in process for the Office
formats.

docling is an optional backend dependency because it pulls in PyTorch, which does not fit
Render's free plan. The deployed server therefore answers an Office upload with a clear message
asking for a PDF instead; run the backend locally with its docling extras to use them. Pre-2007
`.doc`, `.ppt` and `.xls` are always refused, with a note to re-save as the `x` format.

When the backend is unreachable the app falls back to reading the file in the browser, but only
for PDFs and plain text, which is all `lib/pdf.ts` can parse. For anything else the server's own
message is shown rather than a misleading parse error.

## Quizzes, deadlines and the planner

- **Quiz settings** (Materials tab): pick Easy / Medium / Hard before an upload or a re-synthesis; the choice is sent to `/api/synthesise` and remembered in `localStorage`. With a tutorial or past paper uploaded, the backend reads the kinds of question it asks and new quizzes copy that style; the panel shows which. A course outline is never turned into a quiz: it feeds the Plan tab and the suggested outcomes instead.
- **Deadlines** come from `/api/deadlines`: every dated assessment in every module's plan plus calendar events saved as Quiz, Exam or Deadline, each labelled with that saved type and, when it is not all-day, its start time. The browser's UTC offset is sent as `tz_offset_minutes` so each lands on the student's local day. The Home page's "Upcoming" list and the Deadlines page read it on sign-in.
- **Plan my revision** (Home, or ✨ Plan revision on the calendar) calls `/api/schedule/generate`: one revision block a day for the next two weeks, placed in the first free slot of the student's day, on the topic that most needs it. Today's blocks also appear under "Today's tasks".
