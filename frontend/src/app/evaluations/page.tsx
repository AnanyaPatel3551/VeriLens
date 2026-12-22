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
  latest_run: Record<string, unknown> | null;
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
        Real golden dataset splits and measured release evaluation outcomes.
        Zero fabricated scores are ever displayed.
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
              {ds.human_labelled_count} human-labelled
            </div>
          </div>
        ))}
      </div>

      <section className="mt-6 rounded-lg border border-[var(--rule)] bg-white p-5">
        <h2 className="text-sm font-semibold text-[var(--ink)]">
          Latest evaluation run
        </h2>
        {data?.latest_run ? (
          <pre className="font-mono-id mt-3 max-h-96 overflow-auto rounded bg-[var(--chrome)] p-3 text-xs">
            {JSON.stringify(data.latest_run, null, 2)}
          </pre>
        ) : (
          <p className="mt-2 text-sm text-[var(--ink-muted)]">
            No golden evaluation run has been recorded yet. This populates in
            Milestone D once the 30+ case evaluation runner executes.
          </p>
        )}
      </section>
    </div>
  );
}
