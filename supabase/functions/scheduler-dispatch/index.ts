// Supabase Edge Function: scheduler dispatch.
//
// Supabase Cron invokes this function (via pg_net or HTTP) at a configurable
// cadence. Each tick:
//   1. signs one POST to /internal/dispatch/tick,
//   2. signs up to MAX_WORKER_TICKS POSTs to /internal/worker/tick.
//
// Every request has a fresh nonce and a fresh signature. The FastAPI side
// enforces timestamp tolerance, body digest, signature and nonce replay.
// The function is intentionally small: it does not execute workflow steps.

import { newNonce, signDispatch } from "../_shared/hmac.ts";

const API_URL = Deno.env.get("API_PUBLIC_URL") ?? "";
const SECRET = Deno.env.get("INTERNAL_DISPATCH_SECRET") ?? "";
const MAX_WORKER_TICKS = Math.min(
  20,
  Math.max(1, Number(Deno.env.get("DISPATCH_MAX_WORKER_TICKS") ?? "5")),
);
const MAX_TOTAL_SECONDS = Math.min(
  300,
  Math.max(10, Number(Deno.env.get("DISPATCH_MAX_TOTAL_SECONDS") ?? "120")),
);

interface DispatchSummary {
  claimed: number;
  dispatched: number;
  failed: number;
  worker_ticks: number;
  push_sent: number;
  push_retrying: number;
  proactive_suggestions: number;
  agent_steps: number;
  project_transitions: number;
}

Deno.serve(async (_request: Request): Promise<Response> => {
  if (!API_URL || !SECRET) {
    return new Response(
      JSON.stringify({ error: "dispatch_not_configured" }),
      { status: 503, headers: { "Content-Type": "application/json" } },
    );
  }

  const summary: DispatchSummary = {
    claimed: 0,
    dispatched: 0,
    failed: 0,
    worker_ticks: 0,
    push_sent: 0,
    push_retrying: 0,
    proactive_suggestions: 0,
    agent_steps: 0,
    project_transitions: 0,
  };

  const deadline = Date.now() + MAX_TOTAL_SECONDS * 1000;
  const remainingMs = () => Math.max(0, deadline - Date.now());

  try {
    const dispatchPath = "/internal/dispatch/tick";
    const dispatchHeaders = await signDispatch(SECRET, dispatchPath, {}, newNonce());
    const dispatchResponse = await fetch(`${API_URL}${dispatchPath}`, {
      method: "POST",
      headers: dispatchHeaders,
      body: JSON.stringify({}),
      signal: AbortSignal.timeout(Math.min(15_000, remainingMs())),
    });
    if (!dispatchResponse.ok) {
      summary.failed += 1;
      return new Response(JSON.stringify(summary), {
        status: 502,
        headers: { "Content-Type": "application/json" },
      });
    }
    const dispatchBody = await dispatchResponse.json();
    summary.claimed = dispatchBody.claimed ?? 0;
    summary.dispatched = dispatchBody.dispatched ?? 0;
    summary.failed += dispatchBody.failed ?? 0;

    const workerPath = "/internal/worker/tick";
    for (let index = 0; index < MAX_WORKER_TICKS; index++) {
      if (remainingMs() <= 0) break; // strict wall-clock budget
      const headers = await signDispatch(SECRET, workerPath, {}, newNonce());
      const workerResponse = await fetch(`${API_URL}${workerPath}`, {
        method: "POST",
        headers,
        body: JSON.stringify({}),
        signal: AbortSignal.timeout(Math.min(30_000, remainingMs())),
      });
      summary.worker_ticks += 1;
      if (!workerResponse.ok) {
        summary.failed += 1;
        break;
      }
      const result = await workerResponse.json();
      if (!result.claimed) break;
    }

    // Push delivery is a bounded durable outbox pass, never an always-running
    // worker. It runs only while the Edge Function has budget left.
    if (remainingMs() > 0) {
      const pushPath = "/internal/push/tick";
      const pushHeaders = await signDispatch(SECRET, pushPath, {}, newNonce());
      const pushResponse = await fetch(`${API_URL}${pushPath}`, {
        method: "POST",
        headers: pushHeaders,
        body: JSON.stringify({}),
        signal: AbortSignal.timeout(Math.min(30_000, remainingMs())),
      });
      if (pushResponse.ok) {
        const push = await pushResponse.json();
        summary.push_sent = push.sent ?? 0;
        summary.push_retrying = push.retrying ?? 0;
        summary.failed += push.failed ?? 0;
      } else {
        summary.failed += 1;
      }
    }

    // Proactive suggestions are generated from durable data, bounded per tick.
    if (remainingMs() > 0) {
      const proactivePath = "/internal/proactive/tick";
      const proactiveHeaders = await signDispatch(SECRET, proactivePath, {}, newNonce());
      const proactiveResponse = await fetch(`${API_URL}${proactivePath}`, {
        method: "POST",
        headers: proactiveHeaders,
        body: JSON.stringify({}),
        signal: AbortSignal.timeout(Math.min(30_000, remainingMs())),
      });
      if (proactiveResponse.ok) {
        const proactiveBody = await proactiveResponse.json();
        summary.proactive_suggestions = proactiveBody.suggestions ?? 0;
      } else {
        summary.failed += 1;
      }
    }

    // Durable multi-agent runs advance at most one bounded step each.
    if (remainingMs() > 0) {
      const agentsPath = "/internal/agents/tick";
      const agentsHeaders = await signDispatch(SECRET, agentsPath, {}, newNonce());
      const agentsResponse = await fetch(`${API_URL}${agentsPath}`, {
        method: "POST",
        headers: agentsHeaders,
        body: JSON.stringify({}),
        signal: AbortSignal.timeout(Math.min(30_000, remainingMs())),
      });
      if (agentsResponse.ok) {
        const agentsBody = await agentsResponse.json();
        summary.agent_steps = agentsBody.advanced ?? 0;
      } else {
        summary.failed += 1;
      }
    }

    // Long-running projects advance at most one durable action per project.
    if (remainingMs() > 0) {
      const projectsPath = "/internal/projects/tick";
      const projectsHeaders = await signDispatch(SECRET, projectsPath, {}, newNonce());
      const projectsResponse = await fetch(`${API_URL}${projectsPath}`, {
        method: "POST",
        headers: projectsHeaders,
        body: JSON.stringify({}),
        signal: AbortSignal.timeout(Math.min(30_000, remainingMs())),
      });
      if (projectsResponse.ok) {
        const projectsBody = await projectsResponse.json();
        summary.project_transitions = projectsBody.transitions ?? 0;
      } else {
        summary.failed += 1;
      }
    }

    return new Response(JSON.stringify(summary), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  } catch (error) {
    console.error("dispatch tick failed:", error instanceof Error ? error.name : "unknown");
    return new Response(JSON.stringify({ ...summary, error: "dispatch_failed" }), {
      status: 502,
      headers: { "Content-Type": "application/json" },
    });
  }
});
