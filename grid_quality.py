"""Reconcile one fixed edge cohort with two cloud snapshots. Offline only."""
import argparse
from collections import defaultdict
import csv
from html import escape
import json
from pathlib import Path
import re
import sys

from ledger import CURRENT_MA, LABEL, LATE_MS, LIMITS, PAYLOAD, TEMPERATURE_DC

HEADER = "source,device,boot,seq,sent_ms,recv_ms,receipt,mode,mv,ma,temp_dc"
READINGS = PAYLOAD[1:]
DEMO = Path(__file__).with_name("grid-demo.csv")
TAGS = {
    "gap": "初查缺口", "restored": "复查新增", "backfilled": "补传填缺",
    "missing": "复查仍缺", "offline_missing": "离线仍缺", "late": "首达迟到",
    "duplicate": "重复", "conflict": "冲突", "edge_blank": "边缘缺字段",
    "cloud_blank": "云端缺字段", "lost_field": "传输缺字段",
    "orphan": "仅云端", "limit": "读数越界",
}
BLOCKERS = {"missing", "conflict", "edge_blank", "cloud_blank", "orphan"}


def read_csv(stream):
    reader = csv.reader(stream, strict=True)
    if next(reader, []) != HEADER.split(","):
        raise ValueError("expected " + HEADER)
    ids = set()
    for values in reader:
        line = reader.line_num
        if len(values) != 11 or line > 10001:
            raise ValueError(f"line {line}: expected 11 fields and at most 10000 records")
        r = dict(zip(HEADER.split(","), values), line=line)
        edge = r["source"] == "edge"
        if not all(LABEL.fullmatch(r[f]) for f in ("device", "boot")):
            raise ValueError(f"line {line}: invalid device or boot")
        if edge:
            if r["recv_ms"] or r["receipt"] or r["mode"] not in ("up", "down"):
                raise ValueError(f"line {line}: edge requires empty recv_ms,receipt and up/down")
        else:
            if r["source"] != "cloud" or r["mode"] not in ("live", "replay"):
                raise ValueError(f"line {line}: expected cloud with live/replay")
            if not LABEL.fullmatch(r["receipt"]) or r["receipt"] in ids:
                raise ValueError(f"line {line}: invalid or repeated receipt")
            ids.add(r["receipt"])
        for field, (lo, hi) in LIMITS.items():
            value = r[field]
            if not value and (field in READINGS or (edge and field == "recv_ms")):
                r[field] = None
            elif not re.fullmatch(r"-?[0-9]{1,15}", value) or not lo <= int(value) <= hi:
                raise ValueError(f"line {line}: invalid {field}")
            else:
                r[field] = int(value)
        if not edge and r["recv_ms"] < r["sent_ms"]:
            raise ValueError(f"line {line}: negative delivery delay")
        yield r


def excursions(edge):
    """Illustrative test boundaries, evaluated once per edge sample."""
    if not edge:
        return []
    mv, ma, temp = (edge[f] for f in READINGS)
    return [name for name, outside in (
        ("mv", mv is not None and not 22000 <= mv <= 26000),
        ("ma", ma is not None and abs(ma) >= CURRENT_MA),
        ("temp_dc", temp is not None and temp >= TEMPERATURE_DC),
    ) if outside]


def compare(key, edge, receipts, first, late_ms):
    rows = sorted(receipts, key=lambda r: (r["recv_ms"], r["line"]))
    tags, seen = set(), {}
    limits = excursions(edge)
    if limits:
        tags.add("limit")
    delay = None
    if edge is None:
        tags.add("orphan")
    else:
        if any(edge[f] is None for f in READINGS):
            tags.add("edge_blank")
        if rows:
            delay = rows[0]["recv_ms"] - edge["sent_ms"]
            if delay < 0:
                raise ValueError(f"line {rows[0]['line']}: received before edge sample")
            if delay >= late_ms:
                tags.add("late")
        if not rows or rows[0]["recv_ms"] > first:
            tags.add("gap")
            if rows:
                tags.add("restored")
                if rows[0]["mode"] == "replay":
                    tags.add("backfilled")
            else:
                tags.add("missing")
                if edge["mode"] == "down":
                    tags.add("offline_missing")

    # Keep a reference per field to catch conflicting cloud values even when
    # the edge field is blank. A missing value never counts as a numeric change.
    reference = {f: edge for f in PAYLOAD if edge and edge[f] is not None}
    details = []
    for r in rows:
        payload = tuple(r[f] for f in PAYLOAD)
        prior = seen.get(payload)
        if prior is not None:
            tags.add("duplicate")
        seen.setdefault(payload, r["line"])
        blanks = [f for f in READINGS if r[f] is None]
        lost = [f for f in blanks if edge and edge[f] is not None]
        if blanks:
            tags.add("cloud_blank")
        if lost:
            tags.add("lost_field")
        conflicts = {}
        for f in PAYLOAD:
            if r[f] is not None:
                base = reference.setdefault(f, r)
                if base[f] != r[f]:
                    conflicts[f] = base["line"]
                    tags.add("conflict")
        details.append(dict(row=r, duplicate_of=prior, conflicts=conflicts,
                            blanks=blanks, lost=lost))
    return dict(key="/".join(map(str, key)), edge=edge, cloud=details,
                delay_ms=delay, limits=limits, tags=[t for t in TAGS if t in tags],
                review=bool(tags & BLOCKERS))


def audit(stream, first, final, late_ms=LATE_MS):
    if not 0 <= first < final <= LIMITS["recv_ms"][1] or late_ms <= 0:
        raise ValueError("use 0 <= first-ms < final-ms and positive late-ms")
    edges, cloud, excluded = {}, defaultdict(list), []
    for row in read_csv(stream):
        key = row["device"], row["boot"], row["seq"]
        if row["sent_ms"] > first:
            raise ValueError(f"line {row['line']}: sample outside the fixed cohort")
        if row["source"] == "edge":
            if key in edges:
                raise ValueError(f"line {row['line']}: duplicate edge key from line {edges[key]['line']}")
            edges[key] = row
        elif row["recv_ms"] <= final:
            cloud[key].append(row)
        else:
            excluded.append(row["line"])
    if not edges:
        raise ValueError("missing edge baseline")
    samples = [compare(key, edges.get(key), cloud.get(key, []), first, late_ms)
               for key in sorted(edges.keys() | cloud.keys())]
    counts = {tag: sum(tag in s["tags"] for s in samples) for tag in TAGS}
    counts.update(edge=len(edges), receipts=sum(map(len, cloud.values())),
                  review=sum(s["review"] for s in samples))
    return dict(first_ms=first, final_ms=final, late_ms=late_ms, counts=counts,
                excluded_lines=excluded, samples=samples)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", action="store_true", help="read bundled synthetic CSV")
    source.add_argument("--input", type=Path, help="edge and cloud CSV for one cohort")
    p.add_argument("--first-ms", type=int)
    p.add_argument("--final-ms", type=int)
    p.add_argument("--late-ms", type=int, default=LATE_MS)
    p.add_argument("--out", type=Path, help="write a new standalone HTML report")
    p.add_argument("--json", action="store_true", help="print line-level evidence")
    p.add_argument("--check", action="store_true", help="exit 1 on data quality issues")
    args = p.parse_args(argv)
    first, final = args.first_ms, args.final_ms
    if first is None and final is None and args.demo:
        first, final = 20000, 40000
    if first is None or final is None:
        p.error("specify both --first-ms and --final-ms")
    try:
        with (DEMO if args.demo else args.input).open(encoding="utf-8-sig", newline="") as f:
            result = audit(f, first, final, args.late_ms)
        result["synthetic_demo"] = args.demo
        if args.out:
            html = render(result)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            with args.out.open("x", encoding="utf-8", newline="") as f:
                f.write(html)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(" ".join(f"{k}={v}" for k, v in result["counts"].items()),
                  f"excluded={len(result['excluded_lines'])}")
        return int(args.check and result["counts"]["review"] > 0)
    except (ValueError, OSError, csv.Error) as exc:
        print(f"grid_quality: {exc}", file=sys.stderr)
        return 2


def evidence(s):
    edge = s["edge"]
    tags = list(s["tags"])
    if s["review"]:
        tags.append("review")
    labels = "".join(f'<span class="{"bad" if t in BLOCKERS else t}">{TAGS[t]}</span>'
                     for t in s["tags"]) or "<span>一致</span>"
    refs = []
    lines = []

    def add(r, comment):
        refs.append(str(r["line"]))
        row = [r["line"], "边缘" if r["source"] == "edge" else "云端",
               r["mode"], r["receipt"] or "—", r["sent_ms"], "—" if r["recv_ms"] is None else r["recv_ms"],
               *("空" if r[f] is None else r[f] for f in READINGS), comment or "—"]
        lines.append("<tr>" + "".join(f"<td>{escape(str(x))}</td>" for x in row) + "</tr>")

    if edge:
        add(edge, "、".join([f"{f} 缺失" for f in READINGS if edge[f] is None] +
                          [f"{f} 越界" for f in s["limits"]]))
    for r in s["cloud"]:
        notes = [f"{f} 与行 {line} 不同" for f, line in r["conflicts"].items()]
        notes.extend(f + (" 传输缺失" if f in r["lost"] else " 缺失") for f in r["blanks"])
        if r["duplicate_of"]:
            notes.append(f'重复行 {r["duplicate_of"]}')
        add(r["row"], "、".join(notes))
    delay = "—" if s["delay_ms"] is None else f'{s["delay_ms"]:,} ms'
    key = escape(s["key"])
    return (f'<details data-tags="{" ".join(tags)}" data-source="{key.rsplit("/",1)[0]}" '
            f'data-lines="{" ".join(refs)}"><summary><strong>{key}</strong>'
            f'<small>行 {", ".join(refs)}</small><small>{delay}</small><span>{labels}</span></summary>'
            '<div class="scroll"><table><thead><tr><th>CSV 行</th><th>来源</th><th>标记</th>'
            '<th>收据</th><th>采样 ms</th><th>接收 ms</th><th>mV</th><th>mA</th>'
            '<th>0.1 °C</th><th>核对依据</th></tr></thead>'
            f'<tbody>{"".join(lines)}</tbody></table></div></details>')


def render(result):
    c = result["counts"]
    n = c["edge"]
    origin = "模拟数据" if result["synthetic_demo"] else "自选 CSV"
    received = n - c["gap"]
    bars = []
    for label, added, missing in (("初查", 0, c["gap"]), ("复查", c["restored"], c["missing"])):
        strips = "".join(f'<i class="{color}" style="width:{100*k/n:.5f}%"></i>'
                         for color, k in (("hit", received), ("plus", added), ("lack", missing)))
        bars.append(f'<div class="bar">{label}<div>{strips}</div><b>{n-missing} / {n}</b></div>')
    keys = sorted({s["key"].rsplit("/", 1)[0] for s in result["samples"]})
    groups = "".join(f'<option>{escape(k)}</option>' for k in keys)
    counts = dict(c, all=len(result["samples"]))
    buttons = "".join(
        f'<button type="button" data-tag="{k}" aria-pressed="{str(k=="all").lower()}">'
        f'{label} <b>{counts[k]}</b></button>' for k, label in
        {"all": "全部", "review": "待核对", **TAGS}.items())
    records = "\n".join(map(evidence, result["samples"]))
    omitted = ", ".join(map(str, result["excluded_lines"])) or "无"
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>边缘与云端对账 · PacketLedger</title><style>{STYLE}</style>
<main>
<header>PACKETLEDGER　 /　风储遥测 <span>{origin} · 离线复核</span></header>
<h1>云端收齐了吗？</h1>
<p>边缘有 {n} 条采样，云端有 {c["receipts"]} 张收据。逐条核对后，匹配到 {n-c["missing"]} 条采样。
同一批数据在 {result["first_ms"]:,} ms 和 {result["final_ms"]:,} ms 各核对一次。</p>
<section>
<div class="coverage"><div><h2>采样覆盖率</h2>{"".join(bars)}
<p class="legend"><i class="hit"></i>初查已到 {received}　<i class="plus"></i>复查新增 {c["restored"]}　
<i class="lack"></i>复查仍缺 {c["missing"]}</p></div>
<aside><h2>复查仍缺</h2><output>{c["missing"]}</output> 条
<p>其中 {c["offline_missing"]} 条在采样时离线。仅凭标记无法确认丢失原因。</p></aside></div>
<p>新增的 {c["restored"]} 条中有 {c["backfilled"]} 条首次以补传方式送达。
按首达延迟 ≥ {result["late_ms"]:,} ms 计算，共有 {c["late"]} 条迟到。缺口和迟到可以重叠。</p>
</section>
<div class="cards">
<section><h2>数据质量 · 待核对 {c["review"]} 项</h2>
<p>仍缺、仅云端、字段缺失或数值与时间冲突都会进入复核。同一采样只计一次。仅有重复或迟到不影响通过。</p></section>
<section><h2>读数越界 · 边缘端 {c["limit"]} 条</h2>
<p>示例规则为电压低于 22 V 或高于 26 V、电流绝对值 ≥ 8 A、温度 ≥ 60 °C。独立统计，不影响数据质量验收。</p></section>
</div>
<h2>追溯原始记录</h2>
<p>点标签筛选，展开采样可对照 CSV 行号和原值。下列数字按设备、批次和序号去重，可以重叠。</p>
<div id="tags">{buttons}</div>
<div class="tools"><label>设备与批次 <select id="group"><option value="">全部</option>{groups}</select></label>
<label>CSV 行号 <input id="line" type="number" min="2" placeholder="如 4"></label>
<button type="button" id="reset">清除筛选</button>
<b id="total" aria-live="polite">{len(result["samples"])} 项</b></div>
<noscript>筛选需要启用脚本，所有记录仍可逐项展开。</noscript>
<section class="records">
<div class="head"><b>设备 / 批次 / 序号</b><b>CSV 行号</b><b>首达延迟</b><b>判定</b></div>
{records}
</section>
<footer>复查时间之后的云端收据行号（不纳入本次统计）　{omitted}<br>
本页仅用于离线核对和教学。时间使用同一毫秒基准。读数限值为模拟设置，未连接任何设备。</footer>
</main><script>{SCRIPT}</script></html>
"""


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f6f8;color:#182d41;font:15px/1.6 system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1090px;margin:auto;padding:34px 22px}header{color:#0a6962;font-weight:700;letter-spacing:.06em}
header span{float:right}h1{font-size:clamp(32px,5vw,50px);margin:20px 0 4px;letter-spacing:-.03em}
p,footer,small{color:#4d6070;margin:6px 0}h2{font-size:19px;margin:0}
section{padding:22px;background:white;border:1px solid #d6e1e8;border-radius:14px;margin:18px 0}
.coverage,.cards{display:grid;gap:22px;grid-template-columns:2fr 1fr}.cards{grid-template-columns:1fr 1fr;margin-bottom:32px}
.cards section{margin:0;border-top:4px solid #b44c37}.cards section+section{border-top-color:#bd8018}
.bar{display:grid;grid-template-columns:40px 1fr 85px;align-items:center;margin:17px 0;gap:10px}
.bar div{display:flex;border-radius:5px;overflow:hidden;height:22px}.bar b{text-align:right}.hit{background:#225378}
.plus{background:#0c927a}.lack{background:repeating-linear-gradient(-55deg,#b94e39 0 5px,#d97458 5px 8px)}
.legend i{display:inline-block;width:12px;height:12px;margin-right:5px;border-radius:2px}
aside{background:#f1f5f9;border-radius:12px;padding:14px 20px}output{font:bold 42px/1.15 system-ui;color:#a94226}
button,select,input{background:white;color:inherit;font:inherit;padding:6px 10px;border:1px solid #c6d3dd;border-radius:7px}
button,summary,select{cursor:pointer}button:hover,summary:hover{background:#eef6fa}button[aria-pressed=true]{background:#164d71;color:white}
input{width:98px}#tags,.tools{display:flex;flex-wrap:wrap;gap:7px;margin:16px 0}.tools{gap:14px;align-items:center}
#total{margin-left:auto}.records{padding:0;overflow:hidden}
summary,.head{display:grid;grid-template-columns:1.3fr 1fr .8fr 2.2fr;gap:10px;align-items:center;padding:13px 15px;overflow-wrap:anywhere}
.head{background:#e7edf2}details{border-top:1px solid #dfe6ec}summary::-webkit-details-marker{display:none}
strong:before{content:'＋ ';color:#08736c}details[open] strong:before{content:'− '}
summary span span{display:inline-block;padding:3px 7px;margin:2px;border-radius:5px;font-size:13px;background:#e7f4f2;color:#075e56}
summary .bad{background:#fce9e3;color:#982e15}summary .limit{background:#fff0ce;color:#805003}
.scroll{overflow:auto}table{width:100%;border-collapse:collapse;text-align:left;white-space:nowrap;background:#f5f9fb;font-size:14px}
td,th{padding:8px 12px;border-bottom:1px solid #dbe4ea}footer{font-size:13px}
@media(max-width:740px){main{padding:20px 12px}.cards,.coverage{grid-template-columns:1fr;gap:12px}header span{display:block;float:none}
section{padding:14px}summary{grid-template-columns:1fr 1fr}.head{display:none}summary>span{grid-column:1/-1}summary small:nth-child(3):before{content:'首达 '}}
"""

SCRIPT = """
const byId = id => document.getElementById(id);
const group = byId('group'), line = byId('line');
const buttons = document.querySelectorAll('[data-tag]');
const records = document.querySelectorAll('details');
let tag = 'all';
function refresh() {
  let count = 0;
  buttons.forEach(b => b.setAttribute('aria-pressed', String(tag === b.dataset.tag)));
  records.forEach(r => {
    const data = r.dataset;
    r.hidden = (group.value && data.source !== group.value)
      || (line.value && !data.lines.split(' ').includes(line.value))
      || (tag !== 'all' && !data.tags.split(' ').includes(tag));
    if (!r.hidden) count++;
  });
  byId('total').textContent = count ? count + ' 项' : '没有匹配项';
}
buttons.forEach(b => b.onclick = () => { tag = b.dataset.tag; refresh(); });
group.onchange = line.oninput = refresh;
byId('reset').onclick = () => { tag = 'all'; group.value = line.value = ''; refresh(); };
"""

if __name__ == "__main__":
    sys.exit(main())
