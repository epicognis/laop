#!/usr/bin/env bash
# Read-only WSL2 host qualification for LAOP (Phase 0).
#
# Changes nothing: no installs, no service changes, no network changes.
# Output goes to stdout. Optionally pass a directory to also save a copy;
# keep that directory OUTSIDE the repository (output contains host details).
#
#   scripts/qualify_wsl.sh                       # print only
#   scripts/qualify_wsl.sh ~/.local/share/laop/qualification
set -u

OUT_DIR="${1:-}"
if [[ -n "$OUT_DIR" ]]; then
  mkdir -p "$OUT_DIR"
  exec > >(tee "$OUT_DIR/wsl_$(date +%Y%m%dT%H%M%S).txt") 2>&1
fi

section() { printf '\n== %s\n' "$1"; }
have() { command -v "$1" >/dev/null 2>&1; }
ver() {
  if have "$1"; then printf '%-10s %s\n' "$1" "$("$1" --version 2>&1 | head -1)"
  else printf '%-10s MISSING\n' "$1"; fi
}

section "Timestamp"
date -Is

section "OS / kernel"
grep -E '^(PRETTY_NAME|VERSION_ID)=' /etc/os-release
uname -r
have wsl.exe && wsl.exe --version 2>/dev/null | iconv -f utf-16le -t utf-8 2>/dev/null | head -3

section "CPU"
lscpu | grep -E '^(Model name|CPU\(s\)|Thread\(s\) per core|Core\(s\) per socket|Socket\(s\))'
printf 'SIMD: %s\n' "$(grep -owE 'avx|avx2|avx512f|fma|f16c' /proc/cpuinfo | sort -u | tr '\n' ' ')"

section "Memory (as seen by WSL)"
free -h
for f in /mnt/c/Users/*/.wslconfig; do [[ -f "$f" ]] && { echo "--- .wslconfig"; grep -vE '^\s*$' "$f"; }; done

section "GPU"
if have nvidia-smi; then
  nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,power.limit,pstate --format=csv
  nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv 2>/dev/null
  nvidia-smi | grep -E 'CUDA Version'
else
  echo "nvidia-smi MISSING (no GPU passthrough?)"
fi

section "Disk"
df -hT / /mnt/? 2>/dev/null
echo "Note: WSL '/' is a VHDX; its real free space is bounded by the Windows volume hosting it."

section "Tooling"
for c in python3 uv git docker ollama psql tailscale; do ver "$c"; done

section "Ollama"
if have ollama; then
  systemctl is-active ollama 2>/dev/null | sed 's/^/systemd ollama: /'
  systemctl show ollama -p Environment 2>/dev/null | tr ' ' '\n' | grep -E 'OLLAMA_' || true
fi
if curl -s -m 3 http://127.0.0.1:11434/api/version >/dev/null 2>&1; then
  echo "API 127.0.0.1:11434 version: $(curl -s -m 3 http://127.0.0.1:11434/api/version)"
  curl -s -m 5 http://127.0.0.1:11434/api/tags | python3 -c '
import json, sys
for m in json.load(sys.stdin).get("models", []):
    d = m["details"]
    print("  %-24s %6s %-8s %5.1f GB" % (m["name"], d["parameter_size"], d["quantization_level"], m["size"] / 1e9))
'
else
  echo "No Ollama API on 127.0.0.1:11434"
fi
have tasklist.exe && tasklist.exe 2>/dev/null | grep -iE '^ollama' | sed 's/^/windows: /'

section "Listening sockets (local services)"
ss -ltn 2>/dev/null | grep -E 'State|:(11434|5432|8000|8080)[[:space:]]'

section "Networking mode"
for f in /mnt/c/Users/*/.wslconfig; do [[ -f "$f" ]] && grep -iE 'networkingMode' "$f"; done || true
echo "eth0 prefix: $(ip -4 -o addr show eth0 2>/dev/null | awk '{print $4}' | sed -E 's/\.[0-9]+\.[0-9]+\//.x.x\//')"

echo; echo "Done (read-only)."
