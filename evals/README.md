# Evaluation preparation

The two development questions are draft examples for reviewing units and
source independence. Their criteria are proposals. The reference links
are leads for human review, not frozen evidence. A null human verdict means
the case is unlabelled. It must never count as an unverified claim, a pass,
or a scored case.

Check the draft records from the project root with

```bash
python scripts/run_tests.py -v tests/test_evaluation_cases.py
```

Before scoring, a human reviewer must check the primary evidence, preserve
dated snapshots, separate atomic claims, assign a verdict per claim and
review citation requirements and pass conditions. Split multi-claim drafts
into individually labelled records before using them for verdict agreement.
Record the dataset version alongside the release and trace IDs.

Use `datasets/development.json` for iteration. Reserve
`datasets/held_out.json` for independently reviewed cases. Keep held-out
questions out of prompt tuning and fixtures. No held-out records exist yet.
The target is at least 40 reviewed questions across the two splits. The
future release evaluation needs at least 36 passes out of 40, including
coverage checks. At present there are zero scored cases and no pass rate.
