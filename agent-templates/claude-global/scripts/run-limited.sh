#!/bin/sh
set -eu

# Reserve that must stay free for the rest of the system: 2 GiB = 2 * 1024^3.
# The default cap is MemAvailable minus this reserve. It lives in a cgroup, so
# the kernel kills the whole process tree when the cap is exceeded instead of
# letting the machine run out of RAM and thrash.
MEMORY_RESERVE_BYTES=2147483648

usage() {
  cat <<'EOF'
Usage: run-limited.sh [--max-memory <bytes>] <command> [args...]

Run <command> in a cgroup capped at MemAvailable minus a 2 GiB reserve, with
swap disabled. If the process tree exceeds the cap, the kernel kills it and
this runner reports the failure and exits with status 137.

Options:
  --max-memory <bytes>  Lower cap for this run. A value above the default
                        (MemAvailable minus 2 GiB) is ignored.
  -h, --help            Show this help.

Run several instances in parallel? Split the budget and pass each process its
share via --max-memory.

Examples:
  run-limited.sh python3 script.py
  run-limited.sh node script.js
  run-limited.sh awk -f script.awk input.txt
  run-limited.sh --max-memory 1073741824 ./script.sh
EOF
}

# Format a byte count as a human-readable GiB figure, e.g. "8.50 GiB".
gib() {
  awk -v bytes="$1" 'BEGIN { printf "%.2f GiB", bytes / 1073741824 }'
}

MAX_MEMORY_SET=0
MAX_MEMORY_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
  -h | --help)
    usage
    exit 0
    ;;
  --max-memory)
    if [ $# -lt 2 ]; then
      printf 'Error: --max-memory requires a byte count.\n' >&2
      exit 2
    fi
    MAX_MEMORY_SET=1
    MAX_MEMORY_ARG="$2"
    shift 2
    ;;
  --max-memory=*)
    MAX_MEMORY_SET=1
    MAX_MEMORY_ARG="${1#--max-memory=}"
    shift
    ;;
  --)
    shift
    break
    ;;
  "")
    usage >&2
    exit 2
    ;;
  -*)
    printf 'Error: unknown option: %s\n' "$1" >&2
    usage >&2
    exit 2
    ;;
  *)
    break
    ;;
  esac
done
if [ $# -eq 0 ]; then
  usage >&2
  exit 2
fi

# 1. Default cap = available RAM minus the 2 GiB reserve, so the machine keeps
#    at least 2 GiB free even while the command is at its peak.
MEMORY_AVAILABLE_BYTES="$(awk '/^MemAvailable:/ { print $2 * 1024; exit }' /proc/meminfo)"
case "$MEMORY_AVAILABLE_BYTES" in
"" | *[!0-9]*)
  printf 'Error: cannot read available RAM from /proc/meminfo.\n' >&2
  exit 1
  ;;
esac
if [ "$MEMORY_AVAILABLE_BYTES" -le "$MEMORY_RESERVE_BYTES" ]; then
  printf 'Error: available RAM is not above the 2 GiB reserve.\n' >&2
  exit 1
fi
MEMORY_LIMIT_BYTES=$((MEMORY_AVAILABLE_BYTES - MEMORY_RESERVE_BYTES))
MEMORY_LIMIT_DEFAULT_BYTES="$MEMORY_LIMIT_BYTES"
LIMIT_DETAIL="available RAM at start minus the 2 GiB reserve"

# 2. Optional --max-memory: use it only when it is a positive integer below
#    the default. A larger value is ignored, so the flag can never raise the
#    cap above the safety limit.
if [ "$MAX_MEMORY_SET" = "1" ]; then
  case "$MAX_MEMORY_ARG" in
  "" | *[!0-9]*)
    printf 'Error: --max-memory requires a positive integer number of bytes.\n' >&2
    exit 2
    ;;
  esac
  # Strip leading zeros; this also turns all-zero input into "".
  while [ "${MAX_MEMORY_ARG#0}" != "$MAX_MEMORY_ARG" ]; do
    MAX_MEMORY_ARG="${MAX_MEMORY_ARG#0}"
  done
  if [ -z "$MAX_MEMORY_ARG" ]; then
    printf 'Error: --max-memory requires a positive integer number of bytes.\n' >&2
    exit 2
  fi
  # A value with more digits than the default is certainly above it; checking
  # the length first keeps the integer comparison below from overflowing on an
  # absurdly large input.
  if [ "${#MAX_MEMORY_ARG}" -gt "${#MEMORY_LIMIT_DEFAULT_BYTES}" ] ||
    [ "$MAX_MEMORY_ARG" -gt "$MEMORY_LIMIT_DEFAULT_BYTES" ]; then
    printf 'Warning: --max-memory %s exceeds the allowed maximum of %s (available RAM minus 2 GiB); using the default limit.\n' \
      "$MAX_MEMORY_ARG" "$(gib "$MEMORY_LIMIT_DEFAULT_BYTES")" >&2
  else
    MEMORY_LIMIT_BYTES="$MAX_MEMORY_ARG"
    LIMIT_DETAIL="--max-memory"
  fi
fi
MEMORY_LIMIT_LABEL="$(gib "$MEMORY_LIMIT_BYTES")"

# 3. Unique unit name per invocation. date +%s%N avoids a collision with a
#    stale failed scope from an earlier run that reused this PID.
UNIT="run-limited-$$-$(date +%s%N)"

# 4. Fail closed: prove that the user manager can enforce the cap before
#    running the real command. Without a user manager or the cgroup memory
#    controller the command would run unlimited, which defeats the purpose.
if ! systemd-run --user --scope --quiet --unit="$UNIT-probe" \
  --property=MemoryMax="$MEMORY_LIMIT_BYTES" \
  --property=MemorySwapMax=0 -- /bin/true; then
  systemctl --user reset-failed "$UNIT-probe.scope" >/dev/null 2>&1 || true
  printf 'Error: cannot enforce the %s memory limit: systemd user manager or cgroup memory controller is unavailable.\n' "$MEMORY_LIMIT_LABEL" >&2
  exit 1
fi

# 5. Run the command inside a transient scope with the cap applied. --scope
#    keeps cwd, stdin/stdout/stderr, environment and terminal, so the command
#    behaves exactly as it would without the runner.
STATUS=0
systemd-run --user --scope --quiet --unit="$UNIT" \
  --property=MemoryMax="$MEMORY_LIMIT_BYTES" \
  --property=MemorySwapMax=0 \
  -- "$@" || STATUS=$?

if [ "$STATUS" -eq 0 ]; then
  exit 0
fi

# 6. Distinguish an OOM kill from a normal failure. systemd keeps a failed
#    scope unit around, so the result is still queryable after the command
#    exited; a plain non-zero exit unloads the unit and yields an empty result.
RESULT="$(systemctl --user show "$UNIT.scope" -p Result --value 2>/dev/null || true)"

# A real OOM always lands here as Result=oom-kill: systemd's scope teardown
# kills any surviving children, so the scope never lingers "active" with an
# exit-137-but-no-result state.
if [ "$RESULT" = "oom-kill" ]; then
  printf 'Error: command exceeded the %s memory limit (%s) and was killed by the kernel.\n' "$MEMORY_LIMIT_LABEL" "$LIMIT_DETAIL" >&2
  printf '  Command:' >&2
  for arg in "$@"; do
    printf ' %s' "$arg" >&2
  done
  printf '\n' >&2
  printf '  Reduce the input size, stream data instead of loading it all, or process it in chunks.\n' >&2
  # Stop the scope so surviving children cannot keep running after the abort.
  systemctl --user stop --no-block "$UNIT.scope" >/dev/null 2>&1 || true
  systemctl --user reset-failed "$UNIT.scope" >/dev/null 2>&1 || true
  exit 137
fi

systemctl --user reset-failed "$UNIT.scope" >/dev/null 2>&1 || true
exit "$STATUS"
