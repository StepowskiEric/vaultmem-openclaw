#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BIN_DIR="${1:-${HOME}/bin}"
SCRIPT_PATH="${REPO_ROOT}/scripts/openclaw_debug_packet.py"

mkdir -p "${BIN_DIR}"

install_wrapper() {
  local name="$1"
  local path="${BIN_DIR}/${name}"
  cat >"${path}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
exec python3 "${SCRIPT_PATH}" "\$@"
EOF
  chmod +x "${path}"
  echo "installed ${path}"
}

install_wrapper "debug-packet"
install_wrapper "debug-packet-openclaw"
install_wrapper "debug-packet-codex"
install_wrapper "debug-packet-claude"

echo ""
echo "Next steps:"
echo "1) Ensure ${BIN_DIR} is in PATH"
echo "2) Run: debug-packet --platform both --agent openclaw --issue \"<issue>\""
