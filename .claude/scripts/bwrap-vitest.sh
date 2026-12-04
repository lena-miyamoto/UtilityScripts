#!/bin/sh
set -eu

# 0. Prepend trusted system dirs to PATH before any external helper runs, so a
#    shim earlier on PATH cannot redirect bwrap, env, getent, id, cut, readlink,
#    or dirname. Node and pnpm still resolve from the fnm entries later on the
#    inherited PATH. Then read the host home directory from the passwd database,
#    used as HOME in the sandbox.
PATH="/usr/bin:/bin:$PATH"
export PATH
HOST_HOME="$(getent passwd "$(id -u)" | cut -d: -f6)"

# 1. Resolve $0 to a canonical script path. The project checks below (package.json
#    and vitest.config.js under the resolved repository root) enforce that the
#    sandbox runs against this checkout, not wherever the script was invoked from.
SCRIPT_PATH="$(readlink -f -- "$0")"
SCRIPT_DIR="$(dirname -- "$SCRIPT_PATH")"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"

# 2. Require this exact project: both the Node project file and the vitest config
#    must exist under the resolved project directory.
if [ ! -f "$REPO_ROOT/package.json" ] || [ ! -f "$REPO_ROOT/vitest.config.js" ]; then
  printf 'Error: %s is not the UtilityScripts project.\n' "$REPO_ROOT" >&2
  exit 1
fi

# 3. Require an installed dependency tree. `pnpm run test` starts the direct
#    dependency from node_modules; a missing tree means `pnpm install` was not run.
#    node_modules is overlaid read-write, so it must resolve to the checkout's own
#    tree rather than a symlink pointing elsewhere.
VITEST_ENTRY="$REPO_ROOT/node_modules/vitest/vitest.mjs"
if [ ! -d "$REPO_ROOT/node_modules" ] || [ ! -f "$VITEST_ENTRY" ]; then
  printf 'Error: vitest is not installed under %s (run pnpm install).\n' "$REPO_ROOT" >&2
  exit 1
fi
NODE_MODULES="$(readlink -f -- "$REPO_ROOT/node_modules")"
if [ "$NODE_MODULES" != "$REPO_ROOT/node_modules" ]; then
  printf 'Error: node_modules resolves outside the project: %s\n' "$NODE_MODULES" >&2
  exit 1
fi

# 4. Use node, pnpm and bwrap from the current PATH, required to be absolute,
#    regular executables.
NODE_BIN="$(command -v node || true)"
PNPM_BIN="$(command -v pnpm || true)"
BWRAP_BIN="$(command -v bwrap || true)"
for binary in "$NODE_BIN" "$PNPM_BIN" "$BWRAP_BIN"; do
  case "$binary" in
  /*) ;;
  *)
    printf 'Error: a required binary is not on PATH.\n' >&2
    exit 1
    ;;
  esac
  if [ ! -f "$binary" ] || [ ! -x "$binary" ]; then
    printf 'Error: %s is not a regular executable.\n' "$binary" >&2
    exit 1
  fi
done
NODE_BIN="$(readlink -f -- "$NODE_BIN")"
PNPM_BIN="$(readlink -f -- "$PNPM_BIN")"
BWRAP_BIN="$(readlink -f -- "$BWRAP_BIN")"
NODE_DIR="$(dirname -- "$NODE_BIN")"
PNPM_DIR="$(dirname -- "$PNPM_BIN")"

# 5. Block vitest flags that would bypass vitest.config.js or load project config
#    from outside the sandbox.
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

# 6. Use env -i to strip all inherited host environment variables before starting bwrap.
#    The repository is read-only except node_modules, which gets an in-memory overlay:
#    vitest writes its config bundle and dependency cache below node_modules, and
#    those writes must vanish instead of touching the checkout.
exec env -i PATH=/usr/bin:/bin "$BWRAP_BIN" \
  --unshare-all \
  --die-with-parent \
  --new-session \
  --clearenv \
  --ro-bind /usr /usr \
  --ro-bind /lib /lib \
  --ro-bind-try /lib64 /lib64 \
  --ro-bind /bin /bin \
  --ro-bind-try /sbin /sbin \
  --ro-bind-try /etc/localtime /etc/localtime \
  --tmpfs /tmp \
  --ro-bind "$NODE_BIN" "$NODE_BIN" \
  --ro-bind "$PNPM_DIR" "$PNPM_DIR" \
  --ro-bind "$REPO_ROOT" "$REPO_ROOT" \
  --overlay-src "$NODE_MODULES" \
  --tmp-overlay "$NODE_MODULES" \
  --proc /proc \
  --dev /dev \
  --tmpfs /dev/shm \
  --chdir "$REPO_ROOT" \
  --setenv HOME "$HOST_HOME" \
  --setenv PATH "$NODE_DIR:$PNPM_DIR:/usr/local/bin:/usr/bin:/bin" \
  --setenv TMPDIR /tmp \
  "$PNPM_BIN" run test "$@"
