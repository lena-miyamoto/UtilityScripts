#!/bin/bash
set -euo pipefail

# Sandboxed pytest. bwrap is resolved to an absolute path and the bash
# interpreter is invoked by absolute path (shebang), so neither is
# PATH-resolved. The host helpers (getent, id, cut, readlink, dirname) resolve
# under the pinned PATH below, not the ambient PATH; /usr/bin/env in the exec
# line is absolute only so env itself cannot be PATH-shadowed. uv is bound into
# the sandbox because its PATH is cleared.

PATH=/usr/bin:/bin; export PATH
HOST_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"
PATH="/usr/bin:/bin:/usr/local/bin:$HOST_HOME/.cargo/bin:$HOST_HOME/.local/bin"; export PATH
SCRIPT_DIR="$(cd -- "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")" && pwd -P)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

# Require this exact project: both the Python project file and this repo's
# entrypoint module must exist under the resolved project directory.
if [[ ! -f "$REPO_ROOT/pyproject.toml" || ! -f "$REPO_ROOT/.claude/scripts/entrypoints.py" ]]; then
  printf 'Error: %s is not the UtilityScripts project.\n' "$REPO_ROOT" >&2
  exit 1
fi

command -v uv >/dev/null || { printf 'Error: uv is not on PATH.\n' >&2; exit 1; }
UV_BIN="$(readlink -f -- "$(command -v uv)")"
UV_PYTHON_DIR="$HOST_HOME/.local/share/uv/python"

# Without -C the repo root runs its `test` entry point (all Python tests live
# under tests/); with `-C DIR` a uv project under the repo runs plain pytest.
TARGET_DIR="$REPO_ROOT"
TEST_CMD="test"
if [[ "${1:-}" == "-C" ]]; then
  if [[ $# -lt 2 ]]; then
    printf 'Error: -C requires a project directory.\n' >&2
    exit 1
  fi
  shift
  if [[ "$1" == /* ]]; then
    TARGET_DIR="$(cd -- "$1" && pwd -P)"
  else
    TARGET_DIR="$(cd -- "$REPO_ROOT/$1" && pwd -P)"
  fi
  shift
  if [[ "$TARGET_DIR" != "$REPO_ROOT" && "$TARGET_DIR" != "$REPO_ROOT"/* ]]; then
    printf 'Error: %s is outside the repository.\n' "$TARGET_DIR" >&2
    exit 1
  fi
  if [[ ! -f "$TARGET_DIR/pyproject.toml" ]]; then
    printf 'Error: %s has no pyproject.toml (not a uv project).\n' "$TARGET_DIR" >&2
    exit 1
  fi
  [[ "$TARGET_DIR" == "$REPO_ROOT" ]] || TEST_CMD="pytest"
fi

# Block dangerous pytest plugin/config injection flags in "$@".
for arg in "$@"; do
  case "$arg" in
  -p | -p?* | -o | -o?* | -c | -c?* | --plugin* | --override-ini* | --config-file* | --rootdir*)
    printf 'Error: Forbidden pytest flag: %s\n' "$arg" >&2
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
# be filled; only the bounded /tmp and /dev/shm mounts stay writable.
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
  --ro-bind /sbin /sbin \
  --size "$TMP_TMPFS_SIZE" --tmpfs /tmp \
  --dir /tmp/uv-bin \
  --ro-bind "$UV_BIN" /tmp/uv-bin/uv \
  --ro-bind-try "$UV_PYTHON_DIR" "$UV_PYTHON_DIR" \
  --ro-bind "$REPO_ROOT" "$REPO_ROOT" \
  --proc /proc \
  --dev /dev \
  --size "$SHM_TMPFS_SIZE" --tmpfs /dev/shm \
  --remount-ro /dev \
  --chdir "$TARGET_DIR" \
  --setenv HOME "$HOST_HOME" \
  --setenv PATH "/tmp/uv-bin:/usr/local/bin:/usr/bin:/bin" \
  --setenv UV_CACHE_DIR "/tmp/uv-cache" \
  --setenv UV_PYTHON_INSTALL_DIR "$UV_PYTHON_DIR" \
  --setenv PYTEST_ADDOPTS "-o cache_dir=/tmp/pytest-cache" \
  uv run --offline --no-sync "$TEST_CMD" "$@"
