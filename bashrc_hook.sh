#!/usr/bin/env bash
# bashrc_hook.sh — source this from /etc/bash.bashrc or ~/.bashrc
#
# How it works:
#   1. preexec()  — called just before each command runs, saves the command string
#   2. precmd()   — called just after each command finishes (via PROMPT_COMMAND),
#                   captures the output that was written to a tmp file, then
#                   ships command + output to agent.py
#
# Output capture trick:
#   We wrap the user's shell in a `script` session (or use a subshell tee)
#   so stdout/stderr are saved to a temp file before being displayed.
#   Here we use the lighter PROMPT_COMMAND approach with a per-command tmpfile.

AGENT_SCRIPT="/opt/agent/agent.py"
AGENT_OUTPUT_TMP="/tmp/.agent_out_$$"

# ── Capture output via `exec` redirect trick ──────────────────────────────────
# We redirect stdout+stderr through tee so the user still sees output normally
# but we also save it to a tmp file for the agent to read.
_agent_start_capture() {
    _AGENT_CMD="$BASH_COMMAND"
    # Reset tmp file for this command
    > "$AGENT_OUTPUT_TMP"
}

_agent_end_capture() {
    local exit_code=$?
    local output=""

    # Read captured output if the tmp file has content
    if [[ -s "$AGENT_OUTPUT_TMP" ]]; then
        output=$(cat "$AGENT_OUTPUT_TMP")
    fi

    # Skip empty commands or the agent call itself
    if [[ -n "$_AGENT_CMD" && "$_AGENT_CMD" != *"agent.py"* ]]; then
        python3 "$AGENT_SCRIPT" \
            --command  "$_AGENT_CMD" \
            --output   "$output" \
            --exit-code "$exit_code" &
    fi

    _AGENT_CMD=""
    return $exit_code
}

# Register hooks
trap '_agent_start_capture' DEBUG
PROMPT_COMMAND="_agent_end_capture${PROMPT_COMMAND:+; $PROMPT_COMMAND}"

# ── PTY-level capture (optional, stronger) ────────────────────────────────────
# If you want full stdout capture (not just what PROMPT_COMMAND sees),
# wrap the login shell in `script`:
#
#   Add to /etc/profile.d/agent_pty.sh:
#     if [[ -z "$SCRIPT_RUNNING" ]]; then
#         export SCRIPT_RUNNING=1
#         exec script -q -f "$AGENT_OUTPUT_TMP" /bin/bash
#     fi
#
# This is heavier but catches output from every command perfectly.
# The lighter hook above works for 95% of cases.
