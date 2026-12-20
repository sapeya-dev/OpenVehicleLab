"""Printable diagnostic report (B16, FR13).

Self-contained HTML (no external assets). Every value from a session or a
user is escaped. The report states the data mode, evidence, coverage, gaps,
units, rule set and versions, and redaction status.
"""

from __future__ import annotations

from datetime import datetime, timezone
from html import escape

from .summary import SessionSummaryReport

_CSS = """
:root{color-scheme:light;--ink:#172638;--muted:#526477;--line:#dce5ef;--amber:#925d0c;--red:#a1261d;--blue:#1263bb}
*{box-sizing:border-box}body{font:13px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);margin:32px;max-width:1000px}
h1{font-size:22px;font-weight:600;margin:0 0 4px}h2{font-size:15px;margin:26px 0 8px;border-bottom:1px solid var(--line);padding-bottom:4px}
.banner{border:2px solid var(--blue);border-radius:8px;padding:10px 14px;margin:14px 0;font-weight:600}
.banner.sim{border-color:var(--amber);color:var(--amber)}.muted{color:var(--muted)}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:5px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-weight:600;font-size:12px;color:var(--muted)}td.n{text-align:right}.tag{display:inline-block;border:1px solid var(--line);border-radius:4px;padding:0 5px;font-size:11px}
@media print{body{margin:12mm}h2{break-after:avoid}tr{break-inside:avoid}}
"""


def _v(x, digits: int = 3) -> str:
    if x is None:
        return "—"
    if isinstance(x, float):
        return escape(f"{x:.{digits}f}".rstrip("0").rstrip(".") if abs(x) < 1e6 else f"{x:.3g}")
    return escape(str(x))


def render_report(s: SessionSummaryReport, *, rule_set: tuple[str, str, str] | None = None,
                  bookmarks: list[dict] | None = None, comparison: dict | None = None) -> str:
    sim = s.source_mode == "simulation"
    mode_text = {
        "simulation": "SIMULATION — synthetic data from the project simulator. Not vehicle evidence.",
        "replay": "REPLAY of a recorded session.",
        "host_polling": "LIVE vehicle session.",
    }.get(s.source_mode, s.source_mode.upper())
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>ToyotaScan report {escape(s.session_id)}</title><style>{_CSS}</style></head><body>",
        "<h1>Vehicle diagnostic session report</h1>",
        f"<div class='muted'>Session {escape(s.session_id)} · generated "
        f"{escape(datetime.now(timezone.utc).isoformat(timespec='seconds'))} · duration {_v(s.duration_s, 1)} s</div>",
        f"<div class='banner{' sim' if sim else ''}'>{escape(mode_text)}</div>",
        "<h2>Source and definitions</h2><table>",
        f"<tr><th>Profile</th><td>{escape(s.profile_id)} <span class='muted'>{escape(s.profile_hash)}</span></td></tr>",
        f"<tr><th>Decoder</th><td>{escape(s.decoder_version)}</td></tr>",
        f"<tr><th>Scenario</th><td>{_v(s.scenario)}</td></tr>",
        f"<tr><th>File integrity</th><td>{escape(s.integrity)}</td></tr>",
        f"<tr><th>Connection epochs</th><td>{escape(', '.join(map(str, s.epochs)) or 'none')}</td></tr>",
        f"<tr><th>Privacy</th><td>{'redacted export' if s.redacted else ('contains VIN — do not share unredacted' if s.contains_vin else 'no VIN recorded')}</td></tr>",
    ]
    if rule_set:
        parts.append(f"<tr><th>Rule set</th><td>{escape(rule_set[0])} {escape(rule_set[1])} "
                     f"<span class='muted'>{escape(rule_set[2])}</span></td></tr>")
    parts.append("</table>")

    parts.append("<h2>Coverage</h2><p class='muted'>An absent fault code does not establish mechanical health. "
                 "Areas without reviewed queries were not scanned.</p><table><tr><th>Area</th><th>Status</th><th>Reason</th></tr>")
    for a in s.systems:
        parts.append(f"<tr><td>{escape(a['area'])}</td><td>{escape(a['status'])}</td><td>{_v(a['reason'])}</td></tr>")
    parts.append("</table>")

    parts.append("<h2>Fault codes</h2>")
    if s.dtc:
        parts.append("<table><tr><th>ECU</th><th>Type</th><th>Result</th><th>t (s)</th></tr>")
        for d in s.dtc:
            if d["quality"] == "valid":
                res = ", ".join(d["codes"]) if d["codes"] else "answered: no codes reported"
            else:
                res = f"no valid answer ({'; '.join(d['reasons'])})"
            parts.append(f"<tr><td>{escape(d['ecu'])}</td><td>{escape(d['service'])}</td><td>{escape(res)}</td>"
                         f"<td class='n'>{_v(d['t_s'], 1)}</td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p>No fault-code scan was run in this session.</p>")
    for r in s.readiness:
        incomplete = [m["name"] for m in r["monitors"] if m["supported"] and m["complete"] is False]
        parts.append(f"<p>Readiness ({escape(r['ecu'])}): MIL {'ON' if r['mil_on'] else 'off'}, "
                     f"{_v(r['dtc_count'])} stored code(s); incomplete monitors: "
                     f"{escape(', '.join(incomplete) or 'none')}.</p>")

    parts.append("<h2>Findings</h2><p class='muted'>“Proposed” is what a rule computed. The assessment stays "
                 "unknown unless the rule basis is validated and every input is cross-validated vehicle data.</p>")
    if s.findings:
        parts.append("<table><tr><th>t (s)</th><th>Rule</th><th>State</th><th>Proposed</th><th>Assessment</th><th>Basis</th><th>Explanation</th></tr>")
        for f in s.findings:
            parts.append(
                f"<tr><td class='n'>{_v(f['t_ns'] / 1e9, 1)}</td><td>{escape(f['rule_id'])} "
                f"<span class='muted'>v{escape(f['rule_version'])}</span></td><td>{escape(f['state'])}</td>"
                f"<td>{escape(f['proposed'])}</td><td>{escape(f['assessment'])}</td>"
                f"<td><span class='tag'>{escape(f['basis'])}</span></td><td>{escape(f['explanation'])}"
                + (f"<div class='muted'>Gate: {escape(f['gate_reason'])}</div>" if f.get("gate_reason") else "")
                + "</td></tr>")
        parts.append("</table>")
    else:
        parts.append("<p>No rule raised a finding.</p>")

    sw = s.sweeps
    parts.append(f"<h2>Battery sweeps</h2><p>{_v(sw.get('complete'))} of {_v(sw.get('total'))} sweeps complete.")
    extra = [f"{k.split(':', 1)[1]} ×{v}" for k, v in sw.items() if k.startswith("reason:")]
    if extra:
        parts.append(f" Incomplete or invalid reasons: {escape(', '.join(extra))}.")
    parts.append("</p>")

    parts.append("<h2>Signals</h2>" + (f"<p class='muted'>Condition: {escape(s.condition)}</p>" if s.condition else ""))
    parts.append("<table><tr><th>Signal</th><th>Unit</th><th>Evidence</th><th>Valid</th><th>Not valid</th>"
                 "<th>Min</th><th>Mean</th><th>Max</th><th>Rate (Hz)</th><th>Gaps</th></tr>")
    for g in s.signals:
        parts.append(
            f"<tr><td>{escape(g.signal_id)}</td><td>{escape(g.unit)}</td><td>{escape(g.evidence)}</td>"
            f"<td class='n'>{g.valid}</td><td class='n'>{g.not_valid}</td><td class='n'>{_v(g.min)}</td>"
            f"<td class='n'>{_v(g.mean)}</td><td class='n'>{_v(g.max)}</td><td class='n'>{_v(g.achieved_hz, 2)}</td>"
            f"<td class='n'>{g.gaps}{' (longest ' + _v(g.longest_gap_s, 1) + ' s)' if g.gaps else ''}</td></tr>")
    parts.append("</table>")

    ev = s.events
    parts.append("<h2>Connection and data gaps</h2><p>"
                 + escape(", ".join(f"{k} ×{v}" for k, v in sorted(ev.items())) or "no events") + "</p>")
    if bookmarks:
        parts.append("<h2>Bookmarks</h2><table><tr><th>t (s)</th><th>Label</th><th>Note</th></tr>")
        for b in bookmarks:
            parts.append(f"<tr><td class='n'>{_v(b['t_ns'] / 1e9, 1)}</td><td>{escape(b['label'])}</td>"
                         f"<td>{_v(b.get('note'))}</td></tr>")
        parts.append("</table>")
    if comparison:
        parts.append(f"<h2>Comparison with {escape(comparison['b'])}</h2><p class='muted'>{escape(comparison['note'])}</p>"
                     "<table><tr><th>Signal</th><th>Mean A</th><th>Mean B</th><th>Δ</th></tr>")
        for r in comparison["rows"]:
            parts.append(f"<tr><td>{escape(r['signal_id'])}</td><td class='n'>{_v(r['a']['mean'])}</td>"
                         f"<td class='n'>{_v(r['b']['mean'] if r['b'] else None)}</td><td class='n'>{_v(r['delta_mean'])}</td></tr>")
        parts.append("</table>")
    parts.append("<p class='muted' style='margin-top:28px'>ToyotaScan does not replace dashboard warning lamps or a "
                 "qualified technician. Thresholds marked illustrative are not manufacturer limits.</p></body></html>")
    return "".join(parts)
