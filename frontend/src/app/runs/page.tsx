"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch, formatCost, formatDuration, type RunSummary } from "@/lib/api";

export default function RunsHistoryPage() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<{ runs: RunSummary[] }>("/api/research?limit=50")
      .then((res) => setRuns(res.runs))
      .catch((err) =>
        setError(err instanceof Error ? err.message : "Failed to load runs."),
      )
      .finally(() => setLoading(false));
  }, []);

  return (
    <div className="mx-auto max-w-5xl px-5 py-10 sm:px-8">
      <h1 className="font-editorial text-3xl font-semibold text-[var(--ink)]">
        Research runs
      </h1>
      <p className="mt-1 text-sm text-[var(--ink-muted)]">
        Persisted research runs, verdicts, token counts, costs, and Langfuse
        traces.
      </p>

      {error && (
        <p className="mt-4 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          {error}
        </p>
      )}

      <div className="mt-6 overflow-x-auto rounded-lg border border-[var(--rule)] bg-white">
        {loading ? (
          <p className="p-6 text-sm text-[var(--ink-muted)]">Loading runs…</p>
        ) : runs.length === 0 ? (
          <p className="p-6 text-sm text-[var(--ink-muted)]">
            No runs yet.{" "}
            <Link href="/" className="text-[var(--accent)] hover:underline">
              Start a research question
            </Link>
            .
          </p>
        ) : (
          <table className="w-full min-w-[680px] text-left text-sm">
            <thead>
              <tr className="border-b border-[var(--rule)] bg-[var(--chrome)] text-xs text-[var(--ink-muted)]">
                <th className="px-4 py-2.5 font-medium">Question</th>
                <th className="px-4 py-2.5 font-medium">Status</th>
                <th className="px-4 py-2.5 font-medium">Verdicts</th>
                <th className="px-4 py-2.5 font-medium">Tokens</th>
                <th className="px-4 py-2.5 font-medium">Cost</th>
                <th className="px-4 py-2.5 font-medium">Latency</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((run) => (
                <tr
                  key={run.run_id}
                  className="border-b border-[var(--rule)] last:border-b-0 hover:bg-[var(--paper)]"
                >
                  <td className="px-4 py-3">
                    <Link
                      href={`/runs/${run.run_id}`}
                      className="font-medium text-[var(--ink)] hover:text-[var(--accent)]"
                    >
                      {run.question}
                    </Link>
                    <div className="font-mono-id mt-0.5 text-[11px] text-[var(--ink-muted)]">
                      {run.run_id}
                      {run.mode === "fixture" ? " · FIXTURE" : ""}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-xs capitalize">
                    {run.status}
                  </td>
                  <td className="px-4 py-3 font-mono-id text-xs">
                    {run.status === "completed"
                      ? `${run.verdict_counts.supported ?? 0}✓ ${run.verdict_counts.disputed ?? 0}◐ ${run.verdict_counts.unverified ?? 0}○`
                      : "—"}
                  </td>
                  <td className="px-4 py-3 text-xs">
                    {run.total_tokens.toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-xs">
                    {formatCost(run.total_cost_usd)}
                  </td>
                  <td className="px-4 py-3 text-xs">
                    {formatDuration(run.total_latency_seconds)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
