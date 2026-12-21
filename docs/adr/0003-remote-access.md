# ADR 0003: Remote access through Tailscale serve on Windows

Status: accepted (Phase 1 approved); localhost forwarding verified 2026-12-20, tailnet test pending

## Context
WSL2 runs in NAT mode; its IP changes across restarts. Windows forwards `localhost` ports to
WSL loopback services. Tailscale is not installed on either side.

## Decision
Run the gateway on WSL `127.0.0.1:8000`. Install Tailscale on Windows and publish the gateway to the
tailnet with `tailscale serve` (HTTPS, tailnet-only). Ollama and PostgreSQL are never published.
No Funnel, no router port forwarding, no firewall rule changes. Application bearer-token auth in addition to tailnet ACLs.

## Alternatives
Tailscale inside WSL: works, but duplicates the node and depends on WSL systemd networking.
Mirrored networking mode: changes global WSL networking; not needed.

## Consequences
Survives WSL IP changes. Depends on WSL localhost forwarding; a Windows process on port 8000 would shadow it.
