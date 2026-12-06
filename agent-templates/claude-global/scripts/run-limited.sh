#!/usr/bin/env bash
set -euo pipefail

# The command runs in a cgroup, so the kernel kills the whole process tree when
# the cap is exceeded instead of letting the machine run out of RAM and thrash.
#
# The default cap uses physical RAM only and never counts swap:
#   usable  = MemAvailable - (SwapTotal - SwapFree)
#   reserve = max(2 GiB, MemTotal / 4)
#   cap     = min(usable - reserve, usable / 2)
# MemAvailable includes reclaimable page cache, so a warm cache can make it look
# almost as large as MemTotal. Claiming at most half of it, and always keeping a
# quarter of total RAM free, leaves the rest of the system enough headroom that
# it does not have to swap.
MEMORY_RESERVE_MIN_BYTES=2147483648

usage() {
  cat <<'EOF'
Usage: run-limited.sh [--max-memory <bytes>] <command> [args...]

Run <command> in a cgroup with swap disabled, capped at half of the physical
RAM available at start. The cap never counts swap and always keeps a reserve
of max(2 GiB, a quarter of RAM) free; see the header comment for the exact
computation. If the process tree exceeds the cap, the kernel kills it and this
runner reports the failure and exits with status 137.

Options:
  --max-memory <bytes>  Lower cap for this run. A value above the default
                        is ignored.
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
  local whole=$(( $1 / 1073741824 ))
  local hundredths=$(( (($1 % 1073741824) * 100 + 536870912) / 1073741824 ))
  if (( hundredths >= 100 )); then
    whole=$(( whole + 1 ))
    hundredths=0
  fi
  printf '%d.%02d GiB\n' "$whole" "$hundredths"
}

MAX_MEMORY_SET=0
MAX_MEMORY_ARG=""
while (( $# > 0 )); do
  case $1 in
  -h | --help)
    usage
    exit 0
    ;;
  --max-memory)
    if (( $# < 2 )); then
      printf 'Error: --max-memory requires a byte count.\n' >&2
      exit 2
    fi
    MAX_MEMORY_SET=1
    MAX_MEMORY_ARG=$2
    shift 2
    ;;
  --max-memory=*)
    MAX_MEMORY_SET=1
    MAX_MEMORY_ARG=${1#--max-memory=}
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
if (( $# == 0 )); then
  usage >&2
  exit 2
fi

# 1. Default cap from physical RAM only:
#      usable  = MemAvailable - swap in use
#      reserve = max(2 GiB, MemTotal / 4)
#      cap     = min(usable - reserve, usable / 2)
#    Swap is never part of the budget: memory already swapped out is memory the
#    system may need back, so it counts against this run. Half of the usable
#    figure is the hard ceiling, so a warm page cache cannot make the cap look
#    almost as large as total RAM.
MEM_TOTAL_KIB=""
MEM_AVAILABLE_KIB=""
SWAP_TOTAL_KIB=""
SWAP_FREE_KIB=""
while read -r key value _; do
  case $key in
  MemTotal:) MEM_TOTAL_KIB=$value ;;
  MemAvailable:) MEM_AVAILABLE_KIB=$value ;;
  SwapTotal:) SWAP_TOTAL_KIB=$value ;;
  SwapFree:) SWAP_FREE_KIB=$value ;;
  esac
done </proc/meminfo
for value in "$MEM_TOTAL_KIB" "$MEM_AVAILABLE_KIB" "$SWAP_TOTAL_KIB" "$SWAP_FREE_KIB"; do
  if ! [[ $value =~ ^[0-9]+$ ]]; then
    printf 'Error: cannot read memory sizes from /proc/meminfo.\n' >&2
    exit 1
  fi
done

MEM_TOTAL_BYTES=$(( MEM_TOTAL_KIB * 1024 ))
MEM_AVAILABLE_BYTES=$(( MEM_AVAILABLE_KIB * 1024 ))
SWAP_USED_BYTES=$(( (SWAP_TOTAL_KIB - SWAP_FREE_KIB) * 1024 ))
MEMORY_USABLE_BYTES=$(( MEM_AVAILABLE_BYTES - SWAP_USED_BYTES ))
if (( MEMORY_USABLE_BYTES < 0 )); then
  MEMORY_USABLE_BYTES=0
fi
MEMORY_RESERVE_BYTES=$(( MEM_TOTAL_BYTES / 4 ))
if (( MEMORY_RESERVE_BYTES < MEMORY_RESERVE_MIN_BYTES )); then
  MEMORY_RESERVE_BYTES=$MEMORY_RESERVE_MIN_BYTES
fi
MEMORY_LIMIT_BYTES=$(( MEMORY_USABLE_BYTES / 2 ))
if (( MEMORY_LIMIT_BYTES > MEMORY_USABLE_BYTES - MEMORY_RESERVE_BYTES )); then
  MEMORY_LIMIT_BYTES=$(( MEMORY_USABLE_BYTES - MEMORY_RESERVE_BYTES ))
fi
if (( MEMORY_LIMIT_BYTES <= 0 )); then
  printf 'Error: too little physical RAM is free: it must cover the %s reserve after accounting for swap in use.\n' \
    "$(gib "$MEMORY_RESERVE_BYTES")" >&2
  exit 1
fi
MEMORY_LIMIT_DEFAULT_BYTES="$MEMORY_LIMIT_BYTES"
LIMIT_DETAIL="half of usable physical RAM at start"

# 2. Optional --max-memory: use it only when it is a positive integer below
#    the default. A larger value is ignored, so the flag can never raise the
#    cap above the safety limit.
if (( MAX_MEMORY_SET )); then
  if ! [[ $MAX_MEMORY_ARG =~ ^[0-9]+$ ]]; then
    printf 'Error: --max-memory requires a positive integer number of bytes.\n' >&2
    exit 2
  fi
  # Strip leading zeros; this also turns all-zero input into "".
  MAX_MEMORY_ARG=${MAX_MEMORY_ARG#"${MAX_MEMORY_ARG%%[!0]*}"}
  if [[ -z $MAX_MEMORY_ARG ]]; then
    printf 'Error: --max-memory requires a positive integer number of bytes.\n' >&2
    exit 2
  fi
  # A value with more digits than the default is certainly above it; checking
  # the length first keeps the integer comparison below from overflowing on an
  # absurdly large input.
  if (( ${#MAX_MEMORY_ARG} > ${#MEMORY_LIMIT_DEFAULT_BYTES} )) ||
    (( MAX_MEMORY_ARG > MEMORY_LIMIT_DEFAULT_BYTES )); then
    printf 'Warning: --max-memory %s exceeds the allowed maximum of %s (half of usable physical RAM at start); using the default limit.\n' \
      "$MAX_MEMORY_ARG" "$(gib "$MEMORY_LIMIT_DEFAULT_BYTES")" >&2
  else
    MEMORY_LIMIT_BYTES="$MAX_MEMORY_ARG"
    LIMIT_DETAIL="--max-memory"
  fi
fi

# systemd rounds MemoryMax down to the kernel page size, so align the request
# first; the probe below then compares the cgroup value exactly.
PAGE_SIZE="$(getconf PAGESIZE 2>/dev/null || echo 4096)"
if ! [[ $PAGE_SIZE =~ ^[0-9]+$ ]] || (( PAGE_SIZE <= 0 )); then
  PAGE_SIZE=4096
fi
MEMORY_LIMIT_BYTES=$(( MEMORY_LIMIT_BYTES / PAGE_SIZE * PAGE_SIZE ))
if (( MEMORY_LIMIT_BYTES <= 0 )); then
  printf 'Error: the memory limit is smaller than the %s page size.\n' "$PAGE_SIZE" >&2
  exit 2
fi
MEMORY_LIMIT_LABEL="$(gib "$MEMORY_LIMIT_BYTES")"

# 3. Unique unit name per invocation. date +%s%N avoids a collision with a
#    stale failed scope from an earlier run that reused this PID.
UNIT="run-limited-$$-$(date +%s%N)"

# 4. Fail closed: prove that the user manager can enforce the cap *and* that
#    the cap was actually applied before running the real command. systemd-run
#    can accept MemoryMax but silently ignore it when the memory controller is
#    not delegated (or on cgroup v1), and a /bin/true probe cannot tell the
#    difference. The probe runs with the same properties and reads the limits
#    back from the cgroup it was placed in. A no-op limit stops the run here
#    instead of letting the command grow unbounded.
PROBE_OUTPUT=""
# shellcheck disable=SC2016 # the probe script must expand its own variables
if ! PROBE_OUTPUT="$(systemd-run --user --scope --quiet --unit="$UNIT-probe" \
  --property=MemoryMax="$MEMORY_LIMIT_BYTES" \
  --property=MemorySwapMax=0 -- /bin/sh -c '
    path=$(cut -d: -f3 /proc/self/cgroup)
    printf "%s\t%s\t%s\n" "$path" \
      "$(cat "/sys/fs/cgroup$path/memory.max" 2>/dev/null)" \
      "$(cat "/sys/fs/cgroup$path/memory.swap.max" 2>/dev/null)"
  ')"; then
  systemctl --user reset-failed "$UNIT-probe.scope" >/dev/null 2>&1 || true
  printf 'Error: cannot enforce the %s memory limit: systemd user manager or cgroup memory controller is unavailable.\n' "$MEMORY_LIMIT_LABEL" >&2
  exit 1
fi
PROBE_PATH=""
PROBE_MAX=""
PROBE_SWAP=""
IFS=$'\t' read -r PROBE_PATH PROBE_MAX PROBE_SWAP <<<"$PROBE_OUTPUT" || true
if [[ $PROBE_PATH != *"$UNIT-probe.scope"* ]] ||
  [[ $PROBE_MAX != "$MEMORY_LIMIT_BYTES" || $PROBE_SWAP != "0" ]]; then
  systemctl --user reset-failed "$UNIT-probe.scope" >/dev/null 2>&1 || true
  printf 'Error: the requested memory limit was not applied: expected memory.max=%s and memory.swap.max=0, got memory.max=%s and memory.swap.max=%s in cgroup %s. Refusing to run without enforcement.\n' \
    "$MEMORY_LIMIT_BYTES" "${PROBE_MAX:-unknown}" "${PROBE_SWAP:-unknown}" "${PROBE_PATH:-unknown}" >&2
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
