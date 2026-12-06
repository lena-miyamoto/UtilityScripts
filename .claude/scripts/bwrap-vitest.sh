#!/bin/bash
set -euo pipefail

# Sandboxed vitest. bwrap is resolved to an absolute path and the bash
# interpreter is invoked by absolute path (shebang), so neither is
# PATH-resolved. The host helpers (getent, id, cut, readlink, dirname) resolve
# with the trusted dirs pinned ahead of the ambient PATH; /usr/bin/env in the
# exec line is absolute only so env itself cannot be PATH-shadowed. node and
# pnpm are bound into the sandbox because its PATH is cleared.

PATH="/usr/bin:/bin:$PATH"; export PATH
HOST_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
SCRIPT_DIR="$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd -P)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

# Require this exact project: both the Node project file and the vitest config
# must exist under the resolved project directory.
if [[ ! -f "$REPO_ROOT/package.json" || ! -f "$REPO_ROOT/vitest.config.js" ]]; then
  printf 'Error: %s is not the UtilityScripts project.\n' "$REPO_ROOT" >&2
  exit 1
fi

# Require an installed dependency tree. node_modules is overlaid read-write, so
# it must resolve to the checkout's own tree rather than a symlink elsewhere.
NODE_MODULES="$REPO_ROOT/node_modules"
if [[ ! -f "$NODE_MODULES/vitest/vitest.mjs" ]]; then
  printf 'Error: vitest is not installed under %s (run pnpm install).\n' "$REPO_ROOT" >&2
  exit 1
fi
if [[ "$(readlink -f -- "$NODE_MODULES")" != "$NODE_MODULES" ]]; then
  printf 'Error: node_modules resolves outside the project: %s\n' \
    "$(readlink -f -- "$NODE_MODULES")" >&2
  exit 1
fi

# node runs inside the sandbox; pnpm's home is bound too because the launcher
# shim execs a payload stored below it under global/.
command -v node >/dev/null || { printf 'Error: node is not on PATH.\n' >&2; exit 1; }
NODE_BIN="$(readlink -f -- "$(command -v node)")"
NODE_DIR="$(dirname -- "$NODE_BIN")"
command -v pnpm >/dev/null || { printf 'Error: pnpm is not on PATH.\n' >&2; exit 1; }
PNPM_HOME="${PNPM_HOME:-$HOST_HOME/.local/share/pnpm}"

# Block vitest flags that would bypass vitest.config.js or load project config
# from outside the sandbox.
for arg in "$@"; do
  case "$arg" in
  -c | -c?* | --config* | -r | -r?* | --root* | --tsconfig* | --project*)
    printf 'Error: Forbidden vitest flag: %s\n' "$arg" >&2
    exit 1
    ;;
  [A-Za-z_]*=*)
    printf 'Error: Environment-assignment argument is not allowed: %s\n' "$arg" >&2
    exit 1
    ;;
  esac
done

command -v bwrap >/dev/null || { printf 'Error: bwrap is not on PATH.\n' >&2; exit 1; }
BWRAP_BIN="$(readlink -f -- "$(command -v bwrap)")"

# Sandbox hardening: deny nested user namespaces (the preferred primitive for
# kernel privilege-escalation exploits) and bound the writable tmpfs mounts so
# a misbehaving or malicious test cannot exhaust host RAM. /dev is remounted
# read-only (device nodes still open for I/O) so its half-of-RAM tmpfs cannot
# be filled; the bounded /tmp and /dev/shm mounts stay writable, and
# node_modules stays writable too through --tmp-overlay below.
TMP_TMPFS_SIZE=$((1 * 1024 * 1024 * 1024)) # 1 GiB
SHM_TMPFS_SIZE=$((256 * 1024 * 1024))      # 256 MiB

exec /usr/bin/env -i PATH=/usr/bin:/bin "$BWRAP_BIN" \
  --unshare-all \
  --unshare-user \
  --disable-userns \
  --die-with-parent \
  --new-session \
  --clearenv \
  --ro-bind /usr /usr \
  --ro-bind /lib /lib \
  --ro-bind-try /lib64 /lib64 \
  --ro-bind /bin /bin \
  --ro-bind-try /sbin /sbin \
  --ro-bind-try /etc/localtime /etc/localtime \
  --size "$TMP_TMPFS_SIZE" --tmpfs /tmp \
  --ro-bind "$NODE_BIN" "$NODE_BIN" \
  --ro-bind-try "$PNPM_HOME" "$PNPM_HOME" \
  --ro-bind "$REPO_ROOT" "$REPO_ROOT" \
  --overlay-src "$NODE_MODULES" \
  --tmp-overlay "$NODE_MODULES" \
  --proc /proc \
  --dev /dev \
  --size "$SHM_TMPFS_SIZE" --tmpfs /dev/shm \
  --remount-ro /dev \
  --chdir "$REPO_ROOT" \
  --setenv HOME "$HOST_HOME" \
  --setenv PATH "$NODE_DIR:$PNPM_HOME/bin:/usr/local/bin:/usr/bin:/bin" \
  --setenv TMPDIR /tmp \
  pnpm run test "$@"
