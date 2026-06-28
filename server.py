"""
Görev Planlayıcı — Flask API sunucusu
Veriler Railway'de environment variable olarak ya da yerel JSON'da tutulur.
"""

import json
import os
import uuid
from datetime import datetime, timedelta
from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder="web")
CORS(app)

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")


# ── persistence ──────────────────────────────
def load():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            d.setdefault("tasks", [])
            d.setdefault("notes", [])
            d.setdefault("notified", [])
            return d
    return {"tasks": [], "notes": [], "notified": []}


def save(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ── static web app ───────────────────────────
@app.route("/")
def index():
    return send_from_directory("web", "index.html")


@app.route("/<path:path>")
def static_files(path):
    return send_from_directory("web", path)


# ── tasks API ────────────────────────────────
@app.route("/api/tasks", methods=["GET"])
def get_tasks():
    data = load()
    return jsonify(data["tasks"])


@app.route("/api/tasks", methods=["POST"])
def create_task():
    data    = load()
    payload = request.get_json()
    task = {
        "id":         str(uuid.uuid4()),
        "title":      payload.get("title", "").strip(),
        "desc":       payload.get("desc", "").strip(),
        "priority":   payload.get("priority", "Orta"),
        "status":     payload.get("status", "Bekliyor"),
        "recurrence": payload.get("recurrence", "Yok"),
        "category":   payload.get("category", "").strip(),
        "due":        payload.get("due", ""),
        "notify":     payload.get("notify", True),
        "created":    datetime.now().strftime("%d.%m.%Y %H:%M"),
    }
    if not task["title"]:
        return jsonify({"error": "Başlık boş olamaz"}), 400
    data["tasks"].append(task)
    save(data)
    return jsonify(task), 201


@app.route("/api/tasks/<task_id>", methods=["PUT"])
def update_task(task_id):
    data    = load()
    payload = request.get_json()
    idx = next((i for i, t in enumerate(data["tasks"]) if t["id"] == task_id), None)
    if idx is None:
        return jsonify({"error": "Görev bulunamadı"}), 404

    old = data["tasks"][idx]
    updated = {**old, **payload, "id": task_id}
    data["tasks"][idx] = updated

    # recurrence spawn
    spawned = None
    if (old.get("status") != "Tamamlandı"
            and updated.get("status") == "Tamamlandı"
            and updated.get("recurrence", "Yok") != "Yok"):
        spawned = _spawn(updated)
        data["tasks"].insert(idx + 1, spawned)

    save(data)
    resp = {"task": updated}
    if spawned:
        resp["spawned"] = spawned
    return jsonify(resp)


@app.route("/api/tasks/<task_id>", methods=["DELETE"])
def delete_task(task_id):
    data = load()
    before = len(data["tasks"])
    data["tasks"] = [t for t in data["tasks"] if t["id"] != task_id]
    if len(data["tasks"]) == before:
        return jsonify({"error": "Görev bulunamadı"}), 404
    save(data)
    return jsonify({"ok": True})


@app.route("/api/tasks/reorder", methods=["POST"])
def reorder_tasks():
    data       = load()
    new_ids    = request.get_json()   # list of task ids in new order
    id_to_task = {t["id"]: t for t in data["tasks"]}
    reordered  = [id_to_task[i] for i in new_ids if i in id_to_task]
    # append any tasks not in the list (shouldn't happen normally)
    seen = set(new_ids)
    for t in data["tasks"]:
        if t["id"] not in seen:
            reordered.append(t)
    data["tasks"] = reordered
    save(data)
    return jsonify({"ok": True})


# ── notes API ────────────────────────────────
@app.route("/api/notes", methods=["GET"])
def get_notes():
    return jsonify(load()["notes"])


@app.route("/api/notes", methods=["POST"])
def create_note():
    data    = load()
    payload = request.get_json()
    note = {
        "id":      str(uuid.uuid4()),
        "title":   payload.get("title", "Yeni Not").strip() or "Yeni Not",
        "body":    payload.get("body", "").strip(),
        "updated": datetime.now().strftime("%d.%m.%Y %H:%M"),
    }
    data["notes"].insert(0, note)
    save(data)
    return jsonify(note), 201


@app.route("/api/notes/<note_id>", methods=["PUT"])
def update_note(note_id):
    data    = load()
    payload = request.get_json()
    idx = next((i for i, n in enumerate(data["notes"]) if n["id"] == note_id), None)
    if idx is None:
        return jsonify({"error": "Not bulunamadı"}), 404
    data["notes"][idx].update({
        "title":   payload.get("title", data["notes"][idx]["title"]),
        "body":    payload.get("body",  data["notes"][idx]["body"]),
        "updated": datetime.now().strftime("%d.%m.%Y %H:%M"),
    })
    save(data)
    return jsonify(data["notes"][idx])


@app.route("/api/notes/<note_id>", methods=["DELETE"])
def delete_note(note_id):
    data = load()
    before = len(data["notes"])
    data["notes"] = [n for n in data["notes"] if n["id"] != note_id]
    if len(data["notes"]) == before:
        return jsonify({"error": "Not bulunamadı"}), 404
    save(data)
    return jsonify({"ok": True})


# ── recurrence helper ────────────────────────
def _spawn(task):
    import calendar
    due_str    = task["due"]
    recurrence = task["recurrence"]
    d = datetime.strptime(due_str, "%d.%m.%Y").date()
    if recurrence == "Günlük":
        d += timedelta(days=1)
    elif recurrence == "Haftalık":
        d += timedelta(weeks=1)
    elif recurrence == "Aylık":
        month = d.month + 1
        year  = d.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        day   = min(d.day, calendar.monthrange(year, month)[1])
        d     = d.replace(year=year, month=month, day=day)
    new = dict(task)
    new["id"]      = str(uuid.uuid4())
    new["status"]  = "Bekliyor"
    new["due"]     = d.strftime("%d.%m.%Y")
    new["created"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    return new


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
