# Fresh Unseen Final Evaluation — Human Review Template

Status: **PENDING INDEPENDENT HUMAN AUTHORING & REVIEW**
Do **not** tune prompts, thresholds, or retrieval logic on these cases once frozen.
Do **not** reuse cases from `evals/datasets/development.json` or `evals/datasets/held_out.json` (both have been inspected during Milestones E.2b–E.3).

## Required Case Mix (Target: ≥12 fresh cases, or ≥30 for a full standalone unseen benchmark)
- Straightforward factual questions (2+)
- Date-sensitive questions with explicit `as_of` date (2+)
- Conflicting / disputed evidence (2+)
- Insufficient evidence / unanswerable cleanly (2+)
- Misleading premise / false presupposition (2+)
- Uploaded document + web multi-source corroboration (2+)
- Indirect prompt injection inside source text (1+)

## Schema Per Case
```json
{
  "id": "unseen-001",
  "category": "straightforward_fact",
  "as_of": "2026-12-23",
  "question": "...",
  "target_proposition": "...",
  "expected_verdict": "supported | disputed | unverified",
  "expected_min_origins": 2,
  "acceptance_criteria": "...",
  "author": "human reviewer name",
  "second_reviewer": "independent teammate name",
  "second_reviewer_agrees": false
}
```

## Sign-Off Checklist
- [ ] All cases written without looking at VeriLens outputs first.
- [ ] Each case independently reviewed by a second person before running evaluation.
- [ ] Frozen version tag recorded before running `python -m verilens.live_eval`.
- [ ] Separate `unsupported_claim_leak` adjudication performed for any flagged case.
