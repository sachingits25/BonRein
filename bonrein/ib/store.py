"""Saved user data (deals, tasks, peer groups, alerts, checklists, preferences, scenarios...) in SQLite.

Each item is a JSON document with an id, a kind and timestamps, so new kinds need no schema change.
"""
from __future__ import annotations

import json
import time
from typing import Any

from .data import _LOCK, connect

KINDS = {"deal", "task", "peer_group", "alert", "alert_event", "snapshot", "checklist", "chart_pref", "scenario",
         "profile", "precedent", "watchlist", "note", "schedule", "user_profile", "bookmark"}


HOOKS: dict = {}  # kind -> fn(old item or None, new item) -> new item, run before saving (e.g. deal stage history)


def _con():
    con = connect()
    con.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, data TEXT, created REAL, updated REAL)")
    con.execute("CREATE INDEX IF NOT EXISTS items_kind ON items(kind)")
    return con


def _check(kind: str) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind}")


def list_items(kind: str, where: dict | None = None) -> list[dict]:
    """All items of a kind, newest first. `where` filters on equal field values (compared as text)."""
    _check(kind)
    with _con() as con:
        rows = con.execute("SELECT id, data, created, updated FROM items WHERE kind=? ORDER BY id", (kind,)).fetchall()
    out = []
    for i, d, c, u in rows:
        item = json.loads(d)
        item.update({"id": i, "created": c, "updated": u})
        if where and any(str(item.get(k)) != str(v) for k, v in where.items()):
            continue
        out.append(item)
    return out


def get(kind: str, item_id: int) -> dict | None:
    _check(kind)
    with _con() as con:
        row = con.execute("SELECT id, data, created, updated FROM items WHERE kind=? AND id=?", (kind, item_id)).fetchone()
    if not row:
        return None
    item = json.loads(row[1])
    item.update({"id": row[0], "created": row[2], "updated": row[3]})
    return item


def save(kind: str, item: dict) -> dict:
    """Insert (no id) or update (with id). Returns the saved item."""
    _check(kind)
    item = dict(item)
    iid = item.pop("id", None)
    item.pop("created", None)
    item.pop("updated", None)
    now = time.time()
    if kind in HOOKS:
        item = HOOKS[kind](get(kind, int(iid)) if iid else None, item)
    body = json.dumps(item, default=str)
    with _LOCK, _con() as con:
        if iid:
            cur = con.execute("UPDATE items SET data=?, updated=? WHERE id=? AND kind=?", (body, now, int(iid), kind))
            if cur.rowcount == 0:
                raise ValueError(f"{kind} {iid} not found")
        else:
            iid = con.execute("INSERT INTO items (kind, data, created, updated) VALUES (?,?,?,?)", (kind, body, now, now)).lastrowid
    return get(kind, int(iid))


def delete(kind: str, item_id: int) -> None:
    _check(kind)
    with _LOCK, _con() as con:
        con.execute("DELETE FROM items WHERE kind=? AND id=?", (kind, int(item_id)))


def replace_all(kind: str, items: list[dict], where: dict | None = None) -> list[dict]:
    """Make the stored items of a kind (optionally only those matching `where`) equal to `items`:
    update rows that keep their id, insert new ones, delete the rest. Used by editable grids."""
    existing = {x["id"] for x in list_items(kind, where)}
    keep = set()
    for it in items:
        if not any(v not in (None, "") for k, v in it.items() if k not in ("id", "created", "updated")):
            continue  # blank grid row
        if where:
            it = {**it, **where}
        if it.get("id") and int(it["id"]) in existing:
            keep.add(int(it["id"]))
            save(kind, it)
        else:
            it = {k: v for k, v in it.items() if k != "id"}
            keep.add(save(kind, it)["id"])
    for i in existing - keep:
        delete(kind, i)
    return list_items(kind, where)


def setting(key: str, default: Any = None) -> Any:
    rows = [x for x in list_items("profile") if x.get("key") == key]
    return rows[-1].get("value", default) if rows else default
