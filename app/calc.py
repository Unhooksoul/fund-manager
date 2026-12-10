"""存款计算逻辑：利息、剩余天数、分档汇总、账户统计、预测、实际利率。"""
from collections import defaultdict
from datetime import date, datetime, timedelta


def parse_date(value):
    if not value or not str(value).strip():
        return None
    value = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(value[:10], fmt).date()
        except ValueError:
            pass
    try:  # Excel 序列号
        serial = float(value)
        return date(1899, 12, 30) + timedelta(days=int(serial))
    except (ValueError, OverflowError):
        return None


def remaining_days(maturity_date, today=None):
    d = parse_date(maturity_date)
    if d is None:
        return None
    return (d - (today or date.today())).days


def compute_interest(principal, rate, term_days):
    """利息 = 本金 × 年利率% × 天数 / 365。rate 为百分数值，如 2.85。"""
    try:
        return round(float(principal) * float(rate) / 100.0 * float(term_days) / 365.0, 2)
    except (TypeError, ValueError):
        return 0.0


def actual_annual_rate(principal, actual_interest, days):
    """实际年化利率(%) = 实际利息 / 本金 / 实际天数 × 365 × 100。"""
    try:
        p = float(principal)
        if p <= 0 or not days or days <= 0:
            return None
        return round(float(actual_interest) / p / float(days) * 365.0 * 100.0, 4)
    except (TypeError, ValueError):
        return None


def compute_actual_days(start_date, settled_date, term_days=None):
    s, e = parse_date(start_date), parse_date(settled_date)
    if s and e:
        return (e - s).days or None
    try:
        d = int(term_days)
        return d if d > 0 else None
    except (TypeError, ValueError):
        return None


def enrich(row, today=None):
    """给一条 deposit 记录补充计算字段。"""
    d = dict(row)
    d["remaining"] = remaining_days(d.get("maturity_date"), today)
    r = d.get("remaining")
    if r is None:
        d["status"], d["tier"] = "无日期", "未知"
    elif r < 0:
        d["status"], d["tier"] = "已到期", "已到期"
    elif r <= 30:
        d["status"], d["tier"] = "即将到期", "30天内"
    elif r <= 90:
        d["status"], d["tier"] = "正常", "90天内"
    elif r <= 180:
        d["status"], d["tier"] = "正常", "180天内"
    elif r <= 365:
        d["status"], d["tier"] = "正常", "一年内"
    else:
        d["status"], d["tier"] = "正常", "一年以上"
    return d


def by_product(rows, today=None):
    """按产品名维度统计（用于资产结构）；同一账户多笔同类会各自成项。"""
    import re
    groups = defaultdict(lambda: {"count": 0, "principal": 0.0, "interest": 0.0, "total": 0.0})
    for d in (enrich(r, today) for r in rows):
        raw_name = (d.get("product") or "").strip()
        if not raw_name:
            cat = (d.get("category") or "").strip()
            raw_name = cat if cat and cat != "存款" else "未分类"
        # 去掉卡号等长数字、压缩空白，保留可读的产品名
        raw_name = re.sub(r"\d{8,}", "", raw_name)
        raw_name = re.sub(r"\s+", " ", raw_name).strip(" -")
        # 名称过长时截断，便于图表展示（图表会再做括号友好的省略）
        key = raw_name[:20] if raw_name else "未分类"
        g = groups[key]
        g["count"] += 1
        g["principal"] += float(d["principal"] or 0)
        g["interest"] += float(d["interest"] or 0)
        g["total"] += float(d["total"] or 0)
    total = sum(g["total"] for g in groups.values())
    out = []
    for name, g in groups.items():
        g = dict(g); g["name"] = name
        g["share"] = round((g["total"] / total * 100) if total else 0, 2)
        for k in ("principal", "interest", "total"):
            g[k] = round(g[k], 2)
        out.append(g)
    out.sort(key=lambda x: x["total"], reverse=True)
    return out


def due_within(rows, days, today=None):
    """未来 N 天内到期的金额与笔数。"""
    today = today or date.today()
    amount, count = 0.0, 0
    for raw in rows:
        r = dict(raw)
        d = parse_date(r.get("maturity_date"))
        if not d:
            continue
        delta = (d - today).days
        if 0 <= delta <= days:
            amount += float(r.get("total") or 0)
            count += 1
    return round(amount, 2), count


def projected_annual_income(rows):
    """按各笔本金与年化推算未来 12 个月预计收益（简化：按剩余期限折算）。"""
    from datetime import date as _date
    today = _date.today()
    total = 0.0
    for raw in rows:
        r = dict(raw)
        p = float(r.get("principal") or 0)
        rate = float(r.get("rate") or 0)
        if p <= 0:
            continue
        if rate > 0:
            total += p * rate / 100.0
        else:
            # 无利率时用到期利息按剩余年数折算
            interest = float(r.get("interest") or 0)
            d = parse_date(r.get("maturity_date"))
            if d and interest:
                days = max((d - today).days, 1)
                total += interest / days * 365
    return round(total, 2)


def risk_profile(rows, today=None):
    """简单的风险评估：集中度（最大账户占比）与到期集中度。"""
    accts = by_account(rows, today)
    if not accts:
        return {"concentration": 0, "level": "无数据", "note": ""}
    top = accts[0]
    conc = top["share"]
    if conc >= 60:
        level, note = "偏高", "单一账户占比过高，建议分散"
    elif conc >= 40:
        level, note = "中等", "资产较集中，可适度分散"
    else:
        level, note = "良好", "账户分布较均衡"
    return {"concentration": round(conc, 2), "top_account": top["account"],
            "level": level, "note": note}


TIER_ORDER = ["已到期", "30天内", "90天内", "180天内", "一年内", "一年以上", "未知"]


def summarize(rows, today=None):
    """按剩余时间分档汇总（沿用旧表逻辑）。"""
    enriched = [enrich(r, today) for r in rows]
    total_principal = sum(float(d["principal"] or 0) for d in enriched)
    total_interest = sum(float(d["interest"] or 0) for d in enriched)
    total_assets = sum(float(d["total"] or 0) for d in enriched)

    tiers = {name: {"count": 0, "principal": 0.0, "interest": 0.0, "total": 0.0}
             for name in TIER_ORDER}
    for d in enriched:
        t = tiers[d["tier"]]
        t["count"] += 1
        t["principal"] += float(d["principal"] or 0)
        t["interest"] += float(d["interest"] or 0)
        t["total"] += float(d["total"] or 0)

    weighted_rate = (total_interest / total_principal * 100) if total_principal else 0
    for t in tiers.values():
        t["share"] = (t["principal"] / total_principal * 100) if total_principal else 0
    return {
        "rows": enriched,
        "count": len(enriched),
        "total_principal": round(total_principal, 2),
        "total_interest": round(total_interest, 2),
        "total_assets": round(total_assets, 2),
        "weighted_rate": round(weighted_rate, 3),
        "tiers": tiers,
        "today": (today or date.today()).isoformat(),
    }


def by_account(rows, today=None):
    """按账户分类统计资产。"""
    groups = defaultdict(lambda: {"count": 0, "principal": 0.0, "interest": 0.0,
                                  "total": 0.0, "expiring": 0})
    for d in (enrich(r, today) for r in rows):
        acc = (d.get("account") or "未分类").strip() or "未分类"
        g = groups[acc]
        g["count"] += 1
        g["principal"] += float(d["principal"] or 0)
        g["interest"] += float(d["interest"] or 0)
        g["total"] += float(d["total"] or 0)
        if d["remaining"] is not None and 0 <= d["remaining"] <= 90:
            g["expiring"] += 1
    total = sum(g["total"] for g in groups.values())
    out = []
    for name, g in groups.items():
        g = dict(g)
        g["account"] = name
        g["share"] = (g["total"] / total * 100) if total else 0
        for k in ("principal", "interest", "total"):
            g[k] = round(g[k], 2)
        g["share"] = round(g["share"], 2)
        out.append(g)
    out.sort(key=lambda x: x["total"], reverse=True)
    return out


def maturity_forecast(rows, months=12, today=None):
    """未来 N 个月到期资金预测（按月汇总本息）。"""
    today = today or date.today()
    buckets = defaultdict(float)
    counts = defaultdict(int)
    for raw in rows:
        r = dict(raw)
        d = parse_date(r.get("maturity_date"))
        if not d:
            continue
        key = d.strftime("%Y-%m")
        buckets[key] += float(r.get("total") or 0)
        counts[key] += 1
    out, cumulative = [], 0.0
    for i in range(months + 1):
        y = today.year + (today.month - 1 + i) // 12
        m = (today.month - 1 + i) % 12 + 1
        key = "{:04d}-{:02d}".format(y, m)
        val = round(buckets.get(key, 0), 2)
        cumulative += val
        out.append({"month": key, "amount": val, "count": counts.get(key, 0),
                    "cumulative": round(cumulative, 2)})
    return out


def history_summary(rows):
    """历史结清资产的实际利率统计。"""
    rates, total_interest, total_principal, total_actual = [], 0.0, 0.0, 0.0
    for raw in rows:
        r = dict(raw)
        p = float(r.get("principal") or 0)
        ai = r.get("actual_interest")
        rate = r.get("actual_rate")
        if ai is not None:
            total_interest += float(ai)
            total_actual += float(r.get("actual_total") or 0)
            total_principal += p
        if rate is not None:
            rates.append(float(rate))
    avg_rate = sum(rates) / len(rates) if rates else None
    return {
        "count": len(rows),
        "settled_count": sum(1 for r in rows if dict(r).get("actual_interest") is not None),
        "total_principal": round(total_principal, 2),
        "total_actual_interest": round(total_interest, 2),
        "total_actual_amount": round(total_actual, 2),
        "avg_actual_rate": round(avg_rate, 3) if avg_rate is not None else None,
    }
