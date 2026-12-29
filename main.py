import json, os, time
from dotenv import load_dotenv
from pathlib import Path
import requests, things

load_dotenv()

API = "https://habitica.com/api/v3"
USER = os.getenv("HABITICA_USER_ID")
HEADERS = {
    "x-api-user": USER,
    "x-api-key": os.getenv("HABITICA_API_TOKEN"),
    "x-client": f"{USER}-ThingsSync",
}
STATE = Path.home() / ".things-habitica.json"
# First word of a Things tag -> Habitica difficulty
DIFFICULTY = {"Trivial": 0.1, "Easy": 1, "Medium": 1.5, "Hard": 2}

def call(method, path, body=None):
    r = requests.request(method, API + path, headers=HEADERS, json=body, timeout=30)
    r.raise_for_status()
    time.sleep(2)  # stay under Habitica's rate limit
    return r.json()["data"]

def checklist(uuid):
    return [
        {"text": i["title"], "completed": i["status"] == "completed"}
        for i in things.checklist_items(uuid)
        if i["status"] != "canceled"
    ]

def difficulty(task):
    found = [
        DIFFICULTY[tag.split()[0]]
        for tag in task.get("tags", [])
        if tag.split()[0] in DIFFICULTY
    ]
    return max(found, default=1)  # no difficulty tag: Easy

def due_date(task):
    # Noon UTC keeps the date from shifting a day in your time zone
    deadline = task.get("deadline")
    return f"{deadline}T12:00:00Z" if deadline else ""

def notes_with_project(task):
    project = task.get("project_title")
    if not project and task.get("heading"):
        # Tasks under a heading get their project from the heading
        project = things.get(task["heading"]).get("project_title")
    parts = [task.get("notes", ""), f"Project: {project}" if project else ""]
    return "\n\n".join(p for p in parts if p)

def is_trashed(task):
    # A task is also in the Trash if its heading or project is
    if task.get("trashed"):
        return True
    parent = task.get("heading") or task.get("project")
    return bool(parent) and is_trashed(things.get(parent))

state = json.loads(STATE.read_text()) if STATE.exists() else {}

def save():
    STATE.write_text(json.dumps(state))

# New Things tasks -> Habitica to-dos
new_tasks = [t for t in things.todos() if t["uuid"] not in state]  # incomplete by default
print(f"Uploading {len(new_tasks)} new tasks...")
for n, t in enumerate(new_tasks, 1):
    print(f"  [{n}/{len(new_tasks)}] {t['title']}")
    items = checklist(t["uuid"])
    priority = difficulty(t)
    date = due_date(t)
    notes = notes_with_project(t)
    body = {
        "type": "todo", "text": t["title"], "notes": notes,
        "checklist": items, "priority": priority,
    }
    if date:
        body["date"] = date
    task = call("POST", "/tasks/user", body)
    state[t["uuid"]] = {
        "id": task["id"], "done": False,
        "checklist": items, "priority": priority, "date": date,
        "notes": notes, "text": t["title"],
    }
    save()

# Edits and cancellations in Things -> update or delete in Habitica
print(f"Checking {len(state)} synced tasks for changes...")
updated = completed = deleted = 0
for uuid, entry in list(state.items()):  # copy, since entries can be removed
    t = things.get(uuid)
    if not t or entry["done"]:
        continue
    # A task completed and then trashed still gets scored below
    trashed = t["status"] == "incomplete" and is_trashed(t)
    if t["status"] == "canceled" or trashed:
        print(f"  Deleting {'trashed' if trashed else 'canceled'} task {t['title']}")
        deleted += 1
        call("DELETE", f"/tasks/{entry['id']}")
        del state[uuid]  # if restored in Things, it is uploaded again
        save()
        continue
    changes = {}
    if t["title"] != entry.get("text"):
        changes["text"] = t["title"]
    items = checklist(uuid)
    if items != entry.get("checklist", []):
        changes["checklist"] = items
    priority = difficulty(t)
    if priority != entry.get("priority", 1):
        changes["priority"] = priority
    date = due_date(t)
    if date != entry.get("date", ""):
        changes["date"] = date  # "" clears a removed deadline
    notes = notes_with_project(t)
    if notes != entry.get("notes"):
        changes["notes"] = notes
    if changes:
        print(f"  Updating {t['title']} ({', '.join(changes)})")
        updated += 1
        call("PUT", f"/tasks/{entry['id']}", changes)
        entry.update(changes)
        save()

# Completed in Things -> check off in Habitica
for uuid, entry in state.items():
    t = things.get(uuid)
    if t and t["status"] == "completed" and not entry["done"]:
        print(f"  Completing {t['title']}")
        completed += 1
        call("POST", f"/tasks/{entry['id']}/score/up")
        entry["done"] = True
        save()

print(f"Done: {len(new_tasks)} added, {updated} updated, {completed} completed, {deleted} deleted.")