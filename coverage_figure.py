"""Rebuild the README figure from the default demo JSON report."""
from pathlib import Path
import json


def draw(events):
    trace = [e for e in events if e["device"] == "ESS-01" and e["boot"] == "A"]
    end = max(e["seq"] for e in trace)
    width = 710 / end
    bits = ['''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 240" role="img">
<title>ESS-01 A · 10 missing samples recovered in reverse order</title>
<rect width="960" height="240" rx="14" fill="#f2f5fa"/>
<g font-family="ui-monospace,Consolas,monospace" fill="#213456" font-size="13">
<text x="30" y="36" font-size="17" font-weight="bold">ESS-01 / A</text>
<text x="147" y="36" font-size="14">SEQUENCE COVERAGE</text>''']
    colors = {"received": "#2952cb", "missing": "#eb752a", "pending": "#ced7e5"}
    for i, (label, color) in enumerate(colors.items()):
        x = 581 + 120 * i
        bits.append(f'<rect x="{x}" y="24" width="12" height="12" rx="2" fill="{color}"/>')
        bits.append(f'<text x="{x+20}" y="35">{label}</text>')
    for i, count in enumerate([16, 31, len(trace)]):
        seen = {e["seq"] for e in trace[:count]}
        y = 65 + i * 49
        gap = trace[count-1]["missing"]
        bits.append(f'<text x="30" y="{y+20}">RX {count:02d}</text>')
        bits.append(f'<text x="838" y="{y+20}">{gap:02d} missing</text>')
        for seq in range(1, end+1):
            state = "received" if seq in seen else "missing" if seq < max(seen) else "pending"
            x = 100 + (seq-1)*width
            bits.append(f'<rect x="{x:.1f}" y="{y}" width="{width-2:.1f}" height="30" '
                        f'rx="3" fill="{colors[state]}"/>')
            if i == 2 and (seq == 1 or seq % 5 == 0):
                bits.append(f'<text x="{x+width/2:.1f}" text-anchor="middle" y="218">{seq}</text>')
    return "\n".join(bits) + "\n</g></svg>\n"


if __name__ == "__main__":
    report = json.loads(Path("build/report.json").read_text(encoding="utf-8"))
    Path("coverage.svg").write_text(draw(report["events"]), encoding="utf-8")
