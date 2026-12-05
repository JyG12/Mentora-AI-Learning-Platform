"""How accurately learning outcomes are extracted, from what students did.

Every outcome the AI reads off a course outline ends up judged by a student:

  kept     still there, worded as the AI wrote it     -> the AI was right
  edited   still there, reworded                      -> right idea, wrong words
  dropped  dismissed (kept as a tombstone)            -> the AI was wrong
  added    the student typed one in after the outline -> the AI missed it

From those, per outline and per prompt version:

  precision = (kept + edited) / (kept + edited + dropped)   how much it found was right
  recall    = (kept + edited) / (kept + edited + added)     how much of the real list it found
  exact     = kept / (kept + edited + dropped)              right AND worded right

Outcomes now arrive accepted, so an outline nobody has touched looks perfect
whether it is or not. The headline numbers therefore only count "reviewed"
outlines: ones where the student dropped, reworded, added or ticked off at
least one outcome. Untouched outlines are listed, never averaged in.

Known blind spot: clearing the whole list at once deletes the AI's outcomes
instead of dismissing them (routes/classrooms.replace_outcomes), so those
drops are not seen.

The maths is pure; load() reads Supabase for routes/outcome_accuracy.py and
scripts/outcome_accuracy.py.
"""

from __future__ import annotations

import logging
from collections import Counter

from supabase_client import get_supabase_admin

log = logging.getLogger(__name__)

UNKNOWN_VERSION = "before tracking"
BATCH = 200


def _norm(text) -> str:
    return " ".join(str(text or "").split()).lower()


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 3) if denominator else None


def _counts() -> dict:
    return {"kept": 0, "edited": 0, "dropped": 0, "added": 0, "pending": 0}


def _finish(row: dict) -> dict:
    right = row["kept"] + row["edited"]
    judged = right + row["dropped"]
    row["found"] = judged
    row["precision"] = _rate(right, judged)
    row["recall"] = _rate(right, right + row["added"])
    row["exact"] = _rate(row["kept"], judged)
    return row


def summarise(outlines: list[dict], outcomes: list[dict], modules: dict[str, str] | None = None) -> dict:
    """outlines: course_outline module_contents rows {content_id, module_id,
    title, created_at}. outcomes: learning_outcomes rows {module_id,
    content_id, outcome_text, ai_text, status, source, prompt_version,
    completed, created_at} for those modules. modules: {module_id: code}.

    -> {overall, by_prompt_version, outlines}: totals over reviewed outlines,
    the same split by prompt version, and every outline worst first."""
    modules = modules or {}
    by_id = {o["content_id"]: o for o in outlines}
    # A student's own outcome is credited to the newest outline the module had
    # when they typed it: that is the list they found something missing from.
    by_module: dict[str, list[dict]] = {}
    for o in sorted(outlines, key=lambda o: str(o.get("created_at") or "")):
        by_module.setdefault(o["module_id"], []).append(o)

    rows: dict[str, dict] = {}
    versions: dict[str, Counter] = {}
    for o in outlines:
        rows[o["content_id"]] = {
            "content_id": o["content_id"],
            "module_code": modules.get(o["module_id"]),
            "title": o.get("title"),
            "created_at": o.get("created_at"),
            "reviewed": False,
            **_counts(),
        }
        versions[o["content_id"]] = Counter()

    for item in outcomes:
        source = item.get("source") or "user"
        status = item.get("status") or "confirmed"
        if source == "ai":
            row = rows.get(item.get("content_id"))
            if row is None:
                continue
            versions[item["content_id"]][item.get("prompt_version") or UNKNOWN_VERSION] += 1
            if status == "dismissed":
                row["dropped"] += 1
                row["reviewed"] = True
            elif status == "pending":
                row["pending"] += 1
            elif _norm(item.get("outcome_text")) != _norm(item.get("ai_text") or item.get("outcome_text")):
                row["edited"] += 1
                row["reviewed"] = True
            else:
                row["kept"] += 1
            if item.get("completed"):
                row["reviewed"] = True
        elif status != "dismissed":
            made = str(item.get("created_at") or "")
            earlier = [o for o in by_module.get(item.get("module_id"), []) if str(o.get("created_at") or "") <= made]
            if not earlier:
                continue  # typed before any outline: there was no AI list to miss it from
            row = rows[earlier[-1]["content_id"]]
            row["added"] += 1
            row["reviewed"] = True

    for cid, row in rows.items():
        row["prompt_version"] = versions[cid].most_common(1)[0][0] if versions[cid] else UNKNOWN_VERSION
        _finish(row)

    reviewed = [r for r in rows.values() if r["reviewed"]]
    overall = {"outlines": len(reviewed), "outlines_not_reviewed": len(rows) - len(reviewed), **_counts()}
    grouped: dict[str, dict] = {}
    for r in reviewed:
        g = grouped.setdefault(r["prompt_version"], {"prompt_version": r["prompt_version"], "outlines": 0, **_counts()})
        g["outlines"] += 1
        for k in _counts():
            g[k] += r[k]
            overall[k] += r[k]
    _finish(overall)
    by_version = sorted((_finish(g) for g in grouped.values()), key=lambda g: g["prompt_version"])

    # Reviewed first, worst precision first; untouched outlines last.
    listed = sorted(
        rows.values(),
        key=lambda r: (not r["reviewed"], r["precision"] if r["precision"] is not None else 2.0, r["recall"] or 0),
    )
    return {"overall": overall, "by_prompt_version": by_version, "outlines": listed}


# -- reading Supabase --------------------------------------------------------

OUTCOME_COLUMNS = "module_id, content_id, outcome_text, ai_text, status, source, prompt_version, completed, created_at"
# Before 20261011000400_outcome_accuracy.sql: no ai_text or prompt_version.
OUTCOME_COLUMNS_OLD = "module_id, content_id, outcome_text, status, source, completed, created_at"


def load(limit: int = 2000) -> dict:
    """Read every course outline and its module's outcomes, and summarise."""
    supabase = get_supabase_admin()
    outlines = (
        supabase.table("module_contents")
        .select("content_id, module_id, title, created_at")
        .eq("content_type", "course_outline")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
        .data
    )
    module_ids = sorted({o["module_id"] for o in outlines})
    outcomes: list[dict] = []
    modules: dict[str, str] = {}
    columns = OUTCOME_COLUMNS
    for start in range(0, len(module_ids), BATCH):
        batch = module_ids[start : start + BATCH]
        try:
            outcomes += supabase.table("learning_outcomes").select(columns).in_("module_id", batch).execute().data
        except Exception:  # noqa: BLE001
            if columns == OUTCOME_COLUMNS_OLD:
                raise
            log.warning("learning_outcomes has no ai_text yet; edits cannot be told from kept outcomes")
            columns = OUTCOME_COLUMNS_OLD
            outcomes += supabase.table("learning_outcomes").select(columns).in_("module_id", batch).execute().data
        for m in supabase.table("modules").select("module_id, module_code").in_("module_id", batch).execute().data:
            modules[m["module_id"]] = m["module_code"]
    report = summarise(outlines, outcomes, modules)
    report["edits_tracked"] = columns == OUTCOME_COLUMNS
    return report
