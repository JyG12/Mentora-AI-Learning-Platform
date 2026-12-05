"""Mascot shop routes: spend focus coins on things for the mascot to wear.

  GET  /api/shop          -> the shop (below)
  POST /api/shop/buy      {item_id} -> buy it and put it on
  POST /api/shop/equip    {slot, item_id | null} -> wear something bought, or take a slot off

Every route answers with the whole shop:

  {coins: {earned, spent, balance}, level, owned: [item_id], gear: {slot: item_id},
   items: [{id, slot, name, price, level, free, blob}], stats: <the focus stats, as /api/focus gives them>}

`stats` is there so the top bar and Home redraw the mascot straight away. The
catalogue and the rules are shop.py's; coins and levels are focus.py's.
"""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

import shop
from auth import require_auth
from routes.focus import stats_now
from supabase_client import get_supabase_admin

bp = Blueprint("shop", __name__, url_prefix="/api/shop")


def _error(message: str, status: int):
    return jsonify({"error": message}), status


def _users():
    return get_supabase_admin().table("users")


def _page(status: int = 200):
    stats = stats_now()
    owned = [
        p["item_id"]
        for p in get_supabase_admin().table("shop_purchases").select("item_id").eq("user_id", g.user_id).execute().data
    ]
    response = jsonify(
        {
            "coins": stats["coins"],
            "level": stats["mascot"]["level"],
            "owned": owned,
            "gear": stats["mascot"]["gear"],
            "items": shop.ITEMS,
            "stats": stats,
        }
    )
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _wear(slot: str, item_id: str | None) -> None:
    rows = _users().select("*").eq("user_id", g.user_id).execute().data
    gear = shop.clean_gear(rows[0].get("mascot_gear") if rows else None)
    if item_id:
        gear[slot] = item_id
    else:
        gear.pop(slot, None)
    _users().update({"mascot_gear": gear}).eq("user_id", g.user_id).execute()


def _guarded(work):
    try:
        return work()
    except Exception:
        current_app.logger.exception("Shop request failed for %s", g.user_id)
        return _error("Unable to load the shop. Please try again.", 502)


@bp.get("")
@require_auth
def page():
    return _guarded(_page)


@bp.post("/buy")
@require_auth
def buy():
    body = request.get_json(silent=True) or {}
    item = shop.BY_ID.get(str(body.get("item_id") or ""))
    if not item:
        return _error("That is not in the shop.", 400)
    if item["free"]:
        return _error("That one is free: just wear it.", 400)

    def work():
        stats = stats_now()
        bought = get_supabase_admin().table("shop_purchases").select("item_id").eq("user_id", g.user_id).execute().data
        if any(p["item_id"] == item["id"] for p in bought):
            return _error("You already have that.", 409)
        if stats["mascot"]["level"] < item["level"]:
            return _error(f"Reach level {item['level']} to buy the {item['name'].lower()}.", 403)
        if stats["coins"]["balance"] < item["price"]:
            short = item["price"] - stats["coins"]["balance"]
            return _error(f"You need {short} more coins. Finish a focus block to earn some.", 409)
        get_supabase_admin().table("shop_purchases").insert(
            {"user_id": g.user_id, "item_id": item["id"], "price": item["price"]}
        ).execute()
        _wear(item["slot"], item["id"])
        return _page(201)

    return _guarded(work)


@bp.post("/equip")
@require_auth
def equip():
    body = request.get_json(silent=True) or {}
    slot, item_id = body.get("slot"), body.get("item_id")
    if slot not in shop.SLOTS:
        return _error(f"'slot' must be one of {', '.join(shop.SLOTS)}", 400)
    if item_id is not None and (item_id not in shop.BY_ID or shop.BY_ID[item_id]["slot"] != slot):
        return _error("That does not go there.", 400)

    def work():
        if item_id and not shop.BY_ID[item_id]["free"]:
            owned = get_supabase_admin().table("shop_purchases").select("item_id").eq("user_id", g.user_id).execute().data
            if not any(p["item_id"] == item_id for p in owned):
                return _error("Buy it first.", 403)
        _wear(slot, item_id)
        return _page()

    return _guarded(work)
