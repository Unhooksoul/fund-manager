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


def pie_chart(items, title="资产占比", w=420, h=260, drill_field=""):
    """items: [(label, value)] 环形饼图 + 图例。drill_field: 下钻维度（如 account/product）。"""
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
        dr = (' data-drill="{}" data-key="{}"'.format(escape(drill_field), escape(str(label)))) if drill_field else ''
        svg.append('<path d="{}" fill="{}" stroke="var(--panel)" stroke-width="2" class="drillable"{}><title>{}: {:.2f} ({:.1f}%)</title></path>'
                   .format(d, _color(i), dr, escape(str(label)), value, value / total * 100))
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


def bar_chart(items, title="", w=640, h=260, value_fmt=None, color="#3b82f6", drill_field=""):
    """柱状图。items: [(label, value)]

    条目较多（>=7）或标签较长时自动切换为横向条形图，名称完整显示不再重叠。
    drill_field: 下钻维度（account/product/tier/month），非空时元素可点击联动明细。
    """
    if not items:
        return _empty(title or "柱状图", w, h)
    labels = [str(lb) for lb, _ in items]
    horizontal = len(items) >= 7 or max(len(x) for x in labels) > 8
    if horizontal:
        return _hbar_chart(items, title, w, h, value_fmt, color, drill_field)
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
        dr = (' data-drill="{}" data-key="{}"'.format(escape(drill_field), escape(str(label)))) if drill_field else ''
        cls = ' class="drillable"' if drill_field else ''
        # 整组可点击：用透明热区覆盖柱身+数值+标签
        svg.append('<g{}{}>'.format(cls, dr))
        svg.append('<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="3" fill="{}"{}>'
                   '<title>{}: {}</title></rect>'.format(
                       x, y, bw, bh, color if not isinstance(color, list) else color[i % len(color)],
                       cls, escape(str(label)), (value_fmt or _fmt)(value)))
        svg.append('<text x="{:.1f}" y="{:.1f}" font-size="10" fill="var(--ink)" text-anchor="middle">{}</text>'
                   .format(x + bw / 2, y - 4, (value_fmt or _fmt)(value)))
        lb = str(label)
        if len(lb) > 7:
            lb = lb[:6] + "…"
        svg.append('<text x="{:.1f}" y="{}" font-size="10" fill="var(--muted)" text-anchor="middle">{}</text>'
                   .format(pad_l + slot * i + slot / 2, h - 16, escape(lb)))
        svg.append('<rect x="{:.1f}" y="{}" width="{:.1f}" height="{}" fill="transparent"/>'.format(
            pad_l + slot * i, pad_t, slot, plot_h + 22))
        svg.append('</g>')
    if title:
        svg.append('<text x="{}" y="16" font-size="12" font-weight="600" fill="var(--ink)">{}</text>'
                   .format(pad_l, escape(title)))
    svg.append("</svg>")
    return "".join(svg)


def _hbar_chart(items, title="", w=640, h=260, value_fmt=None, color="#3b82f6", drill_field=""):
    """横向条形图：适合条目多、名称长的场景，左侧完整显示名称。"""
    n = len(items)
    # 展示名：过长截断，括号未闭合时回退到括号前
    disp = []
    for lb, _ in items:
        s = str(lb)
        if len(s) > 14:
            cut = s[:13]
            if cut.count("（") > cut.count("）"):
                cut = cut.split("（")[0]
            elif cut.count("(") > cut.count(")"):
                cut = cut.split("(")[0]
            s = cut.rstrip(" （(") + "…"
        disp.append(s)
    # 左侧留白随最长名称自适应，避免文字被裁
    label_w = max((len(s) for s in disp), default=4) * 12 + 18
    pad_l = int(min(max(110, label_w), w * 0.42))
    pad_r, pad_t, pad_b = 64, 34, 14
    # 每条至少 26px 高，保证名称不挤在一起
    h = max(h, n * 26 + pad_t + pad_b)
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    max_v = max((v for _, v in items), default=0) or 1
    svg = [_svg_open(w, h)]
    # 竖向网格线
    for i in range(5):
        x = pad_l + plot_w * i / 4
        val = max_v * i / 4
        svg.append('<line x1="{:.1f}" y1="{}" x2="{:.1f}" y2="{}" stroke="var(--line)"/>'.format(x, pad_t, x, pad_t + plot_h))
        svg.append('<text x="{:.1f}" y="{}" font-size="10" fill="var(--muted-2)" text-anchor="middle">{}</text>'
                   .format(x, pad_t - 8, (value_fmt or _fmt)(val)))
    row = plot_h / n
    bh = min(row * 0.62, 22)
    for i, (label, value) in enumerate(items):
        cy = pad_t + row * i + row / 2
        bw = plot_w * value / max_v
        fill = color if not isinstance(color, list) else color[i % len(color)]
        dr = (' data-drill="{}" data-key="{}"'.format(escape(drill_field), escape(str(label)))) if drill_field else ''
        cls = ' class="drillable"' if drill_field else ''
        svg.append('<g{}{}>'.format(cls, dr))
        svg.append('<rect x="{}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="3" fill="{}"{}>'
                   '<title>{}: {}</title></rect>'.format(
                       pad_l, cy - bh / 2, max(bw, 1), bh, fill, cls,
                       escape(str(label)), (value_fmt or _fmt)(value)))
        svg.append('<text x="{}" y="{:.1f}" font-size="11" fill="var(--ink)" text-anchor="end">{}</text>'
                   .format(pad_l - 8, cy + 4, escape(disp[i])))
        svg.append('<text x="{:.1f}" y="{:.1f}" font-size="10" fill="var(--muted)">{}</text>'
                   .format(pad_l + bw + 6, cy + 4, (value_fmt or _fmt)(value)))
        svg.append('<rect x="0" y="{:.1f}" width="{}" height="{:.1f}" fill="transparent"/>'.format(
            pad_t + row * i, w, row))
        svg.append('</g>')
    if title:
        svg.append('<text x="{}" y="16" font-size="12" font-weight="600" fill="var(--ink)">{}</text>'
                   .format(8, escape(title)))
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
        svg.append('<g class="drillable" data-drill="month" data-key="{}">'.format(escape(p["month"])))
        if p["amount"] > 0:
            svg.append('<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="2" fill="var(--brand)">'
                       '<title>{} 到期 {}</title></rect>'.format(
                           x - bw / 2, pad_t + plot_h - bh, bw, bh, p["month"], _fmt(p["amount"])))
        svg.append('<rect x="{:.1f}" y="{}" width="{:.1f}" height="{}" fill="transparent"/>'.format(
            pad_l + slot * i, pad_t, slot, plot_h + 26))
        svg.append('</g>')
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


def discount_trend_chart(data, w=680, h=300, title=""):
    """本金折现趋势图。

    data: calc.discount_trend 返回值。
    柱=当月到期本金（浅），实线=累计名义本金，虚线=累计折现本金，
    两线之间填充=时间折损。全部内联 SVG，离线可用。
    """
    if not data or not data.get("points"):
        return _empty(title or "本金折现趋势", w, h)
    pts = data["points"]
    pad_l, pad_r, pad_t, pad_b = 58, 16, 42, 40
    plot_w, plot_h = w - pad_l - pad_r, h - pad_t - pad_b
    max_v = max(max(p["cum_nominal"] for p in pts), 1)
    svg = [_svg_open(w, h)]

    def X(i):
        return pad_l + (plot_w * i / max(len(pts) - 1, 1))

    def Y(v):
        return pad_t + plot_h - plot_h * v / max_v

    # 横向网格
    for i in range(5):
        yy = pad_t + plot_h * i / 4
        val = max_v * (1 - i / 4)
        svg.append('<line x1="{}" y1="{:.1f}" x2="{}" y2="{:.1f}" stroke="var(--line)"/>'.format(pad_l, yy, w - pad_r, yy))
        svg.append('<text x="{}" y="{:.1f}" font-size="10" fill="var(--muted-2)" text-anchor="end">{}</text>'
                   .format(pad_l - 6, yy + 3, _fmt(val)))

    # 当月本金柱
    max_bar = max((p["nominal"] for p in pts), default=0) or 1
    slot = plot_w / max(len(pts), 1)
    bw = min(slot * 0.5, 18)
    for i, p in enumerate(pts):
        svg.append('<g class="drillable" data-drill="month" data-key="{}">'.format(escape(p["month"])))
        if p["nominal"] > 0:
            bh = (plot_h * 0.32) * p["nominal"] / max_bar
            svg.append('<rect x="{:.1f}" y="{:.1f}" width="{:.1f}" height="{:.1f}" rx="2" fill="var(--fill-2)">'
                       '<title>{} 到期本金 {}</title></rect>'.format(
                           X(i) - bw / 2, pad_t + plot_h - bh, bw, bh, p["month"], _fmt(p["nominal"])))
        svg.append('<rect x="{:.1f}" y="{}" width="{:.1f}" height="{}" fill="transparent"/>'.format(
            X(i) - slot / 2, pad_t, slot, plot_h))
        svg.append('</g>')

    nom = [(X(i), Y(p["cum_nominal"])) for i, p in enumerate(pts)]
    disc = [(X(i), Y(p["cum_discounted"])) for i, p in enumerate(pts)]
    # 折损填充（名义线与折现线之间）
    area_pts = " ".join("{:.1f} {:.1f}".format(x, y) for x, y in nom)
    area_pts += " " + " ".join("{:.1f} {:.1f}".format(x, y) for x, y in reversed(disc))
    svg.append('<polygon points="{}" fill="var(--amber)" opacity="0.12"/>'.format(area_pts))
    nom_s = " ".join("{:.1f} {:.1f}".format(x, y) for x, y in nom)
    disc_s = " ".join("{:.1f} {:.1f}".format(x, y) for x, y in disc)
    svg.append('<polyline points="{}" fill="none" stroke="var(--brand)" stroke-width="2.5"/>'.format(nom_s))
    svg.append('<polyline points="{}" fill="none" stroke="var(--green)" stroke-width="2.5" stroke-dasharray="6 4"/>'.format(disc_s))
    # 数值标注放到图内左上角（图例下方），避免两条线终点接近时标签重叠
    svg.append('<text x="{}" y="32" font-size="11" font-weight="600" fill="var(--brand)">名义 {}</text>'.format(
        pad_l + 226, _fmt(data["total_nominal"])))
    svg.append('<text x="{}" y="32" font-size="11" font-weight="600" fill="var(--green)">折现 {}</text>'.format(
        pad_l + 330, _fmt(data["total_discounted"])))
    # X 轴标签：最多 8 个，避免拥挤
    step = max(1, (len(pts) + 7) // 8)
    for i, p in enumerate(pts):
        if i % step == 0 or i == len(pts) - 1:
            svg.append('<text x="{:.1f}" y="{}" font-size="9" fill="var(--muted)" text-anchor="middle">{}</text>'
                       .format(X(i), h - 18, p["month"][2:]))
    # 图例
    lx = pad_l
    svg.append('<rect x="{}" y="8" width="10" height="10" rx="2" fill="var(--brand)"/><text x="{}" y="17" font-size="10" fill="var(--muted)">累计本金</text>'.format(lx, lx + 14))
    svg.append('<line x1="{}" y1="13" x2="{}" y2="13" stroke="var(--green)" stroke-width="2.5" stroke-dasharray="6 4"/><text x="{}" y="17" font-size="10" fill="var(--muted)">折现后</text>'.format(lx + 96, lx + 128, lx + 132))
    svg.append('<rect x="{}" y="8" width="10" height="10" rx="2" fill="var(--fill-2)"/><text x="{}" y="17" font-size="10" fill="var(--muted)">当月到期</text>'.format(lx + 212, lx + 226))
    if title:
        svg.append('<text x="{}" y="17" font-size="10" fill="var(--muted-2)" text-anchor="end">{}</text>'
                   .format(w - pad_r, escape(title)))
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
