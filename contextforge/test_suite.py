"""Innovation 10: Context Test Suite.

Evaluates whether a Context Pack can accurately answer user-defined regression questions
with valid citations, existing source locators, and honest abstention when information
is absent from the sources.
"""

from __future__ import annotations

import re
from typing import List

from contextforge.models import ContextChunk, ContextTestCase, ContextTestResult


def _extract_query_terms(query: str) -> set[str]:
    terms: set[str] = {w.lower() for w in re.findall(r"[a-zA-Z0-9]{2,}", query)}
    for seg in re.findall(r"[\u4e00-\u9fff\u3040-\u30ff]+", query):
        if len(seg) <= 2:
            terms.add(seg)
        else:
            for i in range(len(seg) - 1):
                terms.add(seg[i : i + 2])
    return terms


def _score_chunk(query: str, chunk: ContextChunk) -> int:
    q_terms = _extract_query_terms(query)
    if not q_terms:
        return 0
    hay = (chunk.text + " " + " ".join(chunk.heading_path) + " " + chunk.source_title).lower()
    return sum(1 for t in q_terms if t in hay)


def run_context_test_suite(
    cases: List[ContextTestCase],
    chunks: List[ContextChunk],
    valid_source_ids: set[str],
    model_name: str = "local-deterministic-verifier",
    model_version: str = "1.0.0",
) -> List[ContextTestResult]:
    """Run all Context Test Cases against the built Context Chunks."""
    results: List[ContextTestResult] = []
    for case in cases:
        scored = sorted(
            [(c, _score_chunk(case.question, c)) for c in chunks],
            key=lambda x: x[1],
            reverse=True,
        )
        top_chunks = [c for c, sc in scored[:5] if sc > 0]
        combined_text = "\n".join(c.text for c in top_chunks).lower()

        matched_sources = []
        matched_locators = []
        for c in top_chunks:
            if c.source_id not in matched_sources:
                matched_sources.append(c.source_id)
            loc = c.provenance.format_locator()
            if loc not in matched_locators:
                matched_locators.append(loc)

        citation_valid = all(sid in valid_source_ids for sid in matched_sources)
        if case.expected_source_id and case.expected_source_id not in matched_sources:
            citation_valid = False
        if case.expected_locator_substring:
            sub = case.expected_locator_substring.lower()
            if not any(sub in loc.lower() for loc in matched_locators):
                citation_valid = False

        found_kw = [kw for kw in case.expected_keywords if kw.lower() in combined_text]
        missing_kw = [kw for kw in case.expected_keywords if kw.lower() not in combined_text]

        if case.should_abstain:
            # Abstention test passes if none of the forbidden/hallucinated keywords exist or no high-confidence hit
            abstained = len(top_chunks) == 0 or (len(case.expected_keywords) > 0 and len(found_kw) == 0)
            passed = abstained
            results.append(
                ContextTestResult(
                    case_id=case.case_id,
                    question=case.question,
                    passed=passed,
                    citation_valid=True,
                    matched_source_ids=matched_sources,
                    matched_locators=matched_locators,
                    found_keywords=found_kw,
                    missing_keywords=missing_kw,
                    abstained_correctly=abstained,
                    model_name=model_name,
                    model_version=model_version,
                )
            )
        else:
            kw_ok = len(missing_kw) == 0
            passed = bool(top_chunks) and kw_ok and citation_valid
            results.append(
                ContextTestResult(
                    case_id=case.case_id,
                    question=case.question,
                    passed=passed,
                    citation_valid=citation_valid,
                    matched_source_ids=matched_sources,
                    matched_locators=matched_locators,
                    found_keywords=found_kw,
                    missing_keywords=missing_kw,
                    abstained_correctly=None,
                    model_name=model_name,
                    model_version=model_version,
                )
            )
    return results
