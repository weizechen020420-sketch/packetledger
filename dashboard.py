"""A portable replay viewer. No backend, external assets, or inline event handlers."""

import json


def render(report: dict) -> str:
    """Embed the audit as inert JSON, including when identifiers contain HTML."""
    raw = json.dumps(report, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _PAGE.replace("__AUDIT__", raw.replace("<", r"\u003c"))


_PAGE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>PacketLedger · 采样序列回放</title>
<style>
:root{--blue:#264aca;--ink:#14223a;--dim:#52637b;--line:#d9e0ea;--orange:#a03c13;--pale:#f1f4f9;--mono:ui-monospace,Menlo,Consolas,monospace}
*{box-sizing:border-box}
body{margin:0;color:var(--ink);background:#f5f7fa;font:14px/1.5 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
header{background:#fff;border-bottom:1px solid var(--line)}
nav,main{max-width:1192px;padding:0 28px;margin:auto}
.row,nav,.controls,.legend,.title,.brand{display:flex;align-items:center;gap:10px}
.row,nav,.title{justify-content:space-between}
nav{height:66px;font-size:13px;color:var(--dim)}
.brand{font-size:21px;font-weight:740;color:var(--ink);letter-spacing:-.7px}
h1,h2,p,dl,dd{margin:0}
h1{font-size:clamp(25px,3vw,34px);letter-spacing:-1px}
h2{font-size:16px;letter-spacing:.1px}
.title{margin:29px 0 22px;flex-wrap:wrap}
.sub,dt,small,.legend,label{color:var(--dim);font-size:13px}
select,button{font:inherit;border:1px solid #cdd6e4;color:var(--ink);background:white;border-radius:7px;cursor:pointer;min-height:36px}
select{padding:0 10px;max-width:100%;font-weight:560}
button{padding:0 12px}
button:enabled:hover,select:hover{border-color:var(--blue);box-shadow:0 0 0 1px var(--blue)}
button:disabled{cursor:default;opacity:.45}
:focus-visible{outline:3px solid #386ae5;outline-offset:3px}
.primary{background:var(--blue);color:white;border-color:var(--blue);min-width:90px;font-weight:600}
.layout{display:grid;grid-template-columns:minmax(0,2.25fr) minmax(290px,1fr);gap:18px}
section,aside{background:#fff;border:1px solid var(--line);border-radius:14px;padding:23px;min-width:0;box-shadow:0 2px 3px #132c5b04}
.metrics{display:grid;grid-template-columns:repeat(3,1fr);margin-bottom:21px;border-bottom:1px solid var(--line);padding-bottom:18px}
.metrics>div+div{border-left:1px solid var(--line);padding-left:22px}
.metrics dd{font:600 28px/1.35 var(--mono);letter-spacing:-1.3px;margin-top:3px}
#missing{color:var(--orange)}
#grid{display:grid;grid-template-columns:repeat(15,minmax(0,1fr));gap:5px;margin:15px 0}
#grid button{padding:0 1px;border:1px solid transparent;border-radius:5px;min-height:34px;font:600 12px var(--mono);letter-spacing:-.45px}
#grid button:disabled{opacity:1}
.wait{background:var(--pale);color:#687487}
.got{background:#dae6ff;color:#173eaa}
.hole{background:repeating-linear-gradient(-45deg,#ffe6d6 0 4px,#fff2e8 4px 8px);color:#893100}
#grid .hole{border-color:#f4bea3}
#grid .now,.now{background:var(--blue);color:white}
.legend{gap:14px;flex-wrap:wrap;font-size:12px}
.legend i{display:inline-block;height:11px;width:11px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.pager button{min-height:26px;padding:0 7px;margin-left:3px}
.timeline{margin-top:23px;border-top:1px solid var(--line);padding-top:16px}
#chart{display:block;width:100%;height:64px;margin-top:10px}
#scrub{display:block;accent-color:var(--blue);cursor:pointer;width:100%;height:21px;margin:1px 0 14px}
.controls{gap:7px;flex-wrap:wrap}
.controls select{margin-left:auto;font:13px var(--mono)}
.code,dd,.stamp{font-family:var(--mono);font-variant-numeric:tabular-nums}
.code{color:var(--dim);overflow-wrap:anywhere}
#seq{font:600 25px var(--mono);margin:21px 0 9px}
#flags{display:flex;flex-wrap:wrap;gap:6px}
.tag{font-size:12px;border-radius:4px;padding:3px 8px;color:#193f9a;background:#e4eeff}
.warn{background:#ffeee2;color:var(--orange)}
.readings{margin:17px 0}
.readings>div{display:flex;justify-content:space-between;gap:6px;padding:8px 0;border-top:1px solid #e8ecf2;flex-wrap:wrap}
.readings dd{font-weight:550;text-align:right;overflow-wrap:anywhere}
.stamp{font-size:12px}
.notice{background:#f3f6fc;color:#364b6d;font-size:13px;line-height:1.7;border-radius:8px;padding:12px}
.audit{margin:18px 0 32px}
.scroller{overflow:auto}
table{margin-top:12px;border-collapse:collapse;width:100%;font:13px var(--mono);white-space:nowrap}
td,th{text-align:right;padding:11px 8px;border-bottom:1px solid #e5eaf2}
td:first-child,th:first-child{text-align:left}
th{font:500 13px -apple-system,sans-serif;color:var(--dim)}
tr:last-child td{border-bottom:none}
td button{color:var(--blue);padding:0;min-height:24px;border:none;font:inherit;background:transparent}
tr.chosen{background:#f2f6ff}
@media(max-width:940px){.layout{grid-template-columns:1fr}.readings{display:grid;grid-template-columns:1fr 1fr;column-gap:20px}}
@media(max-width:620px){
nav,main{padding:0 12px}nav{height:56px;font-size:11px}.brand{font-size:18px}.title{margin:20px 0 16px}
.layout{gap:12px}section,aside{padding:15px}.metrics dd{font-size:23px}.metrics>div+div{padding-left:12px}
#grid{grid-template-columns:repeat(9,minmax(0,1fr));gap:4px}#grid button{font-size:11px}
.legend{gap:8px}.readings{grid-template-columns:1fr}.controls button,.controls select{padding:0 7px}.controls{gap:5px}.primary{min-width:72px}
.audit .row{align-items:start;flex-direction:column}.audit{margin-top:12px}
}
</style>
</head>
<body>
<header><nav>
<div class="brand"><svg aria-hidden="true" width="30" height="30" viewBox="0 0 30 30" fill="#264aca"><path d="M1 3h18v6H1zM1 12h10v6H1zM1 21h18v6H1z"/><path d="M14 12h15v6H14z" fill="#fb8742"/></svg>PacketLedger</div>
<span>离线审计 &nbsp; / &nbsp; UTC</span>
</nav></header>
<main>
<div class="title">
<div><h1>采样序列回放</h1><p class="sub" id="overview"></p></div>
<div style="max-width:100%"><label for="stream">设备与启动批次 &nbsp;</label><select id="stream"></select></div>
</div>
<div class="layout">
<section aria-label="序列回放">
<dl class="metrics">
<div><dt>已收采样点</dt><dd id="accepted"></dd></div>
<div><dt>当前缺口</dt><dd id="missing"></dd></div>
<div><dt>最大序号</dt><dd id="high"></dd></div>
</dl>
<div class="row"><h2>采样序号</h2><div class="pager" id="pager" hidden><small id="range"></small>
<button id="back" aria-label="上一页">‹</button><button id="next" aria-label="下一页">›</button></div>
<small id="hint">点选序号，跳到首次接收</small></div>
<div id="grid"></div>
<div class="legend">
<span><i class="now"></i>当前</span><span><i class="got"></i>已收</span><span><i class="hole"></i>缺口</span><span><i class="wait"></i>尚未到达</span>
</div>
<div class="timeline">
<div class="row"><h2>缺口随接收次序的变化</h2><span class="code" id="position"></span></div>
<svg id="chart" viewBox="0 0 1000 64" preserveAspectRatio="none" role="img" aria-label="当前流的缺失采样数曲线">
<path id="area" fill="#fff0e2"/><path id="line" stroke="#df722c" stroke-width="2" vector-effect="non-scaling-stroke" fill="none"/>
<line id="cursor" y1="0" y2="64" stroke="#264aca" stroke-width="2" vector-effect="non-scaling-stroke"/>
</svg>
<input type="range" id="scrub" min="1" aria-label="接收次序">
<div class="controls">
<button id="play" class="primary">播放</button>
<button id="prevEvent" aria-label="上一条接收记录">上条</button>
<button id="nextEvent" aria-label="下一条接收记录">下条</button>
<button id="reset">起点</button>
<select id="speed" aria-label="播放速度"><option value="900">0.5×</option><option selected value="450">1×</option><option value="225">2×</option><option value="90">5×</option></select>
</div>
</div>
</section>
<aside>
<div class="row"><h2>接收记录</h2><span id="receipt" class="code"></span></div>
<div id="seq"></div>
<div id="flags"></div>
<dl class="readings">
<div><dt>采样时间</dt><dd class="stamp" id="sent"></dd></div>
<div><dt>接收时间</dt><dd class="stamp" id="recv"></dd></div>
<div><dt>传输延迟</dt><dd id="delay"></dd></div>
<div><dt>电压</dt><dd id="volt"></dd></div>
<div><dt>电流</dt><dd id="amp"></dd></div>
<div><dt>温度</dt><dd id="temp"></dd></div>
</dl>
<p id="note" class="notice"></p>
</aside>
</div>
<section class="audit">
<div class="row"><h2>最终核对</h2><small>全程统计 · 点击设备切换回放</small></div>
<div class="scroller"><table><thead><tr>
<th>设备 / 批次</th><th>接收</th><th>采样点</th><th>重复</th><th>冲突</th><th>迟到</th><th>告警</th><th>缺失</th>
</tr></thead><tbody id="rows"></tbody></table></div>
</section>
</main>
<script type="application/json" id="audit">__AUDIT__</script>
<script>
"use strict";
const $ = id => document.getElementById(id);
const set = (id, value) => { $(id).textContent = value; };
const {streams, events, summary} = JSON.parse($("audit").textContent);
const key = o => JSON.stringify([o.device, o.boot]);
const label = s => s.device + " / " + s.boot;
const groups = new Map(streams.map(s => [key(s), []]));
for (const e of events) groups.get(key(e)).push(e);
set("overview", summary.received + " 条接收记录 · " + summary.samples + " 个采样点 · " + streams.length + " 个数据流");
streams.forEach((s, index) => {
  $("stream").add(new Option(label(s), index));
  const row = $("rows").insertRow();
  const jump = document.createElement("button");
  jump.textContent = label(s);
  jump.onclick = () => { select(index); $("stream").focus(); };
  row.insertCell().append(jump);
  for (const name of ["received","samples","duplicates","conflicts","late","alarms","missing"]) {
    row.insertCell().textContent = s[name];
  }
});
let stream, data, first, highs, at, page, timer;
const PAGE = 90;
const x = i => 1000 * i / Math.max(1, data.length - 1);
function plot() {
  const peak = data.reduce((v,e) => Math.max(v,e.missing), 1);
  let path = "";
  // Keep the tallest gap in each horizontal pixel bucket.
  const step = Math.ceil(data.length / 1000);
  for (let i = 0; i < data.length; i += step) {
    let top = i;
    for (let j=i+1; j<Math.min(i+step,data.length); j++) {
      if (data[j].missing > data[top].missing) top = j;
    }
    path += (i ? "H" : "M") + x(i) + (i ? "V" : " ") + (61 - 55 * data[top].missing / peak);
  }
  path += "H1000";
  $("line").setAttribute("d", path);
  $("area").setAttribute("d", path + "V64H0Z");
}
function select(index) {
  stop();
  stream = streams[index];
  data = groups.get(key(stream));
  first = new Map();
  let high = 0;
  highs = data.map((e,i) => {
    if (!first.has(e.seq)) first.set(e.seq,i);
    return high = Math.max(high,e.seq);
  });
  $("stream").value = index;
  $("scrub").max = data.length;
  Array.from($("rows").rows).forEach((r,i) => r.classList.toggle("chosen", i === index));
  plot();
  const peak = data.reduce((v,e) => Math.max(v,e.missing), 0);
  const start = data.findIndex(e => e.missing === peak);
  let end = start;
  while (end+1 < data.length && data[end+1].missing === peak) end++;
  go(peak ? start + Math.floor((end-start)/3) : 0);
}
function paintGrid() {
  const a = page * PAGE + 1, b = Math.min(stream.max_seq, a + PAGE - 1);
  $("pager").hidden = stream.max_seq <= PAGE;
  $("hint").hidden = !$("pager").hidden;
  $("back").disabled = page === 0;
  $("next").disabled = b === stream.max_seq;
  set("range", a + "–" + b);
  $("grid").style.gridTemplateColumns = b > 999 ? "repeat(auto-fit,minmax(62px,1fr))" : "";
  const cells = document.createDocumentFragment();
  for (let n=a; n<=b; n++) {
    const i = first.get(n);
    const cell = document.createElement("button");
    const state = n === data[at].seq ? "now" : i <= at ? "got" : n <= highs[at] ? "hole" : "wait";
    cell.className = state;
    cell.textContent = n;
    cell.title = n + " · " + ({now:"当前",got:"已收",hole:"缺口",wait:"尚未到达"})[state];
    cell.setAttribute("aria-label",cell.title);
    cell.disabled = i === undefined;
    cell.onclick = () => { stop(); go(i); };
    cells.append(cell);
  }
  $("grid").replaceChildren(cells);
}
function tag(text, warn = false) {
  const span = document.createElement("span");
  span.className = warn ? "tag warn" : "tag";
  span.textContent = text;
  $("flags").append(span);
}
function stamp(ms) {
  return Number.isFinite(new Date(ms).valueOf()) ? new Date(ms).toISOString().replace("T"," ").slice(0,-1) : String(ms);
}
function go(i) {
  at = Math.min(data.length-1, Math.max(0,i));
  if (at === data.length-1) stop();
  const e = data[at];
  page = Math.floor((e.seq-1) / PAGE);
  paintGrid();
  set("accepted", highs[at] - e.missing);
  set("missing", e.missing);
  set("high", highs[at]);
  set("position", (at+1) + " / " + data.length);
  $("scrub").value = at+1;
  $("prevEvent").disabled = at === 0;
  $("nextEvent").disabled = at === data.length-1;
  $("play").disabled = data.length === 1;
  for (const name of ["x1","x2"]) $("cursor").setAttribute(name,x(at));
  set("receipt",e.receipt);
  set("seq","#" + e.seq);
  set("sent",stamp(e.sent_ms));
  set("recv",stamp(e.recv_ms));
  set("delay",(e.recv_ms-e.sent_ms)+" ms");
  set("volt",(e.mv/1000).toFixed(3)+" V");
  set("amp",(e.ma/1000).toFixed(3)+" A");
  set("temp",(e.temp_dc/10).toFixed(1)+" °C");
  $("flags").replaceChildren();
  const change = e.missing - (data[at-1]?.missing || 0);
  tag(({sample:"首次接收",duplicate:"重复包",conflict:"数据冲突"})[e.kind], e.kind === "conflict");
  if (e.reordered) tag("乱序");
  if (e.late) tag("迟到",true);
  for (const a of e.alarms) tag(a === "current" ? "电流告警" : a === "temperature" ? "温度告警" : a, true);
  const note = e.kind === "duplicate" ? "该序号的采样内容已收到。保留接收记录，不增加采样点。"
    : e.kind === "conflict" ? "该序号已有不同内容。此处展示本次收到的值，原采样保持不变。"
    : change < 0 ? "这条记录填补了序号 " + e.seq + " 的缺口。" + (e.missing ? "仍缺 " + e.missing + " 个采样点。" : "当前序列已连续。")
    : change > 0 ? "收到更大的序号，新增 " + change + " 个缺口。后续补传仍可填补。"
    : e.missing ? "仍有 " + e.missing + " 个序号未收到。沿时间轴向后查看补传情况。"
    : "从 1 到 " + highs[at] + " 的采样均已收到。更大的序号暂不计入缺口。";
  set("note", note);
}
function stop() {
  clearInterval(timer);
  timer = null;
  set("play","▶ 播放");
}
function play() {
  if (timer) { stop(); return; }
  if (at === data.length-1) go(0);
  timer = setInterval(() => go(at+1),Number($("speed").value));
  set("play","Ⅱ 暂停");
}
$("stream").onchange = e => select(Number(e.target.value));
$("scrub").oninput = e => { stop(); go(Number(e.target.value)-1); };
$("back").onclick = () => { stop(); page--; paintGrid(); };
$("next").onclick = () => { stop(); page++; paintGrid(); };
$("play").onclick = play;
$("speed").onchange = () => { if (timer) { stop(); play(); } };
$("prevEvent").onclick = () => { stop(); go(at-1); };
$("nextEvent").onclick = () => { stop(); go(at+1); };
$("reset").onclick = () => { stop(); go(0); };
select(0);
</script>
</body>
</html>"""
