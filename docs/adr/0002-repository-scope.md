# ADR 0002: Public repository holds functional code only

Status: accepted (Phase 0)

## Context
The repository is public. The brief proposed a large documentation set and a results directory.

## Decision
Git holds source, tests, scripts, configuration templates and a small set of design documents
(README, CLAUDE.md, ARCHITECTURE, ROADMAP, SECURITY, ADRs). The brief's separate charter,
requirements, test-plan and operations documents are folded into these. Runtime data, raw
benchmark output, host qualification dumps, models, corpora, traces and archives stay outside
Git under `~/.local/share/laop`. Subpackages are created when their phase starts, not as empty placeholders.

## Consequences
Less to maintain; nothing private leaks via history. Benchmark evidence in docs is summarized by hand.
