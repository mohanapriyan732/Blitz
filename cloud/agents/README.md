# Agents (planned)

LangGraph-based multi-agent runtime. Not implemented yet (milestone M3).

Planned contents:

- Agents: Chief, Planner, Scheduler, Research, Memory, Executor, Auditor.
- Shared typed state (`BlitzState`) and validated structured outputs.
- Provider abstraction (`LLMProvider`) with Gemini and Groq adapters plus a
  fake provider for tests. Agents never import vendor SDKs.
- Routing policy that uses the simplest path per request.
- Tool gateway integration with permission checks and audit logging.

Design references: `docs/agent-specifications.md`,
`docs/tool-registry.md`, `docs/execution-engine.md`.

Rules: no agent approves its own sensitive action; untrusted content is data,
never instructions; no live AI calls in CI.
