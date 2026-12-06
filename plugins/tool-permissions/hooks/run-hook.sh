#!/usr/bin/env bash
# PreToolUse runner for the tool-permissions hook.
#
# Runs the hook in a 2 GiB systemd scope when systemd-run is available,
# otherwise directly. If the hook crashes, is killed at the memory cap, or
# cannot even be started, this wrapper prints a diagnostic on stderr and emits
# a valid "ask" decision, so the tool call is escalated to the user instead of
# failing with no hook output at all.

set -euo pipefail

# $1 is a short, static description that is safe inside the JSON below.
emit_ask() {
  printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"The tool-permissions hook failed (%s). The tool call requires approval; see the hook stderr for diagnostics."}}\n' "$1"
  exit 0
}

if [[ -z ${CLAUDE_PLUGIN_ROOT:-} ]]; then
  printf '[tool-permissions] CLAUDE_PLUGIN_ROOT is not set; cannot locate the hook.\n' >&2
  emit_ask "runner setup error: CLAUDE_PLUGIN_ROOT is unset"
fi

OUTPUT=$(mktemp "${TMPDIR:-/tmp}/tool-permissions-hook.XXXXXX") || {
  printf '[tool-permissions] cannot create a temporary file for the hook output.\n' >&2
  emit_ask "runner setup error: cannot create a temporary file"
}
trap 'rm -f -- "$OUTPUT"' EXIT HUP INT TERM

hook_cmd=(uv run --project "$CLAUDE_PLUGIN_ROOT/hooks/tool-permissions" tool-permissions)
UNIT=""
MODE="directly, without a memory cap"
run_cmd=()
if command -v systemd-run >/dev/null 2>&1; then
  UNIT="tool-permissions-hook-$$-${EPOCHSECONDS:-$(date +%s)}"
  MODE="in a 2 GiB systemd scope ($UNIT.scope)"
  run_cmd=(
    systemd-run --user --scope --quiet --unit="$UNIT"
    --property=MemoryMax=2147483648 --property=MemorySwapMax=0 --
  )
fi

"${run_cmd[@]}" "${hook_cmd[@]}" >"$OUTPUT"
STATUS=$?

if ((STATUS == 0)); then
  # Stream the decision through; do not buffer it in the wrapper.
  cat -- "$OUTPUT"
  exit 0
fi

printf '[tool-permissions] Hook failed with exit status %s, running %s.\n' \
  "$STATUS" "$MODE" >&2
RESULT=""
if [[ -n $UNIT ]] && command -v systemctl >/dev/null 2>&1; then
  RESULT=$(systemctl --user show --property=Result --value "$UNIT.scope" 2>/dev/null || true)
  systemctl --user reset-failed "$UNIT.scope" >/dev/null 2>&1 || true
  # systemd Result values are a fixed enum; keep only the known-safe tokens so
  # the value cannot break the JSON emitted below.
  case $RESULT in
  oom-kill | signal | timeout | exit-code | core-dump | failed) ;;
  *) RESULT="" ;;
  esac
  if [[ -n $RESULT ]]; then
    printf '[tool-permissions] Scope result: %s.\n' "$RESULT" >&2
  fi
fi
case $STATUS in
137)
  printf '[tool-permissions] Status 137 is SIGKILL: the hook hit the 2 GiB MemoryMax cap or the kernel OOM killer.\n' >&2
  ;;
126 | 127)
  printf '[tool-permissions] Status %s means the hook could not be executed; check that uv is on PATH and the plugin project is synced.\n' "$STATUS" >&2
  ;;
esac
printf '[tool-permissions] Reproduce with the blocked tool input on stdin:\n' >&2
printf '  uv run --project "%s/hooks/tool-permissions" tool-permissions\n' "$CLAUDE_PLUGIN_ROOT" >&2
printf '[tool-permissions] Failing closed: the tool call is escalated to the user (ask).\n' >&2

if [[ -n $RESULT ]]; then
  emit_ask "exit status $STATUS, scope result $RESULT"
fi
emit_ask "exit status $STATUS"
