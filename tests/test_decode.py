from toyotascan.contracts.profile import BlockArrayDecoder, ScalarDecoder
from toyotascan.pipeline.decode import decode_block_array, decode_scalar


def test_generic_coolant_formula():
    d = ScalarDecoder(offset=2, length=1, add=-40)
    assert decode_scalar(bytes.fromhex("41057B"), d).value == 83.0
    assert decode_scalar(bytes.fromhex("410500"), d).value == -40.0


def test_signed_little_endian_and_scale():
    d = ScalarDecoder(offset=0, length=2, signed=True, byte_order="little", scale=0.1)
    assert decode_scalar(bytes.fromhex("9CFF"), d).value == -10.0


def test_sentinel_and_plausibility_never_clamp():
    d = ScalarDecoder(offset=0, length=1, add=-40, sentinels=(255,), plausible_max=90)
    r = decode_scalar(b"\xff", d)
    assert r.value is None and r.reason.startswith("sentinel")
    r = decode_scalar(bytes([200]), d)
    assert r.value is None and r.reason.startswith("implausible_high")


def test_short_payload_is_reported():
    r = decode_scalar(b"\x41", ScalarDecoder(offset=2, length=1))
    assert r.value is None and "payload_too_short" in r.reason


def test_block_array_trailing_and_short():
    d = BlockArrayDecoder(count_offset=0, first_item_offset=1, item_length=2, scale=0.001,
                          signal_id_template="hv_battery.block_voltage.{n:02d}")
    ok = decode_block_array(bytes([2]) + (15600).to_bytes(2, "big") * 2, d)
    assert ok.reason is None and [i.value for i in ok.items] == [15.6, 15.6]
    trailing = decode_block_array(bytes([1]) + (15600).to_bytes(2, "big") * 2, d)
    assert trailing.reason.startswith("payload_trailing_bytes")
    short = decode_block_array(bytes([3]) + (15600).to_bytes(2, "big") * 2, d)
    assert short.reason.startswith("payload_too_short") and short.items[2].value is None
