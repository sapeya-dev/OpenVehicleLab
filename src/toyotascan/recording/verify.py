"""Re-parse recorded adapter text and check it against the recorded payloads.

Separate from ``replay`` on purpose: replay must not import transport code.
"""

from __future__ import annotations

from collections import defaultdict

from toyotascan.contracts import Exchange

from .session_file import SessionRecording


def verify_adapter_text(recording: SessionRecording) -> list[str]:
    """Return mismatches between ``raw_adapter_text`` and recorded payloads."""
    from toyotascan.diagnostics.elm import parse_header_lines, parse_headerless_lines, split_lines

    by_tx: dict[int, list[Exchange]] = defaultdict(list)
    for r in recording.records:
        if isinstance(r, Exchange) and r.raw_adapter_text is not None and r.transaction is not None:
            by_tx[r.transaction].append(r)
    problems = []
    for tx, exchanges in sorted(by_tx.items()):
        first = exchanges[0]
        lines = split_lines(first.raw_adapter_text, first.request_payload)
        headers = any(e.responder_id for e in exchanges)
        parsed = parse_header_lines(lines) if headers else parse_headerless_lines(lines)
        got = sorted((r.responder_id or "", r.payload.hex().upper()) for r in parsed.replies)
        want = sorted((e.responder_id or "", e.response_payload) for e in exchanges if e.response_payload is not None)
        if got != want:
            problems.append(f"transaction {tx} ({first.query_id}): raw text decodes to {got}, recorded {want}")
    return problems
