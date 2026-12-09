"""A stand-in for ``hindsight-api`` that the tests start as a real process.

It answers the routes Gary uses, keeps its memories in a JSON file next to itself so they
survive a restart, and exits by itself when idle, like the real one does with ``--idle-timeout``.
"""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None  # type: ignore[assignment]

STATE = Path(os.environ.get("FAKE_HINDSIGHT_STATE", "fake-hindsight.json"))
last_request = time.monotonic()


def load() -> dict:
    if STATE.is_file():
        return json.loads(STATE.read_text(encoding="utf-8"))
    return {"memories": [], "operations": {}, "env": {}, "starts": 0}


LOCK = threading.RLock()


def save(state: dict) -> None:
    """Write the whole state in one step, so a reader never sees half a file."""
    temporary = STATE.with_suffix(f".{threading.get_ident()}.tmp")
    temporary.write_text(json.dumps(state), encoding="utf-8")
    for _ in range(50):
        try:
            os.replace(temporary, STATE)
            return
        except PermissionError:  # Windows, while somebody is reading the file
            time.sleep(0.02)


def update(change) -> dict:
    """Read, change and write the state as one step. Requests are handled in threads, and
    two fakes may run at once (a test that starts two), so it also locks across processes."""
    with LOCK, STATE.with_suffix(".lock").open("a") as held:
        if fcntl is not None:
            fcntl.flock(held, fcntl.LOCK_EX)
        state = load()
        change(state)
        save(state)
        return state


def listed(state: dict) -> list[dict]:
    """The memories as the list endpoint shows them, newest first. Each saved item is one
    world fact, plus one in the bank-wide list for every plain memory (an import)."""
    facts = []
    items = state.get("items", [])
    plain = len(state["memories"]) - len(items)
    meta = state.get("meta", [])
    for index, text in enumerate(state["memories"][:plain]):
        m = meta[index] if index < len(meta) else {}
        facts.append(
            {
                "id": f"m{index}",
                "text": text,
                "fact_type": m.get("type", "world"),
                "date": m.get("date", f"2026-11-{1 + index % 28:02d}T10:00:00+00:00"),
                "entities": ", ".join(m.get("entities", [])),
                "tags": [],
                "proof_count": 2,
                "document_id": m.get("doc"),
            }
        )
    for index, item in enumerate(items):
        facts.append(
            {
                "id": f"i{index}",
                "text": item["content"],
                "fact_type": "experience",
                "date": item.get("timestamp") or "2026-11-23T10:00:00+00:00",
                "entities": "",
                "tags": item.get("tags") or [],
                "proof_count": 1,
                "document_id": item.get("document_id"),
            }
        )
    # what a person changed (PATCH): new fields per id, and the ids taken out (invalidated)
    edits = state.get("edits", {})
    invalid = set(state.get("invalid", []))
    facts = [{**f, **edits.get(f["id"], {})} for f in facts if f["id"] not in invalid]
    return facts[::-1]


def fact_of(state: dict, memory_id: str, *, archived: bool = False) -> dict | None:
    """One world or experience fact, as GET/PATCH /memories/{id} see it. Observations are not
    found, like in Hindsight; an invalidated fact is, with its state, when ``archived``."""
    for fact in listed(state):
        if fact["id"] == memory_id and fact["fact_type"] != "observation":
            return {**fact, "type": fact["fact_type"], "state": "valid"}
    if archived and memory_id in state.get("invalid", []):
        gone = {"id": memory_id, "text": "", "type": "world", "tags": [], "entities": ""}
        return {**gone, "state": "invalidated"}
    return None


def page_of(facts: list[dict], query: dict) -> dict:
    """Filter and page the way Hindsight does, with tags_match=all_strict for tags."""
    if query.get("type"):
        facts = [f for f in facts if f.get("fact_type") == query["type"][0]]
    if query.get("q"):
        facts = [f for f in facts if query["q"][0].lower() in str(f.get("text", "")).lower()]
    for tag in query.get("tags", []):
        facts = [f for f in facts if tag in (f.get("tags") or [])]
    limit = int(query.get("limit", ["100"])[0])
    offset = int(query.get("offset", ["0"])[0])
    return {"items": facts[offset : offset + limit], "total": len(facts), "limit": limit}


def graph_of(facts: list[dict], query: dict) -> dict:
    """Cytoscape-style nodes and edges, sparse like a real bank: within an entity, each memory
    links to the entity's hub or to the one before it; a second entity links across to that
    entity's hub, and neighbours in one document are linked in time."""
    query = {**query, "limit": query.get("limit", ["1000"]), "offset": ["0"]}
    if query["limit"][0] == "all":
        query["limit"] = ["100000"]
    page = page_of(facts, query)
    items = page["items"]
    ids = {f["id"] for f in items}
    nodes = [
        {"data": {"id": f["id"], "label": f["text"][:30], "text": f["text"], "date": f["date"]}}
        for f in items
    ]
    edges = []
    hub: dict[str, list[str]] = {}
    for n, f in enumerate(items):
        names = [e for e in str(f.get("entities") or "").split(", ") if e]
        for k, name in enumerate(names):
            members = hub.setdefault(name, [])
            if members:
                # a random earlier memory of the same entity: fuzzy clusters, not stars
                picks = [
                    members[(n * 7919 + j * 104729) % len(members)] for j in range(1 if k else 2)
                ]
                for target in dict.fromkeys(picks):
                    edges.append(
                        {
                            "data": {
                                "source": f["id"],
                                "target": target,
                                "linkType": "entity",
                                "weight": 1.0,
                            }
                        }
                    )
            members.append(f["id"])
    for i in range(len(items) - 1):
        a, b = items[i], items[i + 1]
        if a.get("document_id") and a.get("document_id") == b.get("document_id") and i % 4 == 0:
            edges.append(
                {
                    "data": {
                        "source": a["id"],
                        "target": b["id"],
                        "linkType": "temporal",
                        "weight": 0.9,
                    }
                }
            )
    edges = [e for e in edges if e["data"]["source"] in ids and e["data"]["target"] in ids]
    return {
        "nodes": nodes,
        "edges": edges,
        "table_rows": [{**f, "mentioned_at": f["date"]} for f in items],
        "total_units": page["total"],
        "limit": page["limit"],
    }


def timeseries_of(facts: list[dict], query: dict) -> dict:
    """Memories per day over the last days, by type, padded the way Hindsight pads them. The
    fake knows days only: every period is bucketed by day, ending on the newest memory."""
    period = query.get("period", ["7d"])[0]
    days = {"1h": 1, "12h": 1, "1d": 1, "7d": 7, "30d": 30, "90d": 90}.get(period, 7)
    newest = max((f["date"][:10] for f in facts), default="2026-11-23")
    end = date.fromisoformat(newest)
    buckets = []
    for back in range(days - 1, -1, -1):
        day = (end - timedelta(days=back)).isoformat()
        bucket = {"time": f"{day}T00:00:00+00:00", "world": 0, "experience": 0, "observation": 0}
        for fact in facts:
            if fact["date"][:10] == day:
                bucket[fact["fact_type"]] += 1
        buckets.append(bucket)
    return {
        "bank_id": "gary",
        "period": period,
        "trunc": "day",
        "time_field": query.get("time_field", ["created_at"])[0],
        "buckets": buckets,
    }


def documents_of(facts: list[dict], query: dict) -> dict:
    """One document per document id the saved items carry, last changed first."""
    documents: dict[str, dict] = {}
    for fact in reversed(facts):  # oldest first, so the last change wins
        key = fact.get("document_id")
        if not key:
            continue
        document = documents.setdefault(
            key,
            {
                "id": key,
                "created_at": fact["date"],
                "tags": fact.get("tags") or [],
                "memory_unit_count": 0,
                "retain_params": {"context": "a Gary session"},
            },
        )
        document["updated_at"] = fact["date"]
        document["memory_unit_count"] += 1
    items = sorted(documents.values(), key=lambda d: d["updated_at"], reverse=True)
    limit = int(query.get("limit", ["100"])[0])
    return {"items": items[:limit], "total": len(items), "limit": limit, "offset": 0}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def _send(self, status: int, data: object) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> bytes:
        return self.rfile.read(int(self.headers.get("content-length") or 0))

    def do_GET(self) -> None:
        global last_request
        state = load()
        path = self.path.split("?")[0]
        if path == "/health":  # a health check is not use, so it does not keep the server up
            self._send(200, {"status": "healthy"})
            return
        last_request = time.monotonic()
        if path.endswith("/stats/memories-timeseries"):
            self._send(200, timeseries_of(listed(state), parse_qs(self.path.partition("?")[2])))
        elif path.endswith("/documents"):
            self._send(200, documents_of(listed(state), parse_qs(self.path.partition("?")[2])))
        elif path.endswith("/stats"):
            facts = listed(state)
            kinds: dict[str, int] = {}
            for fact in facts:
                kinds[fact["fact_type"]] = kinds.get(fact["fact_type"], 0) + 1
            self._send(
                200,
                {
                    "bank_id": path.split("/")[4],
                    "total_nodes": len(state["memories"]),
                    "nodes_by_fact_type": kinds,
                    "total_documents": len({f.get("document_id") for f in facts}),
                    "total_links": len(graph_of(facts, {"limit": ["all"]})["edges"]),
                    "links_by_link_type": {"semantic": 6, "temporal": 3, "entity": 2},
                    "pending_consolidation": state.get("pending", 0),
                },
            )
        elif path.endswith("/memories/list"):
            self._send(200, page_of(listed(state), parse_qs(self.path.partition("?")[2])))
        elif path.endswith("/graph"):
            self._send(200, graph_of(listed(state), parse_qs(self.path.partition("?")[2])))
        elif path.endswith("/entities"):
            query = parse_qs(self.path.partition("?")[2])
            from collections import Counter

            counts = Counter(e for m in state.get("meta", []) for e in m.get("entities", []))
            names = [n for n, _ in counts.most_common()]
            entities = [
                {
                    "id": f"e{index}",
                    "canonical_name": name,
                    "mention_count": counts[name],
                    "first_seen": "2026-11-01T10:00:00+00:00",
                    "last_seen": "2026-11-20T10:00:00+00:00",
                }
                for index, name in enumerate(names)
            ]
            self._send(200, page_of(entities, query))
        elif "/operations/" in path:
            operation = state["operations"].get(path.rsplit("/", 1)[1])
            if operation and operation.get("done_at") is not None:
                done = time.time() >= operation["done_at"]
                operation = {**operation, "status": "completed" if done else "processing"}
            self._send(200 if operation else 404, operation or {"detail": "not found"})
        elif "/memories/" in path:
            fact = fact_of(state, path.rsplit("/", 1)[1], archived=True)
            entities = fact and [e for e in str(fact["entities"]).split(", ") if e]
            self._send(200 if fact else 404, {**fact, "entities": entities} if fact else {})
        elif path == "/debug":
            self._send(200, state)
        else:
            self._send(404, {"detail": "not found"})

    def do_PATCH(self) -> None:
        global last_request
        last_request = time.monotonic()
        path = self.path.split("?")[0]
        memory_id = path.rsplit("/", 1)[1]
        body = json.loads(self._body() or b"{}")
        bank = path.split("/")[4] if len(path.split("/")) > 4 else ""
        archived = memory_id in load().get("invalid", [])
        if archived and body.get("state") == "valid" and "/memories/" in path:
            # revert an invalidated fact, like the engine does from its archive

            def revert(current: dict) -> None:
                current.setdefault("patches", []).append({"id": memory_id, **body})
                current.setdefault("banks", []).append(bank)
                current["invalid"] = [i for i in current.get("invalid", []) if i != memory_id]

            self._send(200, fact_of(update(revert), memory_id, archived=True))
            return
        if "/memories/" not in path or fact_of(load(), memory_id) is None:
            self._send(404, {"detail": f"Memory unit '{memory_id}' not found"})
            return
        if body.get("fact_type") not in (None, "world", "experience"):
            self._send(400, {"detail": "fact_type must be world or experience"})
            return

        def change(current: dict) -> None:
            current.setdefault("patches", []).append({"id": memory_id, **body})
            current.setdefault("banks", []).append(bank)  # which bank each change went to
            if body.get("state") == "invalidated":
                current.setdefault("invalid", []).append(memory_id)
                return
            mine = current.setdefault("edits", {}).setdefault(memory_id, {})
            for key in ("text", "context", "fact_type"):
                if key in body:
                    mine[key] = body[key]
            if "entities" in body:
                mine["entities"] = ", ".join(body["entities"])

        current = update(change)
        fact = fact_of(current, memory_id, archived=True)
        self._send(200, fact)

    def do_POST(self) -> None:
        global last_request
        last_request = time.monotonic()
        state = load()
        path, _, query = self.path.partition("?")
        raw = self._body()
        if path.endswith("/memories"):
            items = json.loads(raw)["items"]
            operation = f"retain-{time.monotonic_ns()}"
            extract = float(os.environ.get("FAKE_HINDSIGHT_EXTRACT", "0"))

            def add(current: dict) -> None:
                current["memories"] += [item["content"] for item in items]
                current.setdefault("items", []).extend(items)
                current["operations"][operation] = {
                    "operation_id": operation,
                    "status": "pending",
                    "done_at": time.time() + extract,
                }

            update(add)
            self._send(
                200,
                {
                    "success": True,
                    "bank_id": "x",
                    "items_count": len(items),
                    "async": True,
                    "operation_id": operation,
                },
            )
        elif path.endswith("/memories/recall"):
            request = json.loads(raw)
            delay = float(os.environ.get("FAKE_HINDSIGHT_DELAY", "0"))
            if "treg" in request["query"]:
                delay = max(delay, 2.0)
            time.sleep(delay)
            stop = {
                "what",
                "about",
                "decide",
                "decided",
                "with",
                "that",
                "this",
                "find",
                "from",
                "again",
                "it's",
                "simple",
                "make",
                "shows",
                "page",
            }
            words = [w.lower().strip("?.,!") for w in request["query"].split() if len(w) > 3]
            words = [w for w in words if w not in stop]
            # the same ids the list gives: m<n> for plain memories, i<n> for saved items
            plain = len(state["memories"]) - len(state.get("items", []))
            ids = [f"m{i}" if i < plain else f"i{i - plain}" for i in range(len(state["memories"]))]
            meta = state.get("meta", [])
            hits = [
                (ids[i], m)
                for i, m in enumerate(state["memories"])
                if any(w in m.lower() for w in words)
                and not (i < len(meta) and meta[i].get("tail"))
            ][:12]
            self._send(
                200,
                {
                    "results": [
                        {
                            "id": memory_id,
                            "text": text,
                            "type": "world",
                            "mentioned_at": "2026-11-01T10:00:00Z",
                        }
                        for memory_id, text in hits
                    ]
                },
            )
        elif path.endswith("/reflect"):
            self._send(200, {"text": f"Basert på {len(state['memories'])} minner."})
        elif path.endswith("/document-transfer"):
            # The archive is not unpacked; each line of its text counts as one memory.
            text = raw.decode("utf-8", "replace")
            lines = [ln[5:] for ln in text.splitlines() if ln.startswith("fact:")]

            def bring_in(current: dict) -> None:
                current["memories"] += lines
                current["operations"]["op-1"] = {
                    "operation_id": "op-1",
                    "status": "failed" if "ødelagt" in text else "completed",
                    "error_message": "bad archive" if "ødelagt" in text else None,
                    "on_conflict": query,
                }

            update(bring_in)
            self._send(202, {"operation_id": "op-1", "status": "pending"})
        else:
            self._send(404, {"detail": "not found"})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--daemon", action="store_true")
    parser.add_argument("--idle-timeout", type=int, default=0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8888)
    args = parser.parse_args()

    def started(current: dict) -> None:
        current["starts"] += 1
        current["env"] = {k: v for k, v in os.environ.items() if k.startswith("GARY_MEMORY_")}
        current["args"] = vars(args)

    update(started)
    time.sleep(float(os.environ.get("FAKE_HINDSIGHT_BOOT", "0")))  # "loading the models"

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    while not args.idle_timeout or time.monotonic() - last_request < args.idle_timeout:
        time.sleep(0.1)
    server.shutdown()


if __name__ == "__main__":
    main()
