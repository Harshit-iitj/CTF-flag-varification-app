# CTF Learning Platform

TryHackMe-style command validation platform with a real Ubuntu VM.

## Repo structure

```
agent/
  agent.py          # Runs inside the VM — sends events to backend
  bashrc_hook.sh    # Sourced in .bashrc to capture commands + output

backend/
  server.py         # FastAPI server on the HOST — validates events
  requirements.txt

rooms/
  linux_fundamentals.json   # Task definitions for the first room
```

---

## Setup

### 1. Host machine — start the backend

```bash
cd backend
pip install -r requirements.txt
python3 server.py --room ../rooms/linux_fundamentals.json
```

Backend listens on `0.0.0.0:8000`.

---

### 2. Ubuntu VM — install the agent

```bash
sudo mkdir -p /opt/agent
sudo cp agent/agent.py     /opt/agent/agent.py
sudo cp agent/bashrc_hook.sh /opt/agent/bashrc_hook.sh
sudo chmod +x /opt/agent/agent.py
```

Find your host machine's IP on the VM's host-only network (usually `192.168.56.1`):

```bash
ip route show default
```

Add to `/etc/bash.bashrc` (system-wide) or `~/.bashrc` (per user):

```bash
export AGENT_BACKEND="http://192.168.56.1:8000"
export AGENT_SESSION="player1"
export AGENT_SECRET="changeme"
source /opt/agent/bashrc_hook.sh
```

Reload: `source ~/.bashrc`

---

### 3. VirtualBox networking

The VM needs to reach the host on port 8000.  
Use a **Host-Only Adapter** (VirtualBox → Settings → Network → Adapter 2 → Host-Only).

---

## API reference

| Endpoint | Method | Description |
|---|---|---|
| `/event` | POST | Agent posts command events here |
| `/tasks` | GET | Returns task list (no answers) |
| `/progress/{session_id}` | GET | Returns completion state for a session |
| `/ws/{session_id}` | WS | Live push — task completions appear instantly |

---

## Adding a new room

Create a new JSON file in `rooms/` following the same schema:

```json
{
  "name": "Room Name",
  "description": "...",
  "tasks": [
    {
      "id": "task_01",
      "name": "Short title",
      "question": "What the user needs to do",
      "hint": "Optional nudge",
      "command_pattern": "<regex matched against the command>",
      "output_pattern":  "<regex matched against stdout>",
      "points": 10
    }
  ]
}
```

Then restart the server with `--room rooms/your_new_room.json`.

---

## Changing the secret key

Set the same value in two places:

- `agent.py` → `SECRET_KEY`
- `server.py` → `SECRET_KEY`

Or use environment variables:
```bash
export AGENT_SECRET="your_secret_here"
```
