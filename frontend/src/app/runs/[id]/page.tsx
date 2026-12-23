"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  ExternalLink,
  Loader2,
  X,
} from "lucide-react";
import {
  API_BASE,
  apiFetch,
  formatCost,
  formatDuration,
  type ClaimVerdict,
  type ResearchReport,
  type RunEventItem,
  type RunSummary,
  type Verdict,
} from "@/lib/api";
import { VerdictBadge } from "@/components/VerdictBadge";

type TabKey = "report" | "claims" | "sources" | "trace";

function claimUnderlineClass(verdict: Verdict, active: boolean): string {
  const base =
    verdict === "supported"
      ? "claim-supported"
      : verdict === "disputed"
        ? "claim-disputed"
        : "claim-unverified";
  return active ? `${base} claim-active` : base;
}

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;

  const [summary, setSummary] = useState<RunSummary | null>(null);
  const [events, setEvents] = useState<RunEventItem[]>([]);
  const [report, setReport] = useState<ResearchReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<TabKey>("report");
  const [selectedClaimId, setSelectedClaimId] = useState<string | null>(null);
  const [verdictFilter, setVerdictFilter] = useState<"all" | Verdict>("all");
  const [claimQuery, setClaimQuery] = useState("");
  const [expandedClaims, setExpandedClaims] = useState<Set<string>>(new Set());
  const [snapshotJson, setSnapshotJson] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let eventSource: EventSource | null = null;

    async function load() {
      try {
        const data = await apiFetch<RunSummary & { events: RunEventItem[] }>(
          `/api/research/${runId}`,
        );
        if (!active) return;
        setSummary(data);
        setEvents(data.events ?? []);

        if (data.status === "completed") {
          const rep = await apiFetch<ResearchReport>(
            `/api/research/${runId}/report`,
          );
          if (!active) return;
          setReport(rep);
          if (rep.claim_ledger.length > 0) {
            setSelectedClaimId(rep.claim_ledger[0].claim_id);
          }
          return;
        }

        if (data.status === "failed" || data.status === "budget_stopped") {
          return;
        }

        const lastId =
          data.events && data.events.length > 0
            ? data.events[data.events.length - 1].event_id
            : 0;
        eventSource = new EventSource(
          `${API_BASE}/api/research/${runId}/events?after=${lastId}`,
        );

        const pushEvent = (e: MessageEvent, type: string) => {
          try {
            const payload = JSON.parse(e.data) as Record<string, unknown>;
            const idNum = Number(e.lastEventId) || Date.now();
            setEvents((prev) =>
              prev.some((item) => item.event_id === idNum)
                ? prev
                : [...prev, { event_id: idNum, event_type: type, payload }],
            );
          } catch {
            // ignore malformed event chunk
          }
        };

        eventSource.addEventListener("stage", (e) => pushEvent(e, "stage"));
        eventSource.addEventListener("run", (e) => pushEvent(e, "run"));
        eventSource.addEventListener("error", (e) => {
          if (e instanceof MessageEvent) pushEvent(e, "error");
        });
        eventSource.addEventListener("done", async (e) => {
          pushEvent(e, "done");
          eventSource?.close();
          try {
            const [updated, rep] = await Promise.all([
              apiFetch<RunSummary>(`/api/research/${runId}`),
              apiFetch<ResearchReport>(`/api/research/${runId}/report`),
            ]);
            if (!active) return;
            setSummary(updated);
            setReport(rep);
            if (rep.claim_ledger.length > 0) {
              setSelectedClaimId(rep.claim_ledger[0].claim_id);
            }
          } catch (err) {
            if (active) {
              setError(
                err instanceof Error ? err.message : "Could not load report.",
              );
            }
          }
        });
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Could not load run.");
        }
      }
    }

    load();
    return () => {
      active = false;
      eventSource?.close();
    };
  }, [runId]);

  const selectedClaim: ClaimVerdict | null = useMemo(() => {
    if (!report || !selectedClaimId) return null;
    return (
      report.claim_ledger.find((c) => c.claim_id === selectedClaimId) ?? null
    );
  }, [report, selectedClaimId]);

  const filteredClaims = useMemo(() => {
    if (!report) return [];
    return report.claim_ledger.filter((c) => {
      if (verdictFilter !== "all" && c.verdict !== verdictFilter) return false;
      if (
        claimQuery.trim() &&
        !c.claim_text.toLowerCase().includes(claimQuery.trim().toLowerCase())
      ) {
        return false;
      }
      return true;
    });
  }, [report, verdictFilter, claimQuery]);

  async function openSnapshot(snapshotPath: string | null) {
    if (!snapshotPath) return;
    const filename = snapshotPath.split(/[\\/]/).pop();
    if (!filename) return;
    try {
      const data = await apiFetch<Record<string, unknown>>(
        `/api/snapshots/${encodeURIComponent(filename)}`,
      );
      setSnapshotJson(JSON.stringify(data, null, 2));
    } catch (err) {
      setSnapshotJson(
        `Snapshot unavailable: ${err instanceof Error ? err.message : "error"}`,
      );
    }
  }

  function toggleClaimRow(id: string) {
    setExpandedClaims((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (error) {
    return (
      <div className="mx-auto max-w-3xl px-6 py-12">
        <p className="rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {error}
        </p>
        <Link
          href="/"
          className="mt-4 inline-block text-sm text-[var(--accent)] hover:underline"
        >
          ← Back to new research
        </Link>
      </div>
    );
  }

  if (!summary) {
    return (
      <div className="mx-auto max-w-4xl px-6 py-12 text-sm text-[var(--ink-muted)]">
        <Loader2 className="mr-2 inline h-4 w-4 animate-spin" />
        Loading research run…
      </div>
    );
  }

  const isRunning = summary.status === "pending" || summary.status === "running";

  return (
    <div className="mx-auto max-w-6xl px-5 py-8 sm:px-8">
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-[var(--ink-muted)]">
        <Link href="/runs" className="hover:text-[var(--ink)]">
          Research runs
        </Link>
        <span>/</span>
        <span className="font-mono-id">{summary.run_id.slice(0, 8)}</span>
        {summary.mode === "fixture" && (
          <span className="rounded bg-[var(--unverified-bg)] px-1.5 py-0.5 text-[10px] font-semibold text-[var(--unverified)]">
            FIXTURE PREVIEW
          </span>
        )}
      </div>

      <div className="flex flex-wrap items-start justify-between gap-4">
        <h1 className="font-editorial max-w-3xl text-2xl font-semibold leading-tight text-[var(--ink)] sm:text-3xl">
          {summary.question}
        </h1>
        {report?.trace_url && (
          <a
            href={report.trace_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded border border-[var(--rule)] bg-white px-3 py-1.5 text-xs font-medium text-[var(--ink)] hover:border-[var(--ink)]"
          >
            Open trace in Langfuse
            <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
          </a>
        )}
      </div>

      {/* Live Progress View */}
      {isRunning && (
        <section className="mt-6 rounded-lg border border-[var(--rule)] bg-white p-5">
          <div className="flex items-center gap-2 text-sm font-medium text-[var(--accent)]">
            <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
            Live agent execution in progress (streaming via SSE)
          </div>
          <ol className="mt-4 space-y-2.5 border-l-2 border-[var(--rule)] pl-4">
            {events.map((ev) => {
              const stage = String(ev.payload.stage ?? ev.event_type);
              const status = String(ev.payload.status ?? "");
              const round = ev.payload.round ? `round ${ev.payload.round}` : "";
              const claimText = ev.payload.claim_text
                ? String(ev.payload.claim_text)
                : "";
              return (
                <li key={ev.event_id} className="text-sm">
                  <span className="font-medium capitalize text-[var(--ink)]">
                    {stage.replace("_", " ")}
                  </span>{" "}
                  {round && (
                    <span className="text-xs text-[var(--ink-muted)]">
                      ({round})
                    </span>
                  )}
                  <span className="ml-2 rounded bg-[var(--chrome)] px-1.5 py-0.5 font-mono-id text-[11px] text-[var(--ink-muted)]">
                    {status}
                  </span>
                  {claimText && (
                    <div className="mt-0.5 text-xs text-[var(--ink-muted)]">
                      {claimText}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        </section>
      )}

      {summary.status === "failed" && (
        <p className="mt-6 rounded border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {summary.error_message ?? "This research run failed."}
        </p>
      )}

      {/* Completed Report */}
      {report && (
        <>
          <div className="mt-6 grid grid-cols-2 gap-4 border-y border-[var(--rule)] py-4 sm:grid-cols-4">
            <div>
              <div className="text-xs text-[var(--ink-muted)]">
                {report.claim_ledger.length} claims checked
              </div>
              <div className="mt-1 flex flex-wrap gap-2 text-xs font-medium">
                <span className="text-[var(--supported)]">
                  {report.verdict_counts.supported ?? 0} supported
                </span>
                <span className="text-[var(--disputed)]">
                  {report.verdict_counts.disputed ?? 0} disputed
                </span>
                <span className="text-[var(--unverified)]">
                  {report.verdict_counts.unverified ?? 0} unverified
                </span>
              </div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Sources</div>
              <div className="mt-1 text-lg font-semibold text-[var(--ink)]">
                {report.sources.length}
              </div>
              <div className="text-[11px] text-[var(--ink-muted)]">
                {report.independent_origins_total} unique publishers
              </div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">
                Model inference cost
              </div>
              <div className="mt-1 text-base font-semibold text-[var(--ink)]">
                {report.total_cost_usd === null
                  ? "Unavailable — local"
                  : formatCost(report.total_cost_usd)}
              </div>
              <div className="text-[11px] text-[var(--ink-muted)]">
                {report.total_tokens.toLocaleString()} tokens · $0.00 API spend
              </div>
            </div>
            <div>
              <div className="text-xs text-[var(--ink-muted)]">Time</div>
              <div className="mt-1 text-lg font-semibold text-[var(--ink)]">
                {formatDuration(report.total_latency_seconds)}
              </div>
              <div className="text-[11px] text-[var(--ink-muted)]">
                {report.iterations_used} round(s) ·{" "}
                {!report.citation_validation_passed
                  ? "citation check FAIL"
                  : report.citations.length === 0
                    ? "no verified citations to check"
                    : "citation check PASS"}
              </div>
            </div>
          </div>

          {/* Tabs */}
          <div
            role="tablist"
            aria-label="Report sections"
            className="mt-5 flex gap-5 border-b border-[var(--rule)] text-sm"
          >
            {(
              [
                ["report", "Report"],
                ["claims", `Claims ${report.claim_ledger.length}`],
                ["sources", `Sources ${report.sources.length}`],
                ["trace", "Trace & cost"],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                type="button"
                aria-selected={tab === key}
                onClick={() => setTab(key)}
                className={`-mb-px border-b-2 pb-2.5 font-medium transition ${
                  tab === key
                    ? "border-[var(--ink)] text-[var(--ink)]"
                    : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* REPORT TAB */}
          {tab === "report" && (
            <div className="mt-6 grid gap-8 lg:grid-cols-[1fr_340px]">
              <article className="max-w-2xl space-y-8">
                <section>
                  <h2 className="font-editorial text-xl font-semibold text-[var(--ink)]">
                    Verified findings
                  </h2>
                  {report.verified_findings.length === 0 ? (
                    <p className="mt-2 text-sm leading-relaxed text-[var(--ink-muted)]">
                      No claim met the two-independent-origin corroboration
                      threshold. All extracted claims remain below under{" "}
                      <em>Where evidence is thin</em> so uncertainty is never
                      hidden.
                    </p>
                  ) : (
                    <div className="mt-3 space-y-3">
                      {report.verified_findings.map((vf) => (
                        <p
                          key={vf.claim_id}
                          className="font-editorial text-[17px] leading-relaxed"
                        >
                          <button
                            type="button"
                            onClick={() => setSelectedClaimId(vf.claim_id)}
                            className={`cursor-pointer text-left ${claimUnderlineClass(
                              "supported",
                              selectedClaimId === vf.claim_id,
                            )}`}
                          >
                            {vf.text}
                          </button>{" "}
                          {vf.citation_ids.map((cid) => (
                            <sup
                              key={cid}
                              className="font-mono-id ml-1 text-[11px] font-medium text-[var(--accent)]"
                            >
                              [{cid}]
                            </sup>
                          ))}
                        </p>
                      ))}
                    </div>
                  )}
                </section>

                <section>
                  <h2 className="font-editorial text-xl font-semibold text-[var(--ink)]">
                    Where evidence is thin
                  </h2>
                  <p className="mt-1 text-xs text-[var(--ink-muted)]">
                    Disputed and unverified claims are retained here rather than
                    discarded. Select any claim to inspect its evidence.
                  </p>
                  <div className="mt-3 space-y-3">
                    {report.claim_ledger
                      .filter((c) => c.verdict !== "supported")
                      .map((c) => (
                        <p
                          key={c.claim_id}
                          className="font-editorial text-[16px] leading-relaxed"
                        >
                          <button
                            type="button"
                            onClick={() => setSelectedClaimId(c.claim_id)}
                            className={`cursor-pointer text-left ${claimUnderlineClass(
                              c.verdict,
                              selectedClaimId === c.claim_id,
                            )}`}
                          >
                            {c.claim_text}
                          </button>{" "}
                          <span className="ml-1 inline-block align-middle">
                            <VerdictBadge verdict={c.verdict} />
                          </span>
                        </p>
                      ))}
                  </div>
                </section>

                {report.limitations.length > 0 && (
                  <section className="border-t border-[var(--rule)] pt-5">
                    <h2 className="text-xs font-semibold uppercase tracking-wide text-[var(--ink-muted)]">
                      Limitations of this report
                    </h2>
                    <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-[var(--ink-muted)]">
                      {report.limitations.map((lim, i) => (
                        <li key={i}>{lim}</li>
                      ))}
                    </ul>
                  </section>
                )}
              </article>

              {/* Desktop Claim Evidence Inspector */}
              <aside
                aria-label="Claim evidence inspector"
                className="h-fit rounded-lg border border-[var(--rule)] bg-white p-5 lg:sticky lg:top-6"
              >
                {selectedClaim ? (
                  <InspectorBody
                    claim={selectedClaim}
                    onOpenSnapshot={openSnapshot}
                  />
                ) : (
                  <p className="text-sm text-[var(--ink-muted)]">
                    Select any underlined claim in the report to inspect its
                    evidence, confidence breakdown, and source independence.
                  </p>
                )}
              </aside>
            </div>
          )}

          {/* CLAIMS LEDGER TAB */}
          {tab === "claims" && (
            <section className="mt-6">
              <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex flex-wrap gap-1.5 text-xs">
                  {(["all", "supported", "disputed", "unverified"] as const).map(
                    (f) => (
                      <button
                        key={f}
                        type="button"
                        onClick={() => setVerdictFilter(f)}
                        className={`rounded-md border px-2.5 py-1 font-medium capitalize ${
                          verdictFilter === f
                            ? "border-[var(--ink)] bg-[var(--ink)] text-white"
                            : "border-[var(--rule)] bg-white text-[var(--ink-muted)]"
                        }`}
                      >
                        {f}
                      </button>
                    ),
                  )}
                </div>
                <input
                  type="search"
                  value={claimQuery}
                  onChange={(e) => setClaimQuery(e.target.value)}
                  placeholder="Find a claim…"
                  aria-label="Search claims"
                  className="rounded-md border border-[var(--rule)] bg-white px-3 py-1.5 text-sm focus:border-[var(--accent)] focus:outline-none"
                />
              </div>

              <div className="overflow-x-auto rounded-lg border border-[var(--rule)] bg-white">
                <table className="w-full min-w-[680px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-[var(--rule)] bg-[var(--chrome)] text-xs text-[var(--ink-muted)]">
                      <th className="px-4 py-2.5 font-medium">Claim</th>
                      <th className="px-4 py-2.5 font-medium">Verdict</th>
                      <th className="px-4 py-2.5 font-medium">Evidence score</th>
                      <th className="px-4 py-2.5 font-medium">Origins</th>
                      <th className="px-4 py-2.5 font-medium">Round</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filteredClaims.map((c) => {
                      const open = expandedClaims.has(c.claim_id);
                      return (
                        <tr
                          key={c.claim_id}
                          className="border-b border-[var(--rule)] last:border-b-0 align-top"
                        >
                          <td className="px-4 py-3">
                            <button
                              type="button"
                              onClick={() => toggleClaimRow(c.claim_id)}
                              className="flex items-start gap-2 text-left font-medium text-[var(--ink)]"
                            >
                              {open ? (
                                <ChevronDown className="mt-0.5 h-4 w-4 shrink-0" />
                              ) : (
                                <ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />
                              )}
                              <span>{c.claim_text}</span>
                            </button>
                            {open && (
                              <div className="mt-3 pl-6 text-xs text-[var(--ink-muted)]">
                                <p className="mb-2 text-[var(--ink)]">
                                  {c.verdict_reason}
                                </p>
                                <p className="mb-2">{c.independence_notes}</p>
                                {c.supporting_evidence.length > 0 && (
                                  <div className="mt-2 space-y-1.5">
                                    <div className="font-semibold text-[var(--supported)]">
                                      Supporting ({c.supporting_evidence.length})
                                    </div>
                                    {c.supporting_evidence.map((ev) => (
                                      <blockquote
                                        key={ev.passage_id}
                                        className="border-l-2 border-[var(--supported)] bg-[var(--supported-bg)]/40 px-2.5 py-1.5"
                                      >
                                        “{ev.excerpt}” — {ev.publisher}
                                      </blockquote>
                                    ))}
                                  </div>
                                )}
                                {c.contradicting_evidence.length > 0 && (
                                  <div className="mt-2 space-y-1.5">
                                    <div className="font-semibold text-[var(--disputed)]">
                                      Contradicting (
                                      {c.contradicting_evidence.length})
                                    </div>
                                    {c.contradicting_evidence.map((ev) => (
                                      <blockquote
                                        key={ev.passage_id}
                                        className="border-l-2 border-[var(--disputed)] bg-[var(--disputed-bg)]/40 px-2.5 py-1.5"
                                      >
                                        “{ev.excerpt}” — {ev.publisher}
                                      </blockquote>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <VerdictBadge verdict={c.verdict} />
                          </td>
                          <td className="px-4 py-3 font-mono-id text-xs">
                            {c.confidence.score.toFixed(2)}
                          </td>
                          <td className="px-4 py-3 font-mono-id text-xs">
                            {c.independent_origin_count}
                          </td>
                          <td className="px-4 py-3 font-mono-id text-xs">
                            {c.verification_round}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          )}

          {/* SOURCES TAB */}
          {tab === "sources" && (
            <section className="mt-6 grid gap-3">
              {report.citations.map((cit) => (
                <div
                  key={cit.citation_id}
                  className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-[var(--rule)] bg-white p-4"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-mono-id rounded bg-[var(--chrome)] px-1.5 py-0.5 text-xs font-medium">
                        {cit.citation_id}
                      </span>
                      <span className="font-medium text-[var(--ink)]">
                        {cit.title}
                      </span>
                    </div>
                    <div className="mt-1 break-all text-xs text-[var(--ink-muted)]">
                      {cit.publisher} · {cit.origin_type} ·{" "}
                      {cit.url.startsWith("http") ? (
                        <a
                          href={cit.url}
                          target="_blank"
                          rel="noreferrer"
                          className="text-[var(--accent)] hover:underline"
                        >
                          {cit.url}
                        </a>
                      ) : (
                        <span className="font-mono-id">{cit.url}</span>
                      )}
                    </div>
                  </div>
                  {cit.snapshot_path && (
                    <button
                      type="button"
                      onClick={() => openSnapshot(cit.snapshot_path)}
                      className="rounded border border-[var(--rule)] px-2.5 py-1 text-xs font-medium hover:border-[var(--ink)]"
                    >
                      Inspect snapshot
                    </button>
                  )}
                </div>
              ))}
            </section>
          )}

          {/* TRACE & COST TAB */}
          {tab === "trace" && (
            <section className="mt-6 space-y-6">
              <div className="rounded-lg border border-[var(--rule)] bg-white p-5">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <div className="text-xs text-[var(--ink-muted)]">
                      Trace ID & models
                    </div>
                    <div className="font-mono-id mt-1 text-xs text-[var(--ink)]">
                      {report.trace_id ?? "unavailable"} ·{" "}
                      {report.models_used.join(", ")}
                    </div>
                  </div>
                  {report.trace_url && (
                    <a
                      href={report.trace_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1.5 rounded bg-[var(--ink)] px-3 py-1.5 text-xs font-medium text-white"
                    >
                      Open in Langfuse
                      <ExternalLink className="h-3.5 w-3.5" />
                    </a>
                  )}
                </div>
                {report.cost_unavailable_count > 0 && (
                  <div className="mt-3 grid gap-2 border-t border-[var(--rule)] pt-3 text-xs text-[var(--ink-muted)] sm:grid-cols-3">
                    <div>
                      External API spend:{" "}
                      <strong className="text-[var(--ink)]">$0.00</strong>
                    </div>
                    <div>
                      Model inference cost:{" "}
                      <strong className="text-[var(--ink)]">
                        Unavailable — local inference
                      </strong>
                    </div>
                    <div>
                      Total tokens:{" "}
                      <strong className="font-mono-id text-[var(--ink)]">
                        {report.total_tokens.toLocaleString()}
                      </strong>{" "}
                      ({report.cost_unavailable_count} call(s) unreported)
                    </div>
                  </div>
                )}
              </div>

              <div className="overflow-x-auto rounded-lg border border-[var(--rule)] bg-white">
                <table className="w-full min-w-[600px] text-left text-sm">
                  <thead>
                    <tr className="border-b border-[var(--rule)] bg-[var(--chrome)] text-xs text-[var(--ink-muted)]">
                      <th className="px-4 py-2.5 font-medium">Step</th>
                      <th className="px-4 py-2.5 font-medium">Round</th>
                      <th className="px-4 py-2.5 font-medium">Status</th>
                      <th className="px-4 py-2.5 font-medium">Tokens</th>
                      <th className="px-4 py-2.5 font-medium">Cost</th>
                      <th className="px-4 py-2.5 font-medium">Latency</th>
                      <th className="px-4 py-2.5 font-medium">Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.agent_metrics.map((m, i) => (
                      <tr
                        key={`${m.agent}-${m.round_number}-${i}`}
                        className="border-b border-[var(--rule)] last:border-b-0"
                      >
                        <td className="px-4 py-2.5 font-medium">{m.agent}</td>
                        <td className="px-4 py-2.5 font-mono-id text-xs">
                          {m.round_number}
                        </td>
                        <td className="px-4 py-2.5 text-xs capitalize">
                          {m.status}
                          {m.fallback_used ? " (fallback)" : ""}
                        </td>
                        <td className="px-4 py-2.5 font-mono-id text-xs">
                          {m.tokens.toLocaleString()}
                        </td>
                        <td className="px-4 py-2.5 text-xs">
                          {formatCost(m.cost_usd)}
                        </td>
                        <td className="px-4 py-2.5 font-mono-id text-xs">
                          {formatDuration(m.latency_seconds)}
                        </td>
                        <td className="px-4 py-2.5 text-xs text-[var(--ink-muted)]">
                          {m.note}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}

      {/* Snapshot Modal */}
      {snapshotJson && (
        <div
          role="dialog"
          aria-modal="true"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
        >
          <div className="max-h-[80vh] w-full max-w-2xl overflow-auto rounded-lg bg-white p-5 shadow-xl">
            <div className="mb-3 flex items-center justify-between">
              <h3 className="text-sm font-semibold">Saved source snapshot</h3>
              <button
                type="button"
                onClick={() => setSnapshotJson(null)}
                aria-label="Close snapshot"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <pre className="font-mono-id whitespace-pre-wrap break-words rounded bg-[var(--chrome)] p-3 text-xs">
              {snapshotJson}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}

function InspectorBody({
  claim,
  onOpenSnapshot,
}: {
  claim: ClaimVerdict;
  onOpenSnapshot: (path: string | null) => void;
}) {
  const b = claim.confidence;
  const rows: [string, number][] = [
    ["Relevance", b.relevance],
    ["Source credibility", b.credibility],
    ["Independence", b.independence],
    ["Agreement", b.agreement],
    ["Contradiction penalty", b.contradiction_penalty],
    ["Qualifier coverage", b.qualifier_coverage],
  ];

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <span className="font-mono-id text-xs text-[var(--ink-muted)]">
          {claim.claim_id}
        </span>
        <VerdictBadge verdict={claim.verdict} />
      </div>
      <p className="font-editorial text-[15px] leading-snug text-[var(--ink)]">
        {claim.claim_text}
      </p>
      <p className="text-xs leading-relaxed text-[var(--ink-muted)]">
        {claim.verdict_reason}
      </p>

      <div className="border-t border-[var(--rule)] pt-3">
        <div className="flex items-baseline justify-between">
          <span className="text-xs font-semibold">Evidence score</span>
          <span className="font-mono-id text-sm font-semibold">
            {b.score.toFixed(2)}
          </span>
        </div>
        <p className="mt-1 text-[11px] text-[var(--ink-muted)]">
          Heuristic weighted score — not a calibrated probability of truth.
        </p>
        <div className="mt-2.5 space-y-1.5">
          {rows.map(([label, val]) => (
            <div key={label} className="text-xs">
              <div className="flex justify-between text-[var(--ink-muted)]">
                <span>{label}</span>
                <span className="font-mono-id">{val.toFixed(2)}</span>
              </div>
              <div className="mt-0.5 h-1 rounded bg-[var(--chrome)]">
                <div
                  className="h-1 rounded bg-[var(--ink)]"
                  style={{ width: `${Math.round(val * 100)}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="border-t border-[var(--rule)] pt-3 text-xs">
        <div className="font-semibold">Evidence</div>
        <p className="mt-1 text-[var(--ink-muted)]">
          {claim.independence_notes}
        </p>
        {claim.supporting_evidence.map((ev) => (
          <div
            key={ev.passage_id}
            className="mt-2 rounded border border-[var(--rule)] bg-[var(--paper)] p-2.5"
          >
            <div className="font-semibold text-[var(--supported)]">Supports</div>
            <p className="mt-1 italic text-[var(--ink)]">“{ev.excerpt}”</p>
            <div className="mt-1 flex items-center justify-between text-[11px] text-[var(--ink-muted)]">
              <span>{ev.publisher}</span>
              {ev.snapshot_path && (
                <button
                  type="button"
                  onClick={() => onOpenSnapshot(ev.snapshot_path)}
                  className="text-[var(--accent)] hover:underline"
                >
                  Open snapshot
                </button>
              )}
            </div>
          </div>
        ))}
        {claim.contradicting_evidence.map((ev) => (
          <div
            key={ev.passage_id}
            className="mt-2 rounded border border-[var(--rule)] bg-[var(--disputed-bg)]/40 p-2.5"
          >
            <div className="font-semibold text-[var(--disputed)]">
              Contradicts
            </div>
            <p className="mt-1 italic text-[var(--ink)]">“{ev.excerpt}”</p>
            <div className="mt-1 text-[11px] text-[var(--ink-muted)]">
              {ev.publisher}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
