"""Typed decoder operations. No expression evaluation."""

from __future__ import annotations

from dataclasses import dataclass

from toyotascan.contracts.profile import BlockArrayDecoder, ScalarDecoder, _NumericEncoding

DECODER_VERSION = "decode-0.1.0"


@dataclass(frozen=True)
class Decoded:
    """A decoded field. ``value`` is ``None`` when ``reason`` explains why."""

    value: float | None
    raw: int | None
    reason: str | None = None


def _extract(payload: bytes, offset: int, length: int, enc: _NumericEncoding) -> Decoded:
    end = offset + length
    if end > len(payload):
        return Decoded(None, None, f"payload_too_short: need {end} bytes, have {len(payload)}")
    raw = int.from_bytes(payload[offset:end], enc.byte_order, signed=enc.signed)
    if raw in enc.sentinels:
        return Decoded(None, raw, f"sentinel_not_available: raw {raw}")
    value = raw * enc.scale + enc.add
    # Round away binary floating-point noise to the decoder's own resolution.
    value = round(value, 6)
    if enc.plausible_min is not None and value < enc.plausible_min:
        return Decoded(None, raw, f"implausible_low: {value}")
    if enc.plausible_max is not None and value > enc.plausible_max:
        return Decoded(None, raw, f"implausible_high: {value}")
    return Decoded(value, raw)


def decode_scalar(payload: bytes, dec: ScalarDecoder) -> Decoded:
    return _extract(payload, dec.offset, dec.length, dec)


@dataclass(frozen=True)
class DecodedArray:
    declared_count: int | None
    items: tuple[Decoded, ...]
    reason: str | None = None


def decode_block_array(payload: bytes, dec: BlockArrayDecoder) -> DecodedArray:
    if dec.count_offset >= len(payload):
        return DecodedArray(None, (), "payload_too_short: no count byte")
    declared = payload[dec.count_offset]
    items = tuple(
        _extract(payload, dec.first_item_offset + i * dec.item_length, dec.item_length, dec)
        for i in range(declared)
    )
    reason = None
    expected_len = dec.first_item_offset + declared * dec.item_length
    if len(payload) < expected_len:
        reason = f"payload_too_short: declared {declared} items need {expected_len} bytes, have {len(payload)}"
    elif len(payload) > expected_len:
        reason = f"payload_trailing_bytes: {len(payload) - expected_len} unexpected bytes"
    return DecodedArray(declared, items, reason)
