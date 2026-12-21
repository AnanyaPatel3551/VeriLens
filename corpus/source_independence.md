# Evidence Verification and Source Independence Standards
Publisher: verilens-methodology

Reliable automated fact-checking requires checking whether multiple citations
originate from genuinely independent sources rather than syndicated copies.

- Different URLs on subdomains of the same organization (such as `docs.python.org`
  and `peps.python.org`) represent a single origin, not two independent sources.
- Reprinted press releases or mirror pages share high textual overlap and must be
  collapsed before counting corroboration.
- A claim with only one independent origin remains `unverified` rather than `supported`.
- A claim with credible conflicting evidence must remain visible as `disputed`.
