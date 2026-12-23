"use client";

import { useEffect, useState } from "react";
import { apiFetch } from "@/lib/api";

interface EvalDatasetSummary {
  split: string;
  version: string;
  case_count: number;
  human_labelled_count: number;
}

interface EvalPayload {
  datasets: EvalDatasetSummary[];
  latest_frozen_run: Record<string, unknown> | null;
  latest_live_run: Record<string, unknown> | null;
}

function EvalSummaryCard({
  title,
  subtitle,
  run,
  emptyMessage,
}: {
  title: string;
  subtitle: string;
  run: Record<string, unknown> | null;
  emptyMessage: string;
}) {
  return (
    <section className="mt-6 rounded-lg border border-[var(--rule)] bg-white p-5">
      <h2 className="text-sm font-semibold text-[var(--ink)]">{title}</h2>
      <p className="mt-0.5 text-xs text-[var(--ink-muted)]">{subtitle}</p>
      {run ? (
        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
            <div className="rounded border border-[var(--rule)] bg-[var(--paper)] p-3">
              <div className="text-[11px] text-[var(--ink-muted)]">
                Task success
              </div>
              <div className="font-mono-id mt-1 text-lg font-semibold">
                {typeof run.task_success_rate === "number"
                  ? `${(run.task_success_rate * 100).toFixed(1)}%`
                  : "—"}
              </div>
              <div className="text-[11px] text-[var(--ink-muted)]">
                {String(run.passed_cases ?? 0)}/{String(run.total_cases ?? 0)}{" "}
                cases
              </div>
            </div>
            <div className="rounded border border-[var(--rule)] bg-[var(--paper)] p-3">
              <div className="text-[11px] text-[var(--ink-muted)]">
                Verdict agreement
              </div>
              <div className="font-mono-id mt-1 text-lg font-semibold">
                {typeof run.verdict_agreement_rate === "number"
                  ? `${(run.verdict_agreement_rate * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
            <div className="rounded border border-[var(--rule)] bg-[var(--paper)] p-3">
              <div className="text-[11px] text-[var(--ink-muted)]">
                Citation accuracy
              </div>
              <div className="font-mono-id mt-1 text-lg font-semibold">
                {typeof run.citation_accuracy_rate === "number"
                  ? `${(run.citation_accuracy_rate * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
            <div className="rounded border border-[var(--rule)] bg-[var(--paper)] p-3">
              <div className="text-[11px] text-[var(--ink-muted)]">
                Unsupported leaks
              </div>
              <div className="font-mono-id mt-1 text-lg font-semibold">
                {typeof run.unsupported_claim_leak_rate === "number"
                  ? `${(run.unsupported_claim_leak_rate * 100).toFixed(1)}%`
                  : "—"}
              </div>
            </div>
          </div>
          {typeof run.langfuse_trace_id === "string" && (
            <a
              href={`http://localhost:3000/trace/${run.langfuse_trace_id}`}
              target="_blank"
              rel="noreferrer"
              className="font-mono-id inline-block text-xs text-[var(--accent)] hover:underline"
            >
              Open Langfuse trace: {run.langfuse_trace_id}
            </a>
          )}
          <details className="text-xs">
            <summary className="cursor-pointer font-medium text-[var(--ink-muted)] hover:text-[var(--ink)]">
              View raw JSON artifact
            </summary>
            <pre className="font-mono-id mt-2 max-h-80 overflow-auto rounded bg-[var(--chrome)] p-3 text-xs">
              {JSON.stringify(run, null, 2)}
            </pre>
          </details>
        </div>
      ) : (
        <p className="mt-2 text-sm text-[var(--ink-muted)]">{emptyMessage}</p>
      )}
    </section>
  );
}

export default function EvaluationsPage() {
  const [data, setData] = useState<EvalPayload | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<EvalPayload>("/api/evaluations")
      .then(setData)
      .catch((err) =>
        setError(
          err instanceof Error ? err.message : "Could not load evaluations.",
        ),
      );
  }, []);

  return (
    <div className="mx-auto max-w-5xl px-5 py-10 sm:px-8">
      <h1 className="font-editorial text-3xl font-semibold text-[var(--ink)]">
        Evaluations
      </h1>
      <p className="mt-1 text-sm text-[var(--ink-muted)]">
        Deterministic frozen-evidence checks and live end-to-end evaluations are
        shown separately so fixture success is never confused with live model
        accuracy.
      </p>

      {error && (
        <p className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      )}

      <div className="mt-6 grid gap-4 sm:grid-cols-2">
        {(data?.datasets ?? []).map((ds) => (
          <div
            key={ds.split}
            className="rounded-lg border border-[var(--rule)] bg-white p-5"
          >
            <div className="flex items-baseline justify-between">
              <h2 className="text-sm font-semibold capitalize text-[var(--ink)]">
                {ds.split.replace("_", " ")} split
              </h2>
              <span className="font-mono-id text-xs text-[var(--ink-muted)]">
                {ds.version}
              </span>
            </div>
            <div className="mt-3 text-2xl font-semibold text-[var(--ink)]">
              {ds.case_count} cases
            </div>
            <div className="mt-1 text-xs text-[var(--ink-muted)]">
              {ds.human_labelled_count} author-curated labels
            </div>
          </div>
        ))}
      </div>

      <EvalSummaryCard
        title="Live end-to-end evaluation"
        subtitle="Runs the full LangGraph pipeline (LiteLLM + Ollama + Wikipedia/extlinks/MDN/IETF/OpenAlex + pgvector). Never mixed with frozen rules."
        run={data?.latest_live_run ?? null}
        emptyMessage="No live end-to-end evaluation recorded yet. Run `python -m verilens.live_eval_v2`."
      />

      <EvalSummaryCard
        title="Deterministic frozen-evidence evaluation (CI gate — NOT live accuracy)"
        subtitle="Validates verdict rules, connected origin independence, verbatim citations, injection flags, and repeatability on frozen evidence."
        run={data?.latest_frozen_run ?? null}
        emptyMessage="No frozen evaluation artifact found."
      />

      <section className="mt-6 rounded-lg border border-[var(--rule)] bg-white p-5">
        <h2 className="text-sm font-semibold text-[var(--ink)]">
          Evaluation suite status (separated honestly)
        </h2>
        <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
          Each suite measures a different layer; scores are never combined.
        </p>
        <ul className="mt-3 space-y-1.5 text-xs text-[var(--ink)]">
          <li>
            <span className="font-semibold">1. Automated software tests:</span>{" "}
            170 passed, 17 subtests passed (Ruff + ty + CI green)
          </li>
          <li>
            <span className="font-semibold">
              2. Frozen deterministic rules:
            </span>{" "}
            32/32 (100% — rule correctness, not live web accuracy)
          </li>
          <li>
            <span className="font-semibold">
              3. Controlled diagnostic (provisional):
            </span>{" "}
            6/7 clean short-passage diagnostic on verilens-fast (not a live benchmark)
          </li>
          <li>
            <span className="font-semibold">
              4. Live end-to-end development (eval_v2.2):
            </span>{" "}
            See live card and versioned artifacts under evals/results/
          </li>
          <li>
            <span className="font-semibold">
              5. Independent human review (32-case live_v2):
            </span>{" "}
            <span className="rounded bg-amber-100 px-1.5 py-0.5 font-mono-id text-[10px] text-amber-900">
              PENDING
            </span>{" "}
            Draft ready for teammate audit before freezing
          </li>
        </ul>
      </section>
    </div>
  );
}
