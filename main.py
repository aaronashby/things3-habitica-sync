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

state = json.loads(STATE.read_text()) if STATE.exists() else {}

def save():
    STATE.write_text(json.dumps(state))

# New Things tasks -> Habitica to-dos
for t in things.todos():  # incomplete by default
    if t["uuid"] not in state:
        items = checklist(t["uuid"])
        task = call("POST", "/tasks/user", {
            "type": "todo", "text": t["title"], "notes": t.get("notes", ""),
            "checklist": items,
        })
        state[t["uuid"]] = {"id": task["id"], "done": False, "checklist": items}
        save()

# Checklist changes in Things -> replace the Habitica checklist
for uuid, entry in state.items():
    if entry["done"]:
        continue
    items = checklist(uuid)
    if items != entry.get("checklist", []):
        call("PUT", f"/tasks/{entry['id']}", {"checklist": items})
        entry["checklist"] = items
        save()

# Completed in Things -> check off in Habitica
for uuid, entry in state.items():
    t = things.get(uuid)
    if t and t["status"] == "completed" and not entry["done"]:
        call("POST", f"/tasks/{entry['id']}/score/up")
        entry["done"] = True
        save()