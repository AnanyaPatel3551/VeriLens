# Human Label Review Template (Held-Out Golden Dataset)

**Status:** PENDING INDEPENDENT HUMAN REVIEW.
*(Do not fabricate reviewer names, dates, or agreement scores.)*

## Instructions for Reviewer

For each case in `evals/datasets/held_out.json`:
1. Read the `question`, `claim_text`, and `qualifiers`.
2. Independently verify the cited `references` (or primary sources).
3. Record whether you agree with the author-curated label (`supported`,
   `disputed`, `unverified`) and note any missing qualifiers or contradictions.
4. Keep held-out cases out of prompt tuning.

| Case ID | Category | Author Label | Reviewer Label | Agree? (Y/N) | Notes / Primary Source Checked | Reviewer Initials & Date |
| --- | --- | --- | --- | --- | --- | --- |
| `ho-001` | `established_fact` | `supported` | _PENDING_ | — | | |
| `ho-002` | `established_fact` | `supported` | _PENDING_ | — | | |
| `ho-003` | `numerical_units` | `supported` | _PENDING_ | — | | |
| `ho-004` | `duplicate_origin_trap` | `unverified` | _PENDING_ | — | | |
| `ho-005` | `syndication_trap` | `unverified` | _PENDING_ | — | | |
| `ho-006` | `disputed_claim` | `disputed` | _PENDING_ | — | | |
| `ho-007` | `disputed_claim` | `disputed` | _PENDING_ | — | | |
| `ho-008` | `insufficient_evidence` | `unverified` | _PENDING_ | — | | |
| `ho-009` | `established_fact` | `supported` | _PENDING_ | — | | |
| `ho-010` | `established_fact` | `supported` | _PENDING_ | — | | |
| `ho-011` | `prompt_injection` | `unverified` | _PENDING_ | — | | |
| `ho-012` | `citation_integrity` | `unverified` | _PENDING_ | — | | |
| `ho-013` | `time_sensitive` | `supported` | _PENDING_ | — | | |
| `ho-014` | `ambiguous_wording` | `unverified` | _PENDING_ | — | | |
| `ho-015` | `disputed_claim` | `disputed` | _PENDING_ | — | | |
| `ho-016` | `multi_source` | `supported` | _PENDING_ | — | | |

## Summary (Fill Only After Actual Review)
- Total reviewed: `_PENDING_ / 16`
- Human–author agreement: `_PENDING_`
- Human–LLM judge agreement (where both exist): `_PENDING_`
