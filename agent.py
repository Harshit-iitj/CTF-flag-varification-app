#!/usr/bin/env python3
"""
VM Agent — runs inside the Ubuntu VM.
Hooks into bash via PROMPT_COMMAND to capture every command + its output,
then ships the event to the backend validation server.

Install:
  1. Copy this file to /opt/agent/agent.py on the VM
  2. Add to /etc/bash.bashrc (system-wide) or ~/.bashrc (per user):
       source /opt/agent/bashrc_hook.sh
  3. Set BACKEND_URL below to your host machine's IP, e.g. http://192.168.56.1:8000
"""

import os
import sys
import json
import time
import socket
import hashlib
import argparse
import requests

# ── Config ────────────────────────────────────────────────────────────────────
BACKEND_URL = os.environ.get("AGENT_BACKEND", "http://192.168.56.1:8000")
SESSION_ID  = os.environ.get("AGENT_SESSION",  socket.gethostname())
SECRET_KEY  = os.environ.get("AGENT_SECRET",   "changeme")   # shared with backend
# ──────────────────────────────────────────────────────────────────────────────


def sign(payload: str) -> str:
    """Simple HMAC-lite so only legit VMs can post events."""
    return hashlib.sha256((SECRET_KEY + payload).encode()).hexdigest()[:16]


def is_cheat(command: str, output: str) -> bool:
    """
    Detect common bypasses where a user fakes output instead of
    actually running the right command.

    Examples caught:
      echo "flag{...}"
      printf "flag{...}"
      cat <<EOF ... EOF   (heredoc)
      python3 -c "print(...)"
    """
    cmd = command.strip().lower()

    # Direct echo/printf of a suspicious string
    if cmd.startswith(("echo ", "printf ")):
        return True

    # Heredoc trick
    if "<<" in cmd:
        return True

    # Inline interpreter printing
    for interp in ("python3 -c", "python -c", "perl -e", "ruby -e", "node -e"):
        if interp in cmd:
            return True

    return False


def send_event(command: str, output: str, exit_code: int) -> None:
    """POST a command event to the backend."""
    cheat = is_cheat(command, output)

    payload = {
        "session_id": SESSION_ID,
        "timestamp":  time.time(),
        "command":    command.strip(),
        "output":     output.strip(),
        "exit_code":  exit_code,
        "cheat":      cheat,
    }

    body = json.dumps(payload)
    payload["sig"] = sign(body)

    try:
        r = requests.post(
            f"{BACKEND_URL}/event",
            json=payload,
            timeout=3,
        )
        # Optionally print validation result so user sees ✓ / ✗ in terminal
        if r.ok:
            result = r.json()
            if result.get("task_completed"):
                print(f"\n\033[32m[+] Task completed: {result['task_name']}\033[0m")
            elif cheat:
                print(f"\n\033[31m[-] Nice try. Run the actual command.\033[0m")
    except requests.exceptions.ConnectionError:
        pass   # backend unreachable — don't block the user's shell


# ── Entry point (called by the bash hook) ─────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--command",   required=True)
    parser.add_argument("--output",    default="")
    parser.add_argument("--exit-code", type=int, default=0)
    args = parser.parse_args()

    send_event(args.command, args.output, args.exit_code)
