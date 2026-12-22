"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  CircleDashed,
  Contrast,
  Loader2,
} from "lucide-react";
import {
  apiFetch,
  formatCost,
  formatDuration,
  type DocumentItem,
  type RunSummary,
} from "@/lib/api";

export default function NewResearchPage() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [useWeb, setUseWeb] = useState(true);
  const [useDocs, setUseDocs] = useState(true);
  const [maxCost, setMaxCost] = useState(1.0);
  const [maxSeconds, setMaxSeconds] = useState(240);
  const [maxIterations, setMaxIterations] = useState(2);
  const [mode, setMode] = useState<"live" | "fixture">("live");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [recentRuns, setRecentRuns] = useState<RunSummary[]>([]);
  const [docCount, setDocCount] = useState<number | null>(null);

  useEffect(() => {
    apiFetch<{ runs: RunSummary[] }>("/api/research?limit=5")
      .then((res) => setRecentRuns(res.runs))
      .catch(() => setRecentRuns([]));
    apiFetch<{ documents: DocumentItem[]; available: boolean }>(
      "/api/documents",
    )
      .then((res) => setDocCount(res.available ? res.documents.length : null))
      .catch(() => setDocCount(null));
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    if (question.trim().length < 5) {
      setError("Please enter a research question (at least 5 characters).");
      return;
    }
    if (!useWeb && !useDocs) {
      setError("Select at least Web or Document library.");
      return;
    }
    setSubmitting(true);
    try {
      const created = await apiFetch<RunSummary>("/api/research", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: question.trim(),
          use_web: useWeb,
          use_documents: useDocs,
          mode,
          model: mode === "live" ? "verilens-fast" : undefined,
          limits: {
            max_cost_usd: maxCost,
            max_wall_seconds: maxSeconds,
            max_iterations: maxIterations,
          },
        }),
      });
      router.push(`/runs/${created.run_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not start run.");
      setSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl px-5 py-10 sm:px-8 sm:py-14">
      <header className="mb-8">
        <h1 className="font-editorial text-3xl font-semibold tracking-tight text-[var(--ink)] sm:text-4xl">
          Ask a research question
        </h1>
        <p className="mt-2 max-w-2xl text-[15px] leading-relaxed text-[var(--ink-muted)]">
          VeriLens plans bounded searches, checks every atomic claim against
          independent origins, and keeps disputed or unverified claims visible
          in the full ledger.
        </p>
      </header>

      <form
        onSubmit={handleSubmit}
        className="rounded-lg border border-[var(--rule)] bg-white p-5 sm:p-6"
      >
        <label
          htmlFor="research-question"
          className="block text-xs font-medium text-[var(--ink-muted)]"
        >
          Research question
        </label>
        <textarea
          id="research-question"
          rows={3}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="How many bytes are in one mebibyte (MiB) compared to one megabyte (MB)?"
          className="font-editorial mt-2 w-full resize-none border-0 bg-transparent text-xl leading-snug text-[var(--ink)] placeholder:text-gray-400 focus:outline-none sm:text-2xl"
        />

        <div className="mt-5 flex flex-wrap items-center justify-between gap-4 border-t border-[var(--rule)] pt-4">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <label className="flex items-center gap-2 text-[var(--ink)]">
              <input
                type="checkbox"
                checked={useWeb}
                onChange={(e) => setUseWeb(e.target.checked)}
                className="h-4 w-4 rounded border-[var(--rule)] accent-[var(--ink)]"
              />
              Web
            </label>
            <label className="flex items-center gap-2 text-[var(--ink)]">
              <input
                type="checkbox"
                checked={useDocs}
                onChange={(e) => setUseDocs(e.target.checked)}
                className="h-4 w-4 rounded border-[var(--rule)] accent-[var(--ink)]"
              />
              <span>
                Document library{" "}
                <span className="text-xs text-[var(--ink-muted)]">
                  ({docCount !== null ? `${docCount} indexed` : "unavailable"})
                </span>
              </span>
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label className="flex items-center gap-1.5 rounded border border-[var(--rule)] bg-[var(--chrome)] px-2 py-1">
              <span className="text-[var(--ink-muted)]">Budget $</span>
              <input
                type="number"
                min={0.1}
                max={25}
                step={0.1}
                value={maxCost}
                onChange={(e) => setMaxCost(Number(e.target.value))}
                className="w-12 bg-transparent font-medium focus:outline-none"
                aria-label="Maximum cost in USD"
              />
            </label>
            <label className="flex items-center gap-1.5 rounded border border-[var(--rule)] bg-[var(--chrome)] px-2 py-1">
              <span className="text-[var(--ink-muted)]">Limit s</span>
              <input
                type="number"
                min={30}
                max={900}
                step={30}
                value={maxSeconds}
                onChange={(e) => setMaxSeconds(Number(e.target.value))}
                className="w-14 bg-transparent font-medium focus:outline-none"
                aria-label="Maximum wall time in seconds"
              />
            </label>
            <label className="flex items-center gap-1.5 rounded border border-[var(--rule)] bg-[var(--chrome)] px-2 py-1">
              <span className="text-[var(--ink-muted)]">Rounds</span>
              <input
                type="number"
                min={1}
                max={5}
                value={maxIterations}
                onChange={(e) => setMaxIterations(Number(e.target.value))}
                className="w-10 bg-transparent font-medium focus:outline-none"
                aria-label="Maximum follow-up rounds"
              />
            </label>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value as "live" | "fixture")}
              aria-label="Execution mode"
              className="rounded border border-[var(--rule)] bg-[var(--chrome)] px-2 py-1 font-medium text-[var(--ink)] focus:outline-none"
            >
              <option value="live">Live pipeline</option>
              <option value="fixture">Fixture preview</option>
            </select>
          </div>
        </div>

        {error && (
          <p
            role="alert"
            className="mt-3 rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800"
          >
            {error}
          </p>
        )}

        <div className="mt-4 flex justify-end">
          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-md bg-[var(--ink)] px-4 py-2 text-sm font-medium text-white transition hover:opacity-90 disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[var(--accent)]"
          >
            {submitting ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
                Starting…
              </>
            ) : (
              <>
                Start research
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </>
            )}
          </button>
        </div>
      </form>

      {/* Verdict Legend */}
      <section aria-labelledby="legend-heading" className="mt-10">
        <h2
          id="legend-heading"
          className="text-xs font-medium text-[var(--ink-muted)]"
        >
          How each claim in a report is labelled
        </h2>
        <div className="mt-3 grid gap-4 border-t border-[var(--rule)] pt-4 sm:grid-cols-3">
          <div>
            <div className="flex items-center gap-1.5 text-sm font-semibold text-[var(--supported)]">
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              Supported
            </div>
            <p className="font-editorial claim-supported mt-1 inline-block text-sm text-[var(--ink)]">
              Solid underline in the report
            </p>
            <p className="mt-1.5 text-xs leading-relaxed text-[var(--ink-muted)]">
              At least two independent origins corroborate the claim with no
              unresolved contradiction.
            </p>
          </div>
          <div>
            <div className="flex items-center gap-1.5 text-sm font-semibold text-[var(--disputed)]">
              <Contrast className="h-4 w-4" aria-hidden="true" />
              Disputed
            </div>
            <p className="font-editorial claim-disputed mt-1 inline-block text-sm text-[var(--ink)]">
              Wavy underline in the report
            </p>
            <p className="mt-1.5 text-xs leading-relaxed text-[var(--ink-muted)]">
              Credible sources contradict the claim or disagree on key facts.
            </p>
          </div>
          <div>
            <div className="flex items-center gap-1.5 text-sm font-semibold text-[var(--unverified)]">
              <CircleDashed className="h-4 w-4" aria-hidden="true" />
              Unverified
            </div>
            <p className="font-editorial claim-unverified mt-1 inline-block text-sm text-[var(--ink)]">
              Dotted underline in the report
            </p>
            <p className="mt-1.5 text-xs leading-relaxed text-[var(--ink-muted)]">
              Fewer than two independent origins or insufficient matching
              evidence.
            </p>
          </div>
        </div>
      </section>

      {/* Recent Runs */}
      <section className="mt-10">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-medium text-[var(--ink-muted)]">
            Recent runs
          </h2>
          <Link
            href="/runs"
            className="text-xs font-medium text-[var(--accent)] hover:underline"
          >
            See all runs
          </Link>
        </div>
        <div className="mt-2 overflow-x-auto border-t border-[var(--rule)]">
          {recentRuns.length === 0 ? (
            <p className="py-6 text-sm text-[var(--ink-muted)]">
              No runs recorded yet. Start a live or fixture research run above.
            </p>
          ) : (
            <table className="w-full min-w-[560px] text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--rule)] text-xs text-[var(--ink-muted)]">
                  <th className="py-2.5 pr-4 font-medium">Question</th>
                  <th className="py-2.5 pr-4 font-medium">Result</th>
                  <th className="py-2.5 pr-4 font-medium">Cost</th>
                  <th className="py-2.5 pr-4 font-medium">Time</th>
                  <th className="py-2.5 font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {recentRuns.map((run) => (
                  <tr
                    key={run.run_id}
                    className="border-b border-[var(--rule)] hover:bg-white"
                  >
                    <td className="py-3 pr-4">
                      <Link
                        href={`/runs/${run.run_id}`}
                        className="font-medium text-[var(--ink)] hover:text-[var(--accent)]"
                      >
                        {run.question}
                      </Link>
                      {run.mode === "fixture" && (
                        <span className="ml-2 rounded bg-[var(--unverified-bg)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--unverified)]">
                          FIXTURE
                        </span>
                      )}
                    </td>
                    <td className="py-3 pr-4 font-mono-id text-xs text-[var(--ink-muted)]">
                      {run.status === "completed"
                        ? `${run.verdict_counts.supported ?? 0}✓ ${run.verdict_counts.disputed ?? 0}◐ ${run.verdict_counts.unverified ?? 0}○`
                        : "—"}
                    </td>
                    <td className="py-3 pr-4 text-xs text-[var(--ink-muted)]">
                      {formatCost(run.total_cost_usd)}
                    </td>
                    <td className="py-3 pr-4 text-xs text-[var(--ink-muted)]">
                      {formatDuration(run.total_latency_seconds)}
                    </td>
                    <td className="py-3 text-xs capitalize text-[var(--ink-muted)]">
                      {run.status}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </section>
    </div>
  );
}
