"""What a Mentora AI classmate can be like: the fixed choices behind the Chat
settings overlay (MENTORA_SETTINGS.md).

Each entry has what the student sees (label, description, example, and
`intro`, the fallback for what a classmate says on joining a chat) and what
the model is told (prompt). The frontend gets the first part from
GET /api/protege/settings; the prompts stay on the server.
"""

from __future__ import annotations

# Dict order is the dropdown order.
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

# `words` is what the model is asked for; `tokens` is that classmate's share
# of the call's output budget.
LENGTHS = {
    1: {"label": "Short", "words": (10, 35), "tokens": 160},
    2: {"label": "Normal", "words": (15, 70), "tokens": 320},  # today's
    3: {"label": "Detailed", "words": (40, 120), "tokens": 480},
}

CHALLENGES = {
    1: {
        "label": "Gentle",
        "description": "Encouraging, simple questions.",
        "prompt": "Gentle and encouraging; asks simple questions.",
    },
    2: {"label": "Normal", "description": "Like a classmate who is paying attention.", "prompt": ""},  # today's
    3: {
        "label": "Tough",
        "description": "Pushes for reasons and precise answers.",
        "prompt": "Pushes hard: wants reasons and precise answers, and does not accept vague ones.",
    },
}

# What a classmate says when the AI line for a join or leave cannot be had.
JOIN_FALLBACK = "Hi, I'm {name}! {intro}"
LEAVE_FALLBACK = "I'll leave you to it. Thanks for teaching me, see you next time!"

# Creativity is one slider for the whole group: it is the call's temperature.
# A value's label is the first whose bound is >= it.
CREATIVITY_LABELS = [(0.3, "Focused"), (0.75, "Balanced"), (1.0, "Playful")]


def creativity_label(value: float) -> str:
    return next((label for bound, label in CREATIVITY_LABELS if value <= bound), CREATIVITY_LABELS[-1][1])


def public_catalogue() -> dict:
    """The catalogue as the frontend sees it: no prompt strings."""
    return {
        "personalities": [
            {"id": key, "label": p["label"], "description": p["description"], "example": p["example"], "intro": p["intro"]}
            for key, p in PERSONALITIES.items()
        ],
        "lengths": [{"id": key, "label": v["label"]} for key, v in LENGTHS.items()],
        "challenges": [
            {"id": key, "label": v["label"], "description": v["description"]} for key, v in CHALLENGES.items()
        ],
        "creativity": [{"max": bound, "label": label} for bound, label in CREATIVITY_LABELS],
    }
