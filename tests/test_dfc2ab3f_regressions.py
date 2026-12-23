"""Regression tests for dfc2ab3f: dimensional self-unit filter and error surfacing."""

from __future__ import annotations

import asyncio
import unittest

import httpx

from verilens.agents.fact_checker import has_impossible_self_unit_identity
from verilens.retrieval.web import WebRetriever


class DimensionalConsistencyTests(unittest.TestCase):
    def test_rejects_impossible_same_unit_identities(self) -> None:
        bad_claims = [
            "One byte equals 1,000,000 bytes.",
            "One byte equals 10^6 bytes.",
            "One byte equals 2^20 bytes.",
            "One meter equals 1,000 meters.",
            "One kilogram equals 1,000 kilograms.",
            "One second equals 1,000 seconds.",
            "1 MB equals 1,048,576 MB.",
            "One milligram is 1000 milligrams.",
        ]
        for claim in bad_claims:
            with self.subTest(claim=claim):
                self.assertTrue(has_impossible_self_unit_identity(claim))

    def test_preserves_valid_cross_unit_and_identity_claims(self) -> None:
        good_claims = [
            "One byte equals 8 bits.",
            "One megabyte equals 1,000,000 bytes.",
            "One mebibyte equals 1,048,576 bytes.",
            "One kilometer equals 1,000 meters.",
            "One second equals 1,000 milliseconds.",
            "One byte equals 1 byte.",
            "One kilogram equals 1,000 grams.",
            "1 MiB equals 1,048,576 bytes.",
            "1 MB equals 1,000,000 bytes.",
        ]
        for claim in good_claims:
            with self.subTest(claim=claim):
                self.assertFalse(has_impossible_self_unit_identity(claim))


class WebErrorSurfacingTests(unittest.TestCase):
    def test_last_errors_captures_provider_failures(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, json={"error": "unavailable"})

        retriever = WebRetriever(
            tavily_api_key="",
            transport=httpx.MockTransport(handler),
            retry_attempts=1,
        )
        passages = asyncio.run(retriever.retrieve("byte size", top_k=3))
        self.assertEqual(passages, [])
        self.assertTrue(any("http_503" in e for e in retriever.last_errors))


if __name__ == "__main__":
    unittest.main()
