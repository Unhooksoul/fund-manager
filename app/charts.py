"""离线 SVG 图表：账户占比饼图、分档柱状图、到期预测折线图、实际利率对比。

全部生成内联 SVG，不依赖任何 CDN / JavaScript 库，适配拾光坞离线环境。
"""
import colorsys
from markupsafe import escape

PALETTE = ["#3b82f6", "#f59e0b", "#10b981", "#ef4444", "#8b5cf6",
           "#06b6d4", "#ec4899", "#84cc16", "#f97316", "#6366f1"]


def _color(i):
    return PALETTE[i % len(PALETTE)]


def _svg_open(w, h, extra=""):
    return ('<svg viewBox="0 0 {} {}" width="100%" height="{}" '
            'preserveAspectRatio="xMidYMid meet" xmlns="http://www.w3.org/2000/svg" {}>'
            .format(w, h, h, extra))


def _fmt(v):
    if abs(v) >= 10000:
        return "{:.1f}万".format(v / 10000)
    return "{:.0f}".format(v)


def pie_chart(items, title="资产占比", w=420, h=260):
    """items: [(label, value)] 环形饼图 + 图例。"""
    total = sum(v for _, v in items if v > 0)
    if not total:
        return _empty(title, w, h)
    cx, cy, r_out, r_in = 130, 130, 100, 62
    svg = [_svg_open(w, h)]
    angle = -90.0
    for i, (label, value) in enumerate(items):
        if value <= 0:
            continue
        sweep = value / total * 360.0
        a1, a2 = angle, angle + sweep
        import math
        rad = math.radians
        large = 1 if sweep > 180 else 0
        x1, y1 = cx + r_out * math.cos(rad(a1)), cy + r_out * math.sin(rad(a1))
        x2, y2 = cx + r_out * math.cos(rad(a2)), cy + r_out * math.sin(rad(a2))
        x3, y3 = cx + r_in * math.cos(rad(a2)), cy + r_in * math.sin(rad(a2))
        x4, y4 = cx + r_in * math.cos(rad(a1)), cy + r_in * math.sin(rad(a1))
        d = ("M {:.2f} {:.2f} A {} {} 0 {} 1 {:.2f} {:.2f} "
             "L {:.2f} {:.2f} A {} {} 0 {} 0 {:.2f} {:.2f} Z").format(
                 x1, y1, r_out, r_out, large, x2, y2, x3, y3, r_in, r_in, large, x4, y4)
        svg.append('<path d="{}" fill="{}" stroke="var(--panel)" stroke-width="2"><title>{}: {:.2f} ({:.1f}%)</title></path>'
                   .format(d, _color(i), escape(str(label)), value, value / total * 100))
        angle = a2
    svg.append('<text x="{}" y="{}" text-anchor="middle" font-size="13" fill="var(--muted)">{}</text>'
               .format(cx, cy - 4, escape(title)))
    svg.append('<text x="{}" y="{}" text-anchor="middle" font-size="17" font-weight="700" fill="var(--ink)">{}</text>'
               .format(cx, cy + 18, _fmt(total)))
    # 图例
    ly = 34
    for i, (label, value) in enumerate(items[:8]):
        svg.append('<rect x="262" y="{}" width="12" height="12" rx="2" fill="{}"/>'.format(ly - 10, _color(i)))
        name = str(label)
        if len(name) > 10:
            name = name[:9] + "…"
        svg.append('<text x="280" y="{}" font-size="11" fill="var(--ink)">{}</text>'.format(ly, escape(name)))
        svg.append('<text x="{}" y="{}" font-size="11" fill="var(--muted)" text-anchor="end">{:.0f}%</text>'
                   .format(w - 8, ly, value / total * 100))
        ly += 24
    svg.append("</svg>")
    return "".join(svg)


def bar_chart(items, title="", w=640, h=260, value_fmt=None, color="#3b82f6"):
    """纵向柱状图。items: [(label, value)]"""
    if not items:
        return _empty(title or "柱状图", w, h)
    pad_l, pad_r, pad_t, pad_b = 52, 12, 34, 46
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    max_v = max(v for _, v in items) or 1
    svg = [_svg_open(w, h)]
    # 网格线
    for i in range(5):
        y = pad_t + plot_h * i / 4
        val = max_v * (1 - i / 4)
        svg.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" stroke="var(--line)"/>'.format(pad_l, y, w - pad_r, y))
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="var(--muted-2)" text-anchor="end">{}</text>'
                   .format(pad_l - 6, y + 3, (value_fmt or _fmt)(val)))
    n = len(items)
    slot = plot_w / n
    bw = min(slot * 0.62, 46)
    for i, (label, value) in enumerate(items):
        bh = plot_h * value / max_v
        x = pad_l + slot * i + (slot - bw) / 2
        y = pad_t + plot_h - bh
        svg.append('<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="3" fill="{}">'
                   '<title>{}: {}</title></rect>'.format(
                       x, y, bw, bh, color if not isinstance(color, list) else color[i % len(color)],
                       escape(str(label)), (value_fmt or _fmt)(value)))
        svg.append('<text x="{:.1f}" y="{:.1f}" font-size="10" fill="var(--ink)" text-anchor="middle">{}</text>'
                   .format(x + bw / 2, y - 4, _fmt(value)))
        lb = str(label)
        if len(lb) > 7:
            lb = lb[:6] + "…"
        svg.append('<text x="{:.1f}" y="{}" font-size="10" fill="var(--muted)" text-anchor="middle">{}</text>'
                   .format(pad_l + slot * i + slot / 2, h - 16, escape(lb)))
    if title:
        svg.append('<text x="{}" y="16" font-size="12" font-weight="600" fill="var(--ink)">{}</text>'
                   .format(pad_l, escape(title)))
    svg.append("</svg>")
    return "".join(svg)


def forecast_chart(points, w=680, h=280):
    """到期资金预测：柱形（每月到期）+ 折线（累计）。points: [{month,amount,cumulative}]"""
    if not points:
        return _empty("到期预测", w, h)
    pad_l, pad_r, pad_t, pad_b = 56, 14, 34, 52
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    max_v = max(max(p["amount"] for p in points), max(p["cumulative"] for p in points)) or 1
    svg = [_svg_open(w, h)]
    for i in range(5):
        y = pad_t + plot_h * i / 4
        val = max_v * (1 - i / 4)
        svg.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" stroke="var(--line)"/>'.format(pad_l, y, w - pad_r, y))
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="var(--muted-2)" text-anchor="end">{}</text>'
                   .format(pad_l - 6, y + 3, _fmt(val)))
    n = len(points)
    slot = plot_w / n
    bw = min(slot * 0.5, 30)
    line_pts = []
    for i, p in enumerate(points):
        x = pad_l + slot * i + slot / 2
        bh = plot_h * p["amount"] / max_v
        if p["amount"] > 0:
            svg.append('<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="2" fill="var(--brand)">'
                       '<title>{} 到期 {}</title></rect>'.format(
                           x - bw / 2, pad_t + plot_h - bh, bw, bh, p["month"], _fmt(p["amount"])))
        cy = pad_t + plot_h - plot_h * p["cumulative"] / max_v
        line_pts.append((x, cy))
        if i % 2 == 0 or i == n - 1:
            svg.append('<text x="{:.1f}" y="{}" font-size="9" fill="var(--muted)" text-anchor="middle">{}</text>'
                       .format(x, h - 16, p["month"][2:]))
    poly = " ".join("{:.1f} {:.1f}".format(x, y) for x, y in line_pts)
    svg.append('<polyline points="{}" fill="none" stroke="#f59e0b" stroke-width="2.5"/>'.format(poly))
    for x, y in line_pts:
        svg.append('<circle cx="{:.1f}" cy="{:.1f}" r="2.5" fill="#f59e0b"/>'.format(x, y))
    svg.append('<rect x="{}" y="8" width="10" height="10" rx="2" fill="var(--brand)"/><text x="{}" y="17" font-size="10" fill="var(--muted)">每月到期</text>'
               .format(pad_l, pad_l + 14))
    svg.append('<line x1="{}" y1="13" x2="{}" y2="13" stroke="#f59e0b" stroke-width="2.5"/><text x="{}" y="17" font-size="10" fill="var(--muted)">累计到账</text>'
               .format(pad_l + 90, pad_l + 108, pad_l + 112))
    svg.append("</svg>")
    return "".join(svg)


def rate_compare_chart(items, w=640, h=240):
    """预期利率 vs 实际利率 对比条形图。items: [(label, expected, actual)]"""
    if not items:
        return _empty("利率对比", w, h)
    pad_l, pad_r, pad_t = 130, 20, 26
    plot_w = w - pad_l - pad_r
    row_h = min(38, (h - pad_t - 10) / len(items))
    max_v = max(max(e or 0, a or 0) for _, e, a in items) or 1
    svg = [_svg_open(w, h)]
    for i, (label, exp, act) in enumerate(items):
        y = pad_t + i * row_h
        lb = str(label)
        if len(lb) > 12:
            lb = lb[:11] + "…"
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="var(--ink)" text-anchor="end">{}</text>'
                   .format(pad_l - 8, y + row_h / 2, escape(lb)))
        for j, (val, color) in enumerate(((exp or 0, "var(--line-strong)"), (act or 0, "#10b981"))):
            bw = plot_w * val / max_v
            svg.append('<rect x="{}" y="{:.1f}" width="{:.1f}" height="{}" rx="2" fill="{}">'
                       '<title>{}: {:.3f}%</title></rect>'.format(
                           pad_l, y + 2 + j * (row_h / 2 - 2), bw, row_h / 2 - 5, color,
                           "预期" if j == 0 else "实际", val))
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="#10b981">实际 {:.2f}%</text>'
                   .format(pad_l + 6, y + row_h - 3, act or 0))
    svg.append('<rect x="{}" y="6" width="10" height="10" rx="2" fill="var(--line-strong)"/><text x="{}" y="15" font-size="10" fill="var(--muted)">预期</text>'
               .format(pad_l, pad_l + 14))
    svg.append('<rect x="{}" y="6" width="10" height="10" rx="2" fill="#10b981"/><text x="{}" y="15" font-size="10" fill="var(--muted)">实际</text>'
               .format(pad_l + 56, pad_l + 70))
    svg.append("</svg>")
    return "".join(svg)


def growth_projection_chart(current_assets, annual_rate, years=5, w=640, h=240):
    """资产增长预测：按当前加权平均利率复利预测未来 years 年。"""
    pts = []
    for y in range(years + 1):
        pts.append((y, current_assets * (1 + annual_rate / 100.0) ** y))
    pad_l, pad_r, pad_t, pad_b = 56, 16, 30, 34
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    max_v = max(v for _, v in pts) or 1
    svg = [_svg_open(w, h)]
    for i in range(4):
        yy = pad_t + plot_h * i / 3
        svg.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" stroke="var(--line)"/>'.format(pad_l, yy, w - pad_r, yy))
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="var(--muted-2)" text-anchor="end">{}</text>'
                   .format(pad_l - 6, yy + 3, _fmt(max_v * (1 - i / 3))))
    coords = []
    for i, (y, v) in enumerate(pts):
        x = pad_l + plot_w * i / years
        yy = pad_t + plot_h - plot_h * v / max_v
        coords.append((x, yy))
        svg.append('<circle cx="{:.1f}" cy="{:.1f}" r="3" fill="#8b5cf6"/>'.format(x, yy))
        svg.append('<text x="{:.1f}" y="{:.1f}" font-size="10" fill="var(--muted)" text-anchor="middle">{}</text>'
                   .format(x, yy - 8, _fmt(v)))
        svg.append('<text x="{:.1f}" y="{}" font-size="10" fill="var(--muted)" text-anchor="middle">{}年后</text>'
                   .format(x, h - 8, y))
    poly = " ".join("{:.1f} {:.1f}".format(x, y) for x, y in coords)
    area = "{} {:.1f} {:.1f} {:.1f} {:.1f}".format(poly, coords[-1][0], pad_t + plot_h, coords[0][0], pad_t + plot_h)
    svg.append('<polygon points="{}" fill="var(--fill)" opacity="0.6"/>'.format(area))
    svg.append('<polyline points="{}" fill="none" stroke="#8b5cf6" stroke-width="2.5"/>'.format(poly))
    svg.append('<text x="{}" y="14" font-size="11" fill="var(--muted)">按年化 {:.2f}% 复利预测</text>'.format(pad_l, annual_rate))
    svg.append("</svg>")
    return "".join(svg)


def _empty(title, w, h):
    return ('<svg viewBox="0 0 {} {}" width="100%" height="{}" xmlns="http://www.w3.org/2000/svg">'
            '<text x="{}" y="{}" text-anchor="middle" font-size="13" fill="var(--muted-2)">暂无数据</text></svg>'
            .format(w, h, h, w / 2, h / 2))
