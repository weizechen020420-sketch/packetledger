"""Render a standalone, script-free clock diagnostic from clock_drift results."""
from html import escape


def graph(stream):
    rows = stream["points"]
    visible = [p for p in rows if p["flag"] != "slow"]
    low = min(-5, *(p["error_ms"] for p in visible))
    high = max(5, *(p["error_ms"] for p in visible))

    def y(value):
        return 28 + 155 * (high-value)/(high-low)

    def x(index):
        return 81 + index * 774 / (len(rows)-1)

    sep = x(stream["training"]-.5)
    marks = [f'<rect x="{sep:.1f}" y="12" width="{875-sep:.1f}" height="193" fill="#edf1fd"/>']
    for val in (high, 0, low):
        marks.append(f'<path d="M70 {y(val):.1f}H875" stroke="#bfccdf"/>'
                     f'<text x="59" y="{y(val)+5:.1f}" text-anchor="end">{val:.1f}</text>')
    for i in (0, stream["training"]-1, len(rows)-1):
        marks.append(f'<text x="{x(i):.1f}" y="229" text-anchor="middle">#{rows[i]["seq"]}</text>')
    for i, p in enumerate(rows):
        marks.append(f'<g transform="translate({x(i):.2f} 0)"><title>'
                     f'#{p["seq"]} · 往返 {p["rtt_ms"]} ms · 残差 {p["error_ms"]:+.3f} ms</title>')
        if p["flag"] == "slow":
            marks.append('<path d="M0 192l5 9h-10Z" fill="#946514"/>')
        elif p["flag"] == "miss":
            marks.append(f'<rect x="-3.7" y="{y(p["error_ms"])-3.7:.2f}" width="7.4" '
                         'height="7.4" fill="#b23d19"/>')
        else:
            marks.append(f'<circle cy="{y(p["error_ms"]):.2f}" r="3.2" fill="#264aca"/>')
        marks.append('</g>')
    return ('<svg viewBox="0 0 889 240" role="img" aria-label="按探测顺序排列的中点残差图，'
            '浅色为留出段，三角为慢响应，方块为越界点" xmlns="http://www.w3.org/2000/svg">'
            + "".join(marks) + '</svg>')


def panel(stream):
    labels = {"ok": "区间内", "miss": "越界", "slow": "慢响应"}
    decisions = {"pass": "可映射", "review": "暂停映射", "insufficient": "验证点不足"}
    points = stream["points"]
    status = stream["status"]
    title = escape(stream["device"]) + " / " + escape(stream["boot"])
    start = points[stream["training"]]["seq"]
    sign = f'{stream["drift_ppm"]:+.2f}'
    summary = (
        f'<section><div class="row"><h2>{title}</h2><b class="{status}">{decisions[status]}</b></div>'
        f'<div class="stats"><div>相对漂移<strong>{sign} ppm</strong></div>'
        f'<div>用于拟合<strong>{stream["anchors"]} / {stream["training"]}</strong></div>'
        f'<div>慢响应<strong>{len(stream["slow"])} 次</strong></div>'
        f'<div>区间越界<strong>{len(stream["misses"])} 次</strong></div></div>'
        f'<p>中点残差 · ms　横轴为探测序号，验证段始于 #{start}，有效验证点 {stream["usable_holdout"]} 个。</p>'
        f'<div class="scroll">{graph(stream)}</div>'
        f'<p class="legend"><span>● 区间内</span><span class="miss">■ 越界</span>'
        f'<span class="slow">▲ 慢响应，往返超过 {stream["limit_ms"]:g} ms，固定标在图底</span></p>'
    )
    table = "".join(
        f'<tr><td>#{p["seq"]}</td><td>{"拟合" if p["part"]=="fit" else "验证"}</td>'
        f'<td>{p["local_ms"]}</td><td>{p["rtt_ms"]}</td><td>{p["error_ms"]:+.3f}</td>'
        f'<td class="{p["flag"]}">{labels[p["flag"]]}</td></tr>'
        for p in points
    )
    return (summary + f'<details><summary>查看 {len(points)} 条探测明细</summary>'
            '<div class="scroll"><table><thead><tr><th>序号</th><th>阶段</th><th>设备时间 / ms</th>'
            '<th>往返 / ms</th><th>残差 / ms</th><th>状态</th></tr></thead>'
            f'<tbody>{table}</tbody></table></div></details></section>')


def render(streams, synthetic):
    banner = "合成实验" if synthetic else "导入记录"
    sample_note = ""
    if synthetic:
        sample_note = ('<aside><b>从 IMU-02 的第 61 次探测开始看。</b>设备在验证段改变走时速率，'
                       '去除两次慢响应后，剩余 18 个验证点全部越界。IMU-01 重启前后的时钟方向相反，'
                       '以启动批次分别拟合后两段均通过。</aside>')
    return (HEAD + f'<header>PacketLedger <span>{banner}　/　{len(streams)} 个启动批次</span></header>'
            '<main><h1>设备重启后，采样时钟还准吗？</h1>'
            '<p>网关发出请求，设备读出本地时间，网关收到回复。设备读数对应的网关时刻应夹在这两个时刻之间。'
            '用前 75% 的探测估计时钟关系，后 25% 单独检验。点击探测明细可逐行核对。</p>'
            + sample_note + "".join(panel(s) for s in streams)
            + '<footer>相对漂移为正表示每百万毫秒设备时间对应更多网关时间。'
              '残差取请求与回复的中点减去拟合时刻。慢响应不参与判定，其余点允许在实测区间两端各放宽 1 ms。'
              '区间内不能排除网络不对称带来的系统性偏差。报告离线生成，不修改设备时钟。</footer></main></html>\n')


HEAD = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>PacketLedger · 采样时钟复核</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f7fa;color:#14223a;font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}
header,main{width:min(100% - 32px,980px);margin:auto}header,.row,.legend{display:flex;align-items:center;gap:14px;flex-wrap:wrap}
header,.row{justify-content:space-between}header{font-weight:730;font-size:21px;padding:18px 0;border-bottom:1px solid #d4dce8}
h1{font-size:clamp(26px,4vw,38px);margin:26px 0 10px;line-height:1.3}h2,p{margin:0}
header span,section p,.stats,footer{color:#45607b;font-size:14px;font-weight:450}
section{margin-top:20px;border:1px solid #d9e0ea;border-radius:14px;background:white;padding:clamp(14px,3vw,30px)}
aside{padding:15px 20px;border-left:3px solid #264aca;background:#e8effd;margin:20px 0 26px}
.stats{display:grid;grid-template-columns:1.3fr 1fr 1fr 1fr;gap:12px;margin:20px 0 18px}
strong{display:block;color:#14223a;font:600 clamp(16px,2vw,22px)/1.7 ui-monospace,Menlo,monospace}
svg{width:100%;min-width:570px;display:block;font-size:15px;fill:#45607b;font-variant-numeric:tabular-nums}
.scroll{overflow:auto;max-height:380px}.pass,.ok,.legend,summary{color:#264aca}.review,.miss{color:#a73a18}.slow,.insufficient{color:#805500}
details{margin-top:20px;padding-top:14px;border-top:1px solid #d9e0ea}summary{cursor:pointer;font-weight:600}
table{min-width:570px;width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}
td,th{padding:7px;text-align:right;border-bottom:1px solid #d9e0ea}th{background:white;position:sticky;top:0}
footer{padding:24px 0 45px}@media(max-width:660px){.stats{grid-template-columns:1.2fr 1fr}.legend{gap:5px 12px}h2{font-size:20px}}
</style>"""
