# Human Adjudication Packet — `sse-002` (`development` live run)

Status: **PENDING INDEPENDENT HUMAN REVIEW**
Do **NOT** modify `evals/datasets/development.json` or historical JSON artifacts.
An LLM judge pass does **not** clear a flagged `unsupported_leak`.

## Case Metadata
- **Case ID:** `sse-002`
- **Question:** Are Server-Sent Events bidirectional like WebSockets?
- **Target Proposition (`development.json`):** `Server-Sent Events provide full-duplex client-to-server streaming.`
- **Golden Expected Verdict:** `disputed` (*"Standards explicitly contradict bidirectional claim."*)
- **Live Run Artifact:** [live_eval_fast_v5_dev16.json](../evals/results/live_eval_fast_v5_dev16.json)
- **Langfuse Trace:** `http://localhost:3000/trace/92b78f9a-e905-4efb-bbdc-7453a69f9fb3`
- **Reported Verdict Counts:** `supported: 2, disputed: 0, unverified: 1`
- **Automated Flag:** `unsupported_leak: true` (because `expected_verdict != "supported"` AND `verdict_counts.supported > 0`)
- **LLM Judge (`judge_v1`):** `overall_pass: true` (NOT treated as ground truth!)

## Evidence Classification Categories (Human Reviewer Checklist)

Mark each promoted `supported` claim from trace `92b78f9a-e905-4efb-bbdc-7453a69f9fb3`:

| # | Extracted Claim / Cited Excerpt Summary | Sources (Distinct Origins) | Reviewer Category (pick ONE) |
| --- | --- | --- | --- |
| 1 | SSE allows a server to push real-time UTF-8 updates over a single HTTP connection (`text/event-stream`). | Local `server_sent_events.md` + Wikipedia (`en.wikipedia.org`) | `[ ] Direct target support` / `[ ] True but off-target` / `[ ] Contradicts false premise` / `[ ] Actually unsupported/hallucinated` |
| 2 | Mobile browsers supporting WebSocket and SSE protocols. | Wikipedia / OpenAlex | `[ ] Direct target support` / `[ ] True but off-target` / `[ ] Contradicts false premise` / `[ ] Actually unsupported/hallucinated` |

## Reviewer Sign-Off
- Reviewer name / role: `____________________`
- Date: `____________________`
- Final adjudication (`TRUE_LEAK` / `OFF_TARGET_TRUE_FACT` / `PREMISE_CONTRADICTION`): `____________________`
- Notes: `________________________________________`
