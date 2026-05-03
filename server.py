#!/usr/bin/env python3
"""
Validation backend — runs on the HOST machine (not inside the VM).

Receives command events from the VM agent, checks them against
the active room's task definitions, and tracks per-session progress.

Start:
  pip install -r requirements.txt
  python3 server.py --room ../rooms/linux_fundamentals.json

Then open http://localhost:8000/progress/<session_id> to see progress,
or connect the frontend to ws://localhost:8000/ws/<session_id>.
"""

import re
import json
import time
import hashlib
import argparse
import uvicorn

from pathlib import Path
from typing import Dict, List, Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ── Config ────────────────────────────────────────────────────────────────────
SECRET_KEY = "changeme"   # must match agent.py
# ──────────────────────────────────────────────────────────────────────────────

app = FastAPI(title="CTF Validation Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── In-memory state ───────────────────────────────────────────────────────────
room_tasks: List[Dict]  = []       # loaded from JSON at startup
sessions:   Dict[str, Dict] = {}  # session_id -> { completed: set, history: [] }
websockets: Dict[str, List[WebSocket]] = {}   # session_id -> [ws, ...]
# ──────────────────────────────────────────────────────────────────────────────


# ── Models ────────────────────────────────────────────────────────────────────
class CommandEvent(BaseModel):
    session_id: str
    timestamp:  float
    command:    str
    output:     str
    exit_code:  int
    cheat:      bool
    sig:        str = ""
# ──────────────────────────────────────────────────────────────────────────────


def verify_sig(event: CommandEvent) -> bool:
    """Re-compute signature to verify the event came from a legit agent."""
    # Build the same body the agent signed (sig field excluded)
    body = json.dumps({
        "session_id": event.session_id,
        "timestamp":  event.timestamp,
        "command":    event.command,
        "output":     event.output,
        "exit_code":  event.exit_code,
        "cheat":      event.cheat,
    })
    expected = hashlib.sha256((SECRET_KEY + body).encode()).hexdigest()[:16]
    return event.sig == expected


def get_session(session_id: str) -> Dict:
    if session_id not in sessions:
        sessions[session_id] = {
            "completed": set(),
            "history":   [],
            "start_time": time.time(),
        }
    return sessions[session_id]


def check_tasks(event: CommandEvent) -> Dict[str, Any]:
    """
    Check the incoming event against every task in the room.
    Returns info about which task (if any) was just completed.
    """
    session = get_session(event.session_id)
    result  = {"task_completed": False, "task_name": None, "task_id": None}

    if event.cheat:
        return result

    for task in room_tasks:
        task_id = task["id"]
        if task_id in session["completed"]:
            continue  # already done

        cmd_match = re.search(task["command_pattern"], event.command, re.IGNORECASE)
        if not cmd_match:
            continue

        out_match = re.search(task["output_pattern"], event.output, re.IGNORECASE)
        if not out_match:
            continue

        # Both command and output match — task complete!
        session["completed"].add(task_id)
        result = {
            "task_completed": True,
            "task_name":      task["name"],
            "task_id":        task_id,
            "points":         task.get("points", 10),
        }
        break

    # Always store in history (useful for debugging)
    session["history"].append({
        "ts":       event.timestamp,
        "command":  event.command,
        "output":   event.output[:200],   # truncate
        "cheat":    event.cheat,
        "result":   result,
    })

    return result


async def broadcast(session_id: str, message: dict) -> None:
    """Push a message to all WebSocket clients for this session."""
    for ws in websockets.get(session_id, []):
        try:
            await ws.send_json(message)
        except Exception:
            pass


# ── Routes ────────────────────────────────────────────────────────────────────

@app.post("/event")
async def receive_event(event: CommandEvent):
    # Signature check
    if not verify_sig(event):
        raise HTTPException(status_code=403, detail="Bad signature")

    result = check_tasks(event)

    # Push live update to frontend
    if result["task_completed"]:
        await broadcast(event.session_id, {
            "type":      "task_complete",
            "task_id":   result["task_id"],
            "task_name": result["task_name"],
            "points":    result.get("points", 10),
        })

    return result


@app.get("/progress/{session_id}")
def get_progress(session_id: str):
    session = get_session(session_id)
    completed_ids = session["completed"]
    elapsed = int(time.time() - session["start_time"])

    tasks_out = []
    for task in room_tasks:
        tasks_out.append({
            "id":        task["id"],
            "name":      task["name"],
            "question":  task["question"],
            "points":    task.get("points", 10),
            "completed": task["id"] in completed_ids,
            "hint":      task.get("hint", ""),
        })

    total_pts  = sum(t["points"] for t in room_tasks if t["id"] in completed_ids)
    max_pts    = sum(t.get("points", 10) for t in room_tasks)

    return {
        "session_id":    session_id,
        "elapsed_secs":  elapsed,
        "total_points":  total_pts,
        "max_points":    max_pts,
        "tasks":         tasks_out,
    }


@app.get("/tasks")
def list_tasks():
    """Return task questions/hints (no answers) for the frontend."""
    return [
        {
            "id":       t["id"],
            "name":     t["name"],
            "question": t["question"],
            "points":   t.get("points", 10),
            "hint":     t.get("hint", ""),
        }
        for t in room_tasks
    ]


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(ws: WebSocket, session_id: str):
    await ws.accept()
    websockets.setdefault(session_id, []).append(ws)
    try:
        while True:
            await ws.receive_text()   # keep alive
    except WebSocketDisconnect:
        websockets[session_id].remove(ws)


# ── Startup ───────────────────────────────────────────────────────────────────

def load_room(path: str) -> None:
    global room_tasks
    data = json.loads(Path(path).read_text())
    room_tasks = data["tasks"]
    print(f"[+] Loaded room '{data['name']}' with {len(room_tasks)} tasks")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--room", default="../rooms/linux_fundamentals.json")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    load_room(args.room)
    uvicorn.run(app, host=args.host, port=args.port)
