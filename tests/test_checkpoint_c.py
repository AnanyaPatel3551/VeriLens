"""Regression tests for Checkpoint C sentence windows, exact numeric ranking & MDN gate."""

from __future__ import annotations

import unittest

from verilens.agents.fact_checker import extract_evidence_window
from verilens.retrieval.snapshots import SnapshotStore, prepare_passages


class TestSentenceEvidenceWindow(unittest.TestCase):
    def test_selects_relevant_sentence_preserving_decimals_negation_and_context(
        self,
    ) -> None:
        passage = (
            "HTTP 204 responses are used in REST APIs e.g. for DELETE operations. "
            "The response status line carries code 204 and version 1.1 headers. "
            "Note that the response must not include any content or the Content-Length header. "
            "Clients usually keep the current document view unchanged."
        )
        window = extract_evidence_window(
            "An HTTP 204 No Content response must not include a message body.",
            passage,
            max_chars=360,
        )
        # Must keep the decisive negation sentence AND stay verbatim inside original passage!
        self.assertIn("must not include any content", window)
        self.assertIn(window.strip().splitlines()[0].strip(), passage)
        self.assertLessEqual(len(window), 400)

    def test_preserves_versions_and_numbers_without_splitting_decimals(self) -> None:
        passage = (
            "Python 3.10 had several typing improvements. "
            "In Python 3.11, tomllib was added to the standard library via PEP 680. "
            "Python 3.12 later refined f-strings and error messages."
        )
        window = extract_evidence_window(
            "Python 3.11 introduced tomllib in the standard library.",
            passage,
            max_chars=260,
        )
        self.assertIn("Python 3.11, tomllib", window)

    def test_empty_evidence_returns_empty_string(self) -> None:
        self.assertEqual(extract_evidence_window("Any claim", ""), "")


class TestExactNumericAndEntityRanking(unittest.TestCase):
    def test_http_404_beats_http_451_and_1xx_chunks(self) -> None:
        long_doc = (
            "1xx informational response: The server received the headers. " * 14
            + "\n\n"
            + "451 Unavailable For Legal Reasons: access is denied as a consequence of legal demands. "
            * 10
            + "\n\n"
            + "404 Not Found: The origin server did not find a current representation for the target resource."
        )
        store = SnapshotStore(root_dir=None)
        snap, cleaned = store.save(
            origin_type="web",
            title="HTTP Status Codes",
            url="https://example.edu/http-codes",
            canonical_url="https://example.edu/http-codes",
            publisher="example.edu",
            content=long_doc,
        )
        passages = prepare_passages(
            snap,
            cleaned,
            query="What does HTTP status code 404 mean?",
            max_passages=1,
        )
        self.assertEqual(len(passages), 1)
        self.assertIn("404 Not Found", passages[0].text)

    def test_tib_beats_gib_distractor_chunk(self) -> None:
        long_doc = (
            "One gibibyte (GiB) equals 1,073,741,824 bytes whereas GB is 1,000,000,000 bytes. "
            * 14
            + "\n\n"
            + "One tebibyte (TiB) equals 1,099,511,627,776 bytes whereas one terabyte (TB) is 1,000,000,000,000 bytes."
        )
        store = SnapshotStore(root_dir=None)
        snap, cleaned = store.save(
            origin_type="web",
            title="Binary Units",
            url="https://nist.gov/binary-units",
            canonical_url="https://nist.gov/binary-units",
            publisher="nist.gov",
            content=long_doc,
        )
        passages = prepare_passages(
            snap,
            cleaned,
            query="Is one tebibyte (TiB) larger than one terabyte (TB)?",
            max_passages=1,
        )
        self.assertIn("tebibyte (TiB)", passages[0].text)


if __name__ == "__main__":
    unittest.main()
