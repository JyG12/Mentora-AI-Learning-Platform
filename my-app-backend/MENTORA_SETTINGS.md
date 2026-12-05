# Mentora AI: chat settings and a group of classmates

Backend work for two frontend features on the Mentora AI tab (formerly Protege):

1. A **Chat settings** overlay the student opens from the chat header.
2. **A group of classmates**: the student teaches 1 to 3 AI classmates at once,
   each with its own name and personality, instead of one.

Build on `origin/master` (`routes/protege.py`, `gemini.py`). Everything here is
additive: a frontend that does not know about it keeps working unchanged.

## What the student sees (why the API looks like this)

Students are not AI engineers, so the overlay has **no raw model parameters**
(no top-p, top-k, penalties or token counts). Every control is a plain choice
whose effect they can predict, and the backend turns it into prompt wording.
Personality lives in the prompt; sampling knobs would not make two classmates
sound different anyway.

```
┌ Chat settings ─────────────────────────────── ✕ ┐
│ Classmates       ●───●───○       2               │
│ Creativity       ○───────●───   Balanced         │
│ Answers per topic  ──●──────    6                │
│                                                  │
│ ┌ [mascot] Mentora ──────────┐ ┌ [fox] Sam ─────┐│
│ │ Personality  Curious     ▾ │ │ Sceptical    ▾ ││
│ │ "What does that mean?"     │ │ "But why…?"    ││
│ │ Length  Short·Normal·Long  │ │ …              ││
│ │ Push    Gentle·Normal·Tough│ │ …              ││
│ └────────────────────────────┘ └────────────────┘│
│ Reset to defaults                       Done     │
└──────────────────────────────────────────────────┘
```

UX rules the backend supports:

- **Plain choices only.** Personalities, lengths and challenge levels are
  named options with a one-line description and an example line, all served
  by the backend (`catalogue`), so the wording lives in one place.
- **At most three classmates.** Three voices is already a lively group; more
  would bury the student's own answers.
- **Nothing is lost by moving the slider.** All three classmates are always
  stored. "Classmates: 1" uses the first; going back to 3 brings the other
  two back exactly as the student left them.
- **Classmates join and leave the chat visibly.** When the student closes
  the overlay having added or removed classmates, the live chat shows
  "Sam joined the chat" and Sam introduces themselves in character, or
  "Priya left the chat" and Priya says goodbye (section 3, chat members).
- **Changes save as they are made** (the frontend sends small partial
  updates) and apply from the classmates' **next** message. There is no
  separate "Save" step. "Done" just closes the overlay.
- **Reset to defaults** is one call.
- **The chat stays readable.** Each message records who said it and the name
  they had then. Renaming Sam later does not rewrite history, and two
  classmates in the chat never share a name.
- **Scores do not depend on settings.** A student can make the classmates
  gentle, but the marking is the same for everyone (see ground rules).

## Ground rules

- **Settings never touch marking.** `protege_invigilate` keeps
  `temperature=0.1` and its prompt, whatever the student picks. Understanding
  scores feed `topic_mastery`, so they must mean the same thing for everyone.
  Settings only change how the classmates *talk*.
- **One invigilator, one generation call.** A turn is marked once. Then one
  call writes every classmate's reply (`protege_group_turn`), so cost and
  latency stay close to today's and the classmates do not repeat each other.
- **Old data keeps working.** An assistant message without `agent` is
  classmate `a1`. A student with no saved settings gets the defaults, which
  reproduce today's chat exactly (one curious classmate, normal length,
  normal challenge, creativity 0.7, 6 answers per topic).

## 1. The catalogue (fixed, in code)

Served to the frontend so it can build the dropdowns and descriptions. Each
`prompt` is what the model is told; `label`, `description` and `example` are
what the student sees. `intro` is the fallback for what a classmate says on
joining, after "Hi, I'm <name>!" (section 3, chat members).

```python
PERSONALITIES = {
    "curious": {
        "label": "Curious",
        "description": "Friendly and keen. Asks about the main idea you have not explained yet.",
        "example": "Ooh, what does that actually mean?",
        "intro": "I'm curious about everything, so expect lots of questions!",
        "prompt": "Curious and friendly. Asks about the main idea they have not explained yet.",
    },
    "sceptic": {
        "label": "Sceptical",
        "description": "Politely doubts you. Asks why it is true, and about edge cases.",
        "example": "But why would that be true every time?",
        "intro": "Fair warning: I'll keep asking why until I'm convinced.",
        "prompt": "Politely sceptical. Asks why something is true, for evidence, or about an edge case.",
    },
    "precise": {
        "label": "Precise",
        "description": "Wants the exact definition, formula, units or steps.",
        "example": "What's the exact formula for that?",
        "intro": "I like things exact, so I'll ask for definitions and formulas.",
        "prompt": "Wants precision: exact definitions, formulas, units and the steps in order.",
    },
    "connector": {
        "label": "Big picture",
        "description": "Links it to other weeks and to real-world examples.",
        "example": "Is that like what we did in week 3?",
        "intro": "I'll try to link what you teach to the rest of the course.",
        "prompt": "Big picture. Asks how it links to other weeks or to a real-world example.",
    },
    "beginner": {
        "label": "Beginner",
        "description": "Totally new to it. Needs it in simple words, with an example.",
        "example": "Sorry, can you say that more simply?",
        "intro": "I'm totally new to this, so please keep it simple!",
        "prompt": "A complete beginner. Asks them to say it more simply or give an everyday example.",
    },
    "devil": {
        "label": "Devil's advocate",
        "description": "Suggests a plausible wrong idea and asks you to correct it.",
        "example": "Couldn't it just be the other way round?",
        "intro": "I'll suggest wrong ideas now and then. Your job is to set me straight!",
        "prompt": (
            "Plays devil's advocate: suggests a plausible MISCONCEPTION about the topic as a question and "
            "asks them to explain why it is wrong. Never presents it as fact."
        ),
    },
}

LENGTHS = {
    1: {"label": "Short", "words": (10, 35), "tokens": 160},
    2: {"label": "Normal", "words": (15, 70), "tokens": 320},  # today's
    3: {"label": "Detailed", "words": (40, 120), "tokens": 480},
}

CHALLENGES = {
    1: {"label": "Gentle", "description": "Encouraging, simple questions.",
        "prompt": "Gentle and encouraging; asks simple questions."},
    2: {"label": "Normal", "description": "Like a classmate who is paying attention.",
        "prompt": ""},  # today's
    3: {"label": "Tough", "description": "Pushes for reasons and precise answers.",
        "prompt": "Pushes hard: wants reasons and precise answers, and does not accept vague ones."},
}

# Creativity is one slider for the whole group: it is the call's temperature.
CREATIVITY_LABELS = [(0.3, "Focused"), (0.75, "Balanced"), (1.0, "Playful")]  # label = first bound >= value
```

## 2. The settings

```jsonc
{
  "agents": 2,              // 1-3: how many classmates take part (the first N below)
  "creativity": 0.7,        // 0.0-1.0, step 0.1: temperature of the classmates' call
  "turns_per_topic": 6,     // 2-10: answers before a topic closes and the next opens
  "classmates": [           // always exactly 3, ids a1-a3 in this order
    { "id": "a1", "name": "Mentora", "personality": "curious",   "length": 2, "challenge": 2 },
    { "id": "a2", "name": "Sam",     "personality": "sceptic",   "length": 2, "challenge": 2 },
    { "id": "a3", "name": "Priya",   "personality": "precise",   "length": 2, "challenge": 2 }
  ]
}
```

That is `DEFAULT_SETTINGS`. Per student per module.

- `a1` is drawn as the student's own Home mascot; `a2` and `a3` get their own
  looks on the frontend. Avatars are frontend-only; the backend only knows ids.
- Two personalities may be the same (the frontend warns but allows it).
- **Names**: trimmed, 1-20 characters, letters, digits, spaces, `'` and `-`
  only. Unique case-insensitively among the 3. Not `Student`, `Me` or `You`,
  since the transcript labels the student.

### Migration: `migrations/20261024000000_protege_settings.sql`

```sql
-- Mentora AI chat settings, one row per student per module. Missing row =
-- defaults (routes/protege.py DEFAULT_SETTINGS). Only the backend service
-- role touches it.
begin;

create table if not exists public.protege_settings (
  user_id    text not null references public.users (user_id) on delete cascade,
  module_id  uuid not null references public.modules (module_id) on delete cascade,
  settings   jsonb not null default '{}'::jsonb,
  updated_at timestamptz not null default now(),
  primary key (user_id, module_id)
);

alter table public.protege_settings enable row level security;
revoke all on public.protege_settings from anon, authenticated;
grant select, insert, update, delete on public.protege_settings to service_role;

commit;
```

Apply it once in the Supabase SQL editor, coordinating with whoever manages the
shared database.

### Merging and validation (`routes/protege.py`)

```python
def merge_settings(current: dict, patch: dict) -> dict:
    """Apply a partial update to full settings and validate the result.
    Raises SettingsError(field, message) on anything invalid; unknown keys
    are errors too, so a frontend typo shows up instead of being ignored.

    patch may hold any of agents / creativity / turns_per_topic, and
    `classmates` as a list of PARTIAL entries matched by id, e.g.
    {"classmates": [{"id": "a2", "personality": "devil"}]}."""


def load_settings(user_id: str, module_id: str) -> dict:
    """The saved row merged over DEFAULT_SETTINGS (a row saved before a key
    existed still gets that key's default). A row that no longer validates
    falls back to the defaults and logs a warning; it never breaks the chat."""


def active_classmates(settings: dict) -> list[dict]:
    return settings["classmates"][: settings["agents"]]
```

`SettingsError` carries `field` (e.g. `"classmates.a2.name"`) so the frontend
can put the message under the right control.

## 3. Endpoints

All use `@require_auth`, `_no_store`, and `ingest.user_module` for ownership
(404 if not the caller's), like the rest of the file.

### `GET /api/protege/settings?module_id=`

```jsonc
{
  "settings": { /* full settings, as in section 2 */ },
  "defaults": { /* DEFAULT_SETTINGS */ },
  "limits": { "agents": [1, 3], "creativity": [0, 1], "turns_per_topic": [2, 10], "name_max": 20 },
  "catalogue": {
    "personalities": [ { "id": "curious", "label": "Curious", "description": "...", "example": "...", "intro": "..." } ],
    "lengths":       [ { "id": 1, "label": "Short" }, { "id": 2, "label": "Normal" }, { "id": 3, "label": "Detailed" } ],
    "challenges":    [ { "id": 1, "label": "Gentle", "description": "..." } ],
    "creativity":    [ { "max": 0.3, "label": "Focused" }, { "max": 0.75, "label": "Balanced" }, { "max": 1.0, "label": "Playful" } ]
  }
}
```

`catalogue` never includes the `prompt` strings. The order of
`personalities` is the dropdown order.

### `PATCH /api/protege/settings`

Body: `{ "module_id": "...", "settings": <partial, see merge_settings> }`.
Upsert on `(user_id, module_id)` with `updated_at = now()`. Returns the same
shape as GET. The frontend sends one of these per control change, debounced,
so it must be cheap: one select, one upsert, no AI.

| Case | Status | Body |
| --- | --- | --- |
| `module_id` or `settings` missing | 400 | `{error}` |
| Invalid value | 400 | `{error, field}` |
| Not the caller's module | 404 | `{error}` |
| Database failure | 502 | `{error}` |

### `DELETE /api/protege/settings?module_id=`

Reset to defaults: deletes the row and returns the GET shape with
`DEFAULT_SETTINGS`.

### Changed: `GET /api/protege/chat`

Add `"settings"` (full) and `"agents"` (the **active** classmates,
`[{id, name, personality}]`) at the top level, so the header can show who is
in the chat without a second request.

### Changed: `POST /api/protege/turn`

The response gains `replies`, the classmates' messages in speaking order
(lead first):

```json
{
  "reply": "But why would it stop once the concentrations match?",
  "replies": [
    { "agent": "a2", "name": "Sam", "content": "But why would it stop once the concentrations match?" },
    { "agent": "a3", "name": "Priya", "content": "And is that the same equation for gases?" }
  ],
  "assessment": { "...": "unchanged" },
  "session": { "...": "transcript gains one entry per reply" },
  "finished": false
}
```

`reply` stays the lead's message so an older frontend still works. When
`finished` is true, `reply` is null and `replies` is `[]`, as today, and
`next` opens the next topic.

### Changed: `POST /api/protege/chat/next`

Unchanged body. The opening question comes from the lead for that topic
(section 5). On the **first topic of a new chat** with more than one
classmate, each other classmate adds one short hello after the question, in
character (`"Hi, I'm Sam. I'll be the one asking 'but why?'"`), written in the
same call as the opening question.

### New: `POST /api/protege/chat/members`

Body: `{ "module_id": "..." }`. The frontend calls it when the overlay closes
and the active classmates changed. The backend works out the change itself,
so a double call or a lost request cannot add the same join twice:

1. Find the live topic (`_active_session`). None: 409
   `"There is no chat going on."` (the frontend then just says the
   classmates join the next chat).
2. The chat's **members** are stored on its first topic's opening, next to
   `chat_id` and `summary`: `opening.members = ["a1", "a2"]`. A chat
   without one has `["a1"]`.
3. Compare with `active_classmates(load_settings(...))`. For each removed
   id append a `leave` entry, then for each added id a `join` entry, to the
   **live topic's** transcript, then save the new `opening.members`.
4. Return `{ "session": _shape(live), "joined": [...], "left": [...] }`.
   No change returns the session untouched with empty lists.

```jsonc
{ "role": "assistant", "agent": "a2", "name": "Sam", "event": "join",
  "content": "Hi, I'm Sam! Fair warning: I'll keep asking why until I'm convinced." }
{ "role": "assistant", "agent": "a3", "name": "Priya", "event": "leave",
  "content": "I'll leave you to it. Thanks for teaching me, see you next time!" }
```

What they say comes from one small call, `gemini.protege_member_lines(...)`
(one line per classmate, in character, at most 30 words, no questions,
`creativity` as temperature). If it fails, use the fallbacks:
`"Hi, I'm {name}! {intro}"` and the goodbye above. The route must not fail
because of the AI.

Also: `_open_segment` for a **new** chat writes `opening.members` from the
current settings, and the hellos in "Changed: POST /api/protege/chat/next"
count as those members' joins (no separate `join` entries are needed).

**Event entries are not part of the teaching.** `own_turns`, `_transcript`
for the invigilator, the answer count behind `turns_per_topic` and lead
rotation all skip entries with `event`. The classmates' own group call may
see them (so a newcomer can say "I just joined").

### Transcript entries

```jsonc
{ "role": "assistant", "content": "But why…?", "agent": "a2", "name": "Sam" }
```

One entry per classmate message. `name` is a snapshot, so history shows the
name used at the time. Entries without `agent` are `a1`; without `name`, the
frontend uses the current name.

## 4. `gemini.py`

### Describing a classmate to the model

```python
def _describe(c: dict, lead: bool = False) -> str:
    """One classmate's line in the system prompt."""
    p = PERSONALITIES[c["personality"]]
    low, high = LENGTHS[c["length"]]["words"]
    push = CHALLENGES[c["challenge"]]["prompt"]
    tag = " (LEAD)" if lead else ""
    return f"- {c['id']} {c['name']}{tag}: {p['prompt']} {push} Messages {low}-{high} words.".replace("  ", " ")
```

### Who said what

`_transcript()` labels classmates by their **snapshot name**, so the
invigilator and the classmates both read a group conversation:

```python
def _transcript(messages: list[dict]) -> str:
    lines = []
    for m in messages[-PROTEGE_MAX_TURNS:]:
        if m["role"] == "user":
            who = "STUDENT (teaching)"
        else:
            who = f"AI STUDENT {m['name']} (learning)" if m.get("name") else "AI STUDENT (learning)"
        lines.append(f"{who}: {str(m['content']).strip()}")
    return "\n".join(lines)
```

### `protege_group_turn`: all classmates, one call

Used for **every** chat, including one classmate (a group of one), so a
student who changes Mentora's personality gets it applied too. With the
defaults and one classmate, the result should read like today's
`protege_student_turn`. Keep that function for the legacy resurface path only.

```python
class GroupMessage(BaseModel):
    agent: str = Field(description="The classmate's id, e.g. a2")
    content: str = Field(description="What they say, without their name in front")


class GroupTurn(BaseModel):
    messages: list[GroupMessage]


GROUP_PROMPT = (
    "You are writing the next replies of a small study group. The classmates below have NOT studied this "
    "topic; another student is teaching it to them. Each classmate has their own personality, length and "
    "manner: keep every one in character.\n\n"
    "Rules:\n"
    "- The LEAD speaks first and asks exactly ONE genuine question, about the first item of WHAT THEY HAVE "
    "NOT COVERED when it is given, in their own voice.\n"
    "- Each other classmate may add ONE short message: a reaction, agreement, confusion, or building on the "
    "lead's question. At most ONE of them may ask a second question; the rest ask none. Leave out a "
    "classmate with nothing useful to add. Never repeat what another said.\n"
    "- When WHAT THEY HAVE NOT COVERED is empty and nothing is left to ask, the lead thanks them and says back "
    "the specific thing they now understand; others may add one line of thanks.\n"
    "- Never explain the topic yourselves and never state the answer; you do not know it.\n"
    "- If the student said something that sounds off, a classmate says what confused them and asks them to "
    "go over it again, without correcting them outright.\n"
    "- Warm and natural. No preamble, bullet points or markdown."
)


def protege_group_turn(
    messages: list[dict], topic: str, classmates: list[dict], lead_id: str,
    creativity: float, context: str = "", gaps: list[str] | None = None,
) -> list[dict]:
    """The classmates' replies, lead first: [{agent, name, content}]."""
    people = "\n".join(_describe(c, c["id"] == lead_id) for c in classmates)
    system = GROUP_PROMPT + f"\n\nCLASSMATES:\n{people}\n\nTOPIC THEY ARE TEACHING YOU: {topic}"
    if gaps:
        system += "\n\nWHAT THEY HAVE NOT COVERED:\n" + "\n".join(f"- {g}" for g in gaps)
    if context:
        system += ("\n\nCOURSE MATERIALS (for your understanding only - never quote or explain these back "
                   "to them):\n" + context)
    # generate_content: system_instruction=system, contents=_transcript(messages),
    # temperature=creativity, response_schema=GroupTurn, thinking_budget=0,
    # max_output_tokens = 64 + sum(LENGTHS[c["length"]]["tokens"] for c in classmates).
    # Errors through _translate, as the other protege_* functions do.
    return _tidy_group(turn.messages, classmates, lead_id)
```

`_tidy_group` drops unknown ids, keeps the first message per id, strips a
leading `"Sam:"` if the model adds one anyway, drops empty messages, puts the
lead first, attaches `name` from the classmate, and caps the list at
`len(classmates)`. No lead message at all is `GeminiError(..., 502)`.

### Opening question and hellos

`protege_open_question(topic, week, context, previous_topic, lead, others=[], creativity=0.7)`.
`lead` is the classmate dict and its `_describe()` line goes into the system
prompt. With `others` (a new group chat only), it returns the same
`GroupTurn` shape: the lead's question first, then one in-character hello per
other classmate. The question must still be in the lead's voice and length.

### Recap

`protege_chat_summary(..., classmates=None)`: with more than one, the intro
speaks for the group ("Here's what we learned from you today!") in the
`a1` classmate's voice. Content and accuracy rules are unchanged; the recap
is for revising, so it does **not** take personality, length or challenge.

### Not passed to settings

`protege_invigilate` gets no settings. `extract_*`, `synthesise_*` and
`mark_answer` are untouched.

## 5. `routes/protege.py`

- **Who leads**: `lead = classmates[answers % len(classmates)]` in a turn,
  where `answers` is the student's answers on this topic. When opening a
  topic, use `classmates[segments_in_chat % len(classmates)]`. Each classmate
  gets its turn to ask the main question.
- **`turn()`**: `settings = load_settings(...)`. Replace `MAX_TOPIC_TURNS`
  with `settings["turns_per_topic"]`. Mark as today, then if not finished
  call `protege_group_turn(own, topic, active_classmates(settings), lead["id"], settings["creativity"], materials, gaps)`
  and append each reply as its own transcript entry with `agent` and `name`.
  Return `reply` (the lead's content) and `replies`.
- **`_open_segment()`**: takes `settings`; saves the opening question with
  `agent`, `name` and `opening` (as today) on the same entry, then any hellos
  as separate entries.
- **A settings change mid-topic** needs no special handling: the next turn
  loads the new settings. A classmate removed by lowering `agents` stops
  speaking; its earlier messages stay.
- **`_resurface_turn()`** (legacy detour): unchanged, single voice; tag its
  replies `agent: "a1"` with a1's current name.
- **`chat()`**: add `settings` and `agents` to the response.
- User-visible errors and docstrings: "Mentora AI" and "classmates" instead
  of "Protege" and "the lion". Paths stay `/api/protege/...`.

## 6. Tests (`tests/test_protege_settings.py`)

- `merge_settings`: partial top-level update; partial classmate update by id;
  rejects unknown keys, unknown ids, booleans, out-of-range numbers, a
  non-integer `agents`, an unknown personality, bad and duplicate names.
  `field` points at the right control.
- `load_settings`: no row gives the defaults; a partial row merges over them;
  an invalid row falls back to the defaults and does not raise.
- Lowering then raising `agents` keeps a2/a3 as customised.
- `POST /api/protege/chat/members`: adding a classmate appends one `join`
  entry, removing one appends a `leave` entry; a second call with no change
  appends nothing; no live chat gives 409; event entries are left out of
  marking and answer counts.
- `GET` / `PATCH` / `DELETE /api/protege/settings`: auth, 404 for someone
  else's module, upsert, reset. `catalogue` has no `prompt` strings.
- Lead rotation across turns and across topics.
- `_tidy_group`: unknown ids dropped, duplicates collapsed, lead first, name
  prefixes stripped, names attached, no lead gives `GeminiError`.
- `turn()` with 3 classmates and a fake Gemini: three transcript entries
  with `agent` and `name`; `replies` in order; `reply` equal to the lead's
  message; the invigilator called once with `temperature=0.1`; the group call
  made with `temperature == creativity`.
- `turn()` with no settings row: same fields as today plus `replies`,
  `agent` and `name`. `tests/test_protege_chat.py` still passes.

## Out of scope

- Raw model parameters (top-p, top-k, penalties, token limits) in the UI, on
  purpose: see "What the student sees".
- More than 3 classmates, or choosing which ids take part (always the first N).
- Per-chat settings: settings are per module, and a chat uses whatever is
  current.
- Classmates talking to each other without a student turn in between.
