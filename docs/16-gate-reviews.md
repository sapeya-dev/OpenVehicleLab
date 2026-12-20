# Gate reviews: G1 and G2

**Date:** 2026-11-29. **Scope:** the G1 (contracts and simulator, B01–B04) and G2 (acquisition and replay, B05–B09) criteria in the [roadmap](06-roadmap-and-backlog.md).

**Method:** an independent read-only review by a separate agent that had not written the code. It was briefed only with the gate criteria and the code locations. It reproduced each finding by running code, then re-checked the fixes and tried to break them. The owner has not reviewed this; the record exists so the owner can.

## Verdicts

| Gate | First review | After fixes and re-check |
| --- | --- | --- |
| G1 Contracts and simulator | PASS WITH NOTES (findings 3–5) | **PASS WITH NOTES** |
| G2 Acquisition and replay | **FAIL** (findings 1–2) | **PASS WITH NOTES** |

Both reviews confirmed:

- All 18 scenarios produce byte-identical recordings when run twice.
- The contracts reject synthetic data that carries vehicle evidence or a health assessment.
- Replay has no transport.
- The policy refuses a profile that lists any non-read service.

The remaining notes are listed under [remaining notes](#remaining-notes).

## Findings and fixes

| # | Finding (severity) | Failure the review reproduced | Fix | Regression test |
| --- | --- | --- | --- | --- |
| 1 | A reply from the wrong ECU became a valid value (**blocking**) | `7EE` answering the engine's `010C` gave a VALID `engine.speed_rpm` attributed to the engine ECU. Identity checks were open to the same mix-up. Only the adapter's receive filter prevented it | Normalizer compares the responder with the ECU's reviewed `response_id`. A mismatch is INVALID with reason `unexpected_responder`. This covers live, simulated and replayed sessions; functional queries are unaffected | `test_reply_from_another_ecu_is_invalid_not_attributed` |
| 2 | One late adapter reply shifted every later reply onto the wrong request (should-fix) | The old resync sent a bare CR, which a real ELM327 treats as "repeat last command". It read only one prompt and drained nothing. A repeated query then got the previous cycle's value with fresh timestamps | Leftover bytes are drained before each command. The sync sends one interrupt byte, then `ATI` (`policy.SYNC_COMMAND`), and discards every prompt until the identity learnt at connect. Extra prompts read in one chunk are no longer dropped. A last read at the deadline catches data arriving exactly then. The emulator now models late replies and the bare-CR repeat | `test_late_reply_never_pairs_with_a_later_request`, `test_session_with_late_replies_keeps_values_honest`, `test_emulator_repeats_last_command_on_bare_cr` |
| 3 | Data appended after the footer still read "verified" (should-fix) | A copied exchange line, or a partial line, after a clean footer still gave `verified` | Any bytes after the footer make the file `corrupt` | `test_records_after_footer_are_not_verified` |
| 4 | Footer claimed a clean end after an exception (should-fix) | `KeyboardInterrupt` inside the writer produced `ended_cleanly=True` | The exception path writes `ended_cleanly=False`, and the reader reports `unterminated`. The hub does the same when a session errors or recording fails | `test_footer_after_an_error_is_not_a_clean_end` |
| 5 | `dataclasses.replace` kept the policy seal (should-fix) | A replaced approved request with payload `04` (clear DTCs) reached the stream | Approved requests and commands re-check the read allowlist, route types and the adapter-command allowlist when created, so a copy cannot widen them | `test_replaced_request_cannot_carry_a_non_read_payload` |
| 6 | An interrupted multi-frame message was dropped silently (note) | A single frame cutting off a first frame, or a second first frame, gave status OK | The cut-off message is kept as a truncated reply, so the whole exchange reads TRUNCATED | `test_single_frame_interrupting_multi_frame_is_truncation`, `test_first_frame_restarting_a_message_is_truncation` |
| A | Connect-time sync could learn a late error frame as the identity (note, found in re-check) | `7E8 … <DATA ERROR` arriving before the ATI answer became the identity. Later syncs then failed, and the session saw disconnects instead of data | An identity must be text: it needs a letter outside A–F and no frame-error marker | `test_connect_does_not_learn_a_late_error_frame_as_identity` |
| B | A NUL byte after the prompt forced a resync before every command (should-fix, found in re-check) | 4 commands took 7 `ATI` round trips, and the discard log grew without limit | NUL bytes and blank padding are ignored when draining; the discard log keeps the last 50 entries | `test_nul_padding_between_commands_does_not_force_a_resync` |

All eleven regression tests fail against the code as it was before the fixes and pass after.

## Remaining notes

- **Late `ATI` answer.** A late answer to an earlier `ATI` can satisfy one sync. The real answer that follows then turns one request into NO_DATA, and the transport re-syncs at the next command. The re-check could not get any value misattributed this way.
- **No echo binding.** With echo off (the profile sends `ATE0`), a reply cannot be tied to its command text. Alignment depends on the serial adapter, the drain and the sync. Turning echo on is an option to weigh during hardware qualification (H1/H2).
- **Adapter behaviour is assumed, not measured.** The interrupt-byte and `ATI` behaviour follows the public ELM327 conventions. The WiCAN firmware must be checked during B18/B19 before these gates count for the real adapter.

## Gate decision

G1 and G2 are recorded as **passed with notes** for offline work ([decision D20](08-decisions-and-risks.md)). Before relying on this with hardware, the owner should read this record. The notes above become checks in hardware qualification.
