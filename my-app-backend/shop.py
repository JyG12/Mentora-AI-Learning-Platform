"""The mascot shop: what coins buy, and what a mascot is wearing.

Coins come from finished focus blocks (focus.py); every purchase is a
shop_purchases row, so the balance is coins earned less prices paid. An item
is bought once and kept. Some need the mascot to have reached a level first.

What the mascot wears is users.mascot_gear, one item per slot:

  hat         on top of the circle
  neck        over the bottom edge
  held        at the bottom right
  background  behind the circle, where the page has room for one
  color       the circle's colour, in place of the profile's
  eyes, mouth, outfit, face (glasses)
              the blob mascot's own: only it has a face and a body to dress

Items marked `free` are everyone's without buying (price 0): the blob's
basic eyes, mouths and a plain tee. `blob` items only show on the blob.

The frontend draws each item from its id (components/MascotGear.tsx), so an
id here must have a drawing there.
"""

from __future__ import annotations

SLOTS = ("hat", "neck", "held", "background", "color", "eyes", "mouth", "outfit", "face")
BLOB_SLOTS = ("eyes", "mouth", "outfit", "face")

ITEMS: list[dict] = [
    {"id": "beanie", "slot": "hat", "name": "Cosy beanie", "price": 30, "level": 1},
    {"id": "cap", "slot": "hat", "name": "Graduation cap", "price": 40, "level": 1},
    {"id": "party", "slot": "hat", "name": "Party hat", "price": 50, "level": 2},
    {"id": "wizard", "slot": "hat", "name": "Wizard hat", "price": 120, "level": 4},
    {"id": "crown", "slot": "hat", "name": "Crown", "price": 300, "level": 8},
    {"id": "scarf", "slot": "neck", "name": "Striped scarf", "price": 40, "level": 1},
    {"id": "bowtie", "slot": "neck", "name": "Bow tie", "price": 50, "level": 2},
    {"id": "medal", "slot": "neck", "name": "Gold medal", "price": 200, "level": 6},
    {"id": "pencil", "slot": "held", "name": "Pencil", "price": 30, "level": 1},
    {"id": "book", "slot": "held", "name": "Favourite book", "price": 40, "level": 1},
    {"id": "coffee", "slot": "held", "name": "Coffee", "price": 60, "level": 2},
    {"id": "library", "slot": "background", "name": "Library", "price": 60, "level": 1},
    {"id": "night", "slot": "background", "name": "Night sky", "price": 100, "level": 3},
    {"id": "beach", "slot": "background", "name": "Beach", "price": 150, "level": 5},
    {"id": "sakura", "slot": "background", "name": "Sakura", "price": 200, "level": 7},
    {"id": "coral", "slot": "color", "name": "Coral", "price": 40, "level": 1},
    {"id": "mint", "slot": "color", "name": "Mint", "price": 60, "level": 2},
    {"id": "rose", "slot": "color", "name": "Rose", "price": 60, "level": 2},
    {"id": "gold", "slot": "color", "name": "Gold", "price": 120, "level": 4},
    # The blob's own. Free ones need no buying.
    {"id": "dots", "slot": "eyes", "name": "Dot eyes", "price": 0, "level": 1, "free": True},
    {"id": "happy", "slot": "eyes", "name": "Happy eyes", "price": 0, "level": 1, "free": True},
    {"id": "round", "slot": "eyes", "name": "Big round eyes", "price": 0, "level": 1, "free": True},
    {"id": "wink", "slot": "eyes", "name": "Wink", "price": 30, "level": 1},
    {"id": "sparkle", "slot": "eyes", "name": "Sparkly eyes", "price": 50, "level": 2},
    {"id": "stars", "slot": "eyes", "name": "Star eyes", "price": 80, "level": 3},
    {"id": "smile", "slot": "mouth", "name": "Smile", "price": 0, "level": 1, "free": True},
    {"id": "grin", "slot": "mouth", "name": "Big grin", "price": 0, "level": 1, "free": True},
    {"id": "ooh", "slot": "mouth", "name": "Ooh", "price": 0, "level": 1, "free": True},
    {"id": "cat", "slot": "mouth", "name": "Cat mouth", "price": 30, "level": 1},
    {"id": "tongue", "slot": "mouth", "name": "Cheeky tongue", "price": 40, "level": 2},
    {"id": "tee", "slot": "outfit", "name": "Plain tee", "price": 0, "level": 1, "free": True},
    {"id": "stripes", "slot": "outfit", "name": "Striped sweater", "price": 50, "level": 1},
    {"id": "hoodie", "slot": "outfit", "name": "Hoodie", "price": 60, "level": 1},
    {"id": "overalls", "slot": "outfit", "name": "Overalls", "price": 80, "level": 2},
    {"id": "ntu", "slot": "outfit", "name": "NTU jacket", "price": 120, "level": 3},
    {"id": "tux", "slot": "outfit", "name": "Tuxedo", "price": 250, "level": 6},
    {"id": "roundglasses", "slot": "face", "name": "Round glasses", "price": 40, "level": 1},
    {"id": "shades", "slot": "face", "name": "Sunglasses", "price": 80, "level": 2},
    {"id": "hearts", "slot": "face", "name": "Heart glasses", "price": 120, "level": 4},
]
for _item in ITEMS:
    _item.setdefault("free", False)
    _item["blob"] = _item["slot"] in BLOB_SLOTS
BY_ID = {item["id"]: item for item in ITEMS}
FREE = {item["id"] for item in ITEMS if item["free"]}


def clean_gear(gear, owned: set[str] | None = None) -> dict:
    """The stored gear with anything unknown, misplaced or (given `owned`)
    not bought dropped."""
    if not isinstance(gear, dict):
        return {}
    out = {}
    for slot in SLOTS:
        item = BY_ID.get(gear.get(slot) or "")
        if item and item["slot"] == slot and (owned is None or item["free"] or item["id"] in owned):
            out[slot] = item["id"]
    return out
