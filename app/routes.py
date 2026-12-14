"""Web 路由：仪表盘、存款理财、账户统计、历史、保单、坏账、设置、导入导出。"""
import io
import json
import os
from datetime import date, datetime

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

from . import calc, charts, db, notifier, scheduler
from .auth import login_required

bp = Blueprint("main", __name__)


def get_conn():
    if "conn" not in g:
        g.conn = db.connect(current_db_path())
    return g.conn


def current_db_path():
    from flask import current_app
    return current_app.config["DB_PATH"]


def money(value):
    try:
        return "{:,.2f}".format(float(value or 0))
    except (ValueError, TypeError):
        return "0.00"


def close_conn(exc=None):
    conn = g.pop("conn", None)
    if conn is not None:
        conn.close()


def inject_globals():
    conn = get_conn()
    from flask import request as req
    logo_name = db.get_setting(conn, "custom_logo", "")
    return {
        "app_name": db.get_setting(conn, "app_name", "资金管理"),
        "today": date.today().isoformat(),
        "username": session.get("username", ""),
        "has_custom_logo": bool(logo_name),
        "active_nav": req.endpoint,
    }


def logo_dir():
    from flask import current_app
    d = os.path.join(current_app.config["DATA_DIR"], "branding")
    os.makedirs(d, exist_ok=True)
    return d


@bp.route("/branding/logo")
def branding_logo():
    conn = get_conn()
    name = db.get_setting(conn, "custom_logo", "")
    if name:
        path = os.path.join(logo_dir(), name)
        if os.path.exists(path):
            return send_file(path, max_age=3600)
    # 默认：返回内联 SVG 图标
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
           '<rect width="64" height="64" rx="14" fill="#f59e0b"/>'
           '<text x="32" y="44" font-size="38" font-family="Arial" font-weight="bold" '
           'fill="#fff" text-anchor="middle">¥</text></svg>')
    from flask import Response
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "max-age=3600"})


@bp.route("/favicon.ico")
@bp.route("/favicon")
def favicon():
    return branding_logo()


def _float(value, default=0.0):
    try:
        return float(value)
    except (ValueError, TypeError):
        return default


def _int(value, default=0):
    try:
        return int(value)
    except (ValueError, TypeError):
        return default


# ---------- 仪表盘（概览 + 账户统计已合并） ----------
@bp.route("/")
@login_required
def dashboard():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits ORDER BY maturity_date").fetchall()
    summary = calc.summarize(rows)
    accounts = calc.by_account(rows)
    products = calc.by_product(rows)
    expiring = sorted(
        [r for r in summary["rows"] if r["remaining"] is not None and -7 <= r["remaining"] <= 90],
        key=lambda x: x["remaining"] or 0,
    )[:12]
    forecast = calc.maturity_forecast(rows, months=12)
    due30_amt, due30_cnt = calc.due_within(rows, 30)
    due90_amt, due90_cnt = calc.due_within(rows, 90)
    projected_income = calc.projected_annual_income(rows)
    risk = calc.risk_profile(rows)
    # 平均利率（算术平均）：各账户 + 总平均，替代原「加权平均利率」
    avg_rates = calc.average_rates(rows)

    # 本金折现趋势：提供「总资产 + 各账户」多视角，前端切换
    try:
        discount_rate = float(db.get_setting(conn, "discount_rate", "3.0") or 3.0)
    except (ValueError, TypeError):
        discount_rate = 3.0
    discount_all = calc.discount_trend(rows, discount_rate)
    discount_by_account = {}
    for a in accounts:
        discount_by_account[a["account"]] = calc.discount_trend(rows, discount_rate, account=a["account"])

    pie = charts.pie_chart([(a["account"], a["total"]) for a in accounts], "账户资产占比",
                           drill_field="account")
    tier_bar = charts.bar_chart(
        [(n, summary["tiers"][n]["total"]) for n in calc.TIER_ORDER if summary["tiers"][n]["count"]],
        "到期分档资金", color="#3b82f6", drill_field="tier")
    product_bar = charts.bar_chart(
        [(p["name"], p["total"]) for p in products], "资产结构（按产品）", color="#8b5cf6",
        drill_field="product")
    # 各账户本金条形图（务实：用户关注本金）
    principal_bar = charts.bar_chart(
        [(a["account"], a["principal"]) for a in accounts], "各账户本金", color="#3b82f6",
        drill_field="account")
    # 账户统计独有模块并入：各账户到期利息
    interest_bar = charts.bar_chart(
        [(a["account"], a["interest"]) for a in accounts], "各账户到期利息", color="#10b981",
        drill_field="account")
    # 各账户平均利率（含总平均，用柱状图展示）
    rate_items = [(a, r) for a, r in avg_rates["by_account"].items()]
    rate_items.append(("总平均", avg_rates["overall"]))
    rate_bar = charts.bar_chart(rate_items, "各账户平均利率",
                                value_fmt=lambda v: "{:.2f}%".format(v), color="#f59e0b",
                                drill_field="account")

    # 明细数据：前端下钻关联用（账户/产品/档位/月份 → 构成它的存款）
    drill_rows = []
    for d in summary["rows"]:
        drill_rows.append({
            "id": d.get("id"),
            "account": d.get("account") or "",
            "product": d.get("product") or "",
            "principal": round(float(d.get("principal") or 0), 2),
            "interest": round(float(d.get("interest") or 0), 2),
            "total": round(float(d.get("total") or 0), 2),
            "maturity_date": d.get("maturity_date") or "",
            "month": (str(d.get("maturity_date") or ""))[:7],
            "tier": d.get("tier") or "未知",
            "remaining": d.get("remaining"),
            "rate": calc.deposit_rate(d),
        })
    forecast_svg = charts.forecast_chart(forecast)
    discount_svg = charts.discount_trend_chart(discount_all, title="总资产")
    discount_svgs = {"总资产": discount_svg}
    # 前端视角数据：__all__ = 总资产，其余按账户名
    discount_views = {"__all__": discount_all}
    for name, d in discount_by_account.items():
        discount_svgs[name] = charts.discount_trend_chart(d, title=name)
        discount_views[name] = d
    growth_svg = charts.growth_projection_chart(
        summary["total_assets"], avg_rates["overall"], years=5)
    return render_template("dashboard.html", summary=summary, accounts=accounts,
                           products=products, expiring=expiring, forecast=forecast,
                           pie=pie, tier_bar=tier_bar, product_bar=product_bar,
                           principal_bar=principal_bar, interest_bar=interest_bar,
                           rate_bar=rate_bar,
                           forecast_svg=forecast_svg, growth_svg=growth_svg,
                           discount_all=discount_all, discount_by_account=discount_by_account,
                           discount_svg=discount_svg, discount_svgs=discount_svgs,
                           discount_views=discount_views, discount_rate=discount_rate,
                           due30_amt=due30_amt, due30_cnt=due30_cnt,
                           due90_amt=due90_amt, due90_cnt=due90_cnt,
                           projected_income=projected_income, risk=risk,
                           avg_rates=avg_rates, drill_rows=drill_rows)


@bp.route("/accounts")
@login_required
def accounts():
    """账户统计已并入概览：旧地址重定向，避免书签失效。"""
    return redirect(url_for("main.dashboard"))


# ---------- 存款管理 ----------
@bp.route("/deposits")
@login_required
def deposits():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits ORDER BY maturity_date").fetchall()
    summary = calc.summarize(rows)
    accounts = calc.by_account(rows)
    return render_template("deposits.html", summary=summary, accounts=accounts)


@bp.route("/deposits/new", methods=["GET", "POST"])
@bp.route("/deposits/<int:dep_id>/edit", methods=["GET", "POST"])
@login_required
def deposit_form(dep_id=None):
    conn = get_conn()
    row = None
    if dep_id:
        row = conn.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
        if row is None:
            flash("记录不存在", "error")
            return redirect(url_for("main.deposits"))
    if request.method == "POST":
        f = request.form
        principal = _float(f.get("principal"))
        rate = _float(f.get("rate"))
        # 期限：前端可选 天/月/年，统一换算为天数存储
        term_value = _float(f.get("term_value"))
        term_unit = (f.get("term_unit") or "day").strip()
        if term_value:
            if term_unit == "month":
                term_days = int(round(term_value * 30.4375))
            elif term_unit == "year":
                term_days = int(round(term_value * 365))
            else:
                term_days = int(round(term_value))
        else:
            term_days = _int(f.get("term_days"))
        # 若填写了起息日且未填到期日，可按期限推算到期日
        start_date = f.get("start_date", "").strip()
        maturity = f.get("maturity_date", "").strip()
        if not maturity and start_date and term_days > 0:
            from datetime import timedelta
            sd = calc.parse_date(start_date)
            if sd:
                maturity = (sd + timedelta(days=term_days)).isoformat()
        interest_raw = str(f.get("interest") or "").strip()
        if interest_raw == "":
            interest = calc.compute_interest(principal, rate, term_days)
        else:
            interest = _float(interest_raw)
        total = _float(f.get("total"), principal + interest)
        values = (
            f.get("account", "").strip(), f.get("product", "").strip(),
            principal, interest, total, maturity,
            f.get("note", "").strip(), rate, start_date,
            term_days, f.get("category", "存款").strip(),
        )
        try:
            if row:
                conn.execute(
                    "UPDATE deposits SET account=?,product=?,principal=?,interest=?,total=?,"
                    "maturity_date=?,note=?,rate=?,start_date=?,term_days=?,category=?,"
                    "updated_at=datetime('now','localtime') WHERE id=?",
                    values + (dep_id,),
                )
                action, flash_msg = "编辑存款", "已更新存款记录"
            else:
                conn.execute(
                    "INSERT INTO deposits(account,product,principal,interest,total,maturity_date,"
                    "note,rate,start_date,term_days,category) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    values,
                )
                action, flash_msg = "新增存款", "已新增存款记录"
            conn.commit()
            db.log_op(conn, session.get("username"), action, f.get("account", ""))
            flash(flash_msg, "ok")
        except Exception as exc:
            flash("保存失败：" + str(exc)[:200], "error")
        return redirect(url_for("main.deposits"))
    # 期限回显：按天数反推一个合适单位
    term_value, term_unit = "", "day"
    if row and row["term_days"]:
        td = int(row["term_days"])
        if td % 365 == 0:
            term_value, term_unit = td // 365, "year"
        elif td % 30 == 0:
            term_value, term_unit = td // 30, "month"
        else:
            term_value, term_unit = td, "day"
    return render_template("deposit_form.html", row=row,
                           accounts=db.accounts_preset_list(conn),
                           term_value=term_value, term_unit=term_unit)


def _purge_attachments(conn, dep_id):
    """删除某条存款的全部附件（数据库记录 + 磁盘文件），避免孤儿文件。"""
    rows = conn.execute("SELECT * FROM attachments WHERE owner_type='deposit' AND owner_id=?",
                        (dep_id,)).fetchall()
    for a in rows:
        path = os.path.join(attachment_dir(), a["stored_name"])
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
    conn.execute("DELETE FROM attachments WHERE owner_type='deposit' AND owner_id=?", (dep_id,))


@bp.route("/deposits/<int:dep_id>/delete", methods=["POST"])
@login_required
def deposit_delete(dep_id):
    """删除存款：移入历史归档，可恢复；同时清理其附件。"""
    conn = get_conn()
    row = conn.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
    if row:
        _archive(conn, row, "删除")
        _purge_attachments(conn, dep_id)
        conn.execute("DELETE FROM deposits WHERE id=?", (dep_id,))
        conn.commit()
        db.log_op(conn, session.get("username"), "删除存款到历史", row["account"])
        flash("已删除并移入历史记录", "ok")
    return redirect(url_for("main.deposits"))


# ---------- 存款详情与附件 ----------
def attachment_dir():
    from flask import current_app
    d = os.path.join(current_app.config["DATA_DIR"], "attachments")
    os.makedirs(d, exist_ok=True)
    return d


ALLOWED_ATTACH_EXT = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp",  # 图片
    ".pdf",  # PDF
    ".txt", ".csv", ".md",  # 文本
    ".doc", ".docx", ".xls", ".xlsx",  # 文档
    ".zip", ".rar", ".7z",  # 压缩
}
PREVIEW_INLINE = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".pdf", ".txt", ".csv", ".md"}


@bp.route("/deposits/<int:dep_id>")
@login_required
def deposit_detail(dep_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
    if row is None:
        flash("记录不存在", "error")
        return redirect(url_for("main.deposits"))
    d = calc.enrich(row)
    files = conn.execute(
        "SELECT * FROM attachments WHERE owner_type='deposit' AND owner_id=? ORDER BY id DESC",
        (dep_id,)).fetchall()
    return render_template("deposit_detail.html", d=d, files=files)


@bp.route("/deposits/<int:dep_id>/attachments", methods=["POST"])
@login_required
def attachment_upload(dep_id):
    conn = get_conn()
    row = conn.execute("SELECT id FROM deposits WHERE id=?", (dep_id,)).fetchone()
    if not row:
        flash("记录不存在", "error")
        return redirect(url_for("main.deposits"))
    files = request.files.getlist("files")
    saved = 0
    for fs in files:
        if not fs or not fs.filename:
            continue
        ext = os.path.splitext(fs.filename)[1].lower()
        if ext not in ALLOWED_ATTACH_EXT:
            flash("不支持的附件类型：{}".format(ext or fs.filename), "error")
            continue
        stored = "{}_{}{}".format(dep_id, os.urandom(8).hex(), ext)
        path = os.path.join(attachment_dir(), stored)
        try:
            fs.save(path)
            size = os.path.getsize(path)
            if size > 10 * 1024 * 1024:
                os.remove(path)
                flash("单个附件不能超过 10MB", "error")
                continue
            conn.execute(
                "INSERT INTO attachments(owner_type,owner_id,filename,stored_name,size,mime) "
                "VALUES('deposit',?,?,?,?,?)",
                (dep_id, fs.filename[:200], stored, size, fs.mimetype or "application/octet-stream"))
            saved += 1
        except OSError as exc:
            flash("附件保存失败：" + str(exc)[:100], "error")
    conn.commit()
    if saved:
        db.log_op(conn, session.get("username"), "上传附件", "存款#{} {}个".format(dep_id, saved))
        flash("已上传 {} 个附件".format(saved), "ok")
    return redirect(url_for("main.deposit_detail", dep_id=dep_id))


def _get_attachment(aid):
    return None


@bp.route("/attachments/<int:aid>/preview")
@login_required
def attachment_preview(aid):
    conn = get_conn()
    a = conn.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if not a:
        abort(404)
    path = os.path.join(attachment_dir(), a["stored_name"])
    if not os.path.exists(path):
        abort(404)
    ext = os.path.splitext(a["stored_name"])[1].lower()
    inline = ext in PREVIEW_INLINE
    return send_file(path, mimetype=a["mime"] or None, as_attachment=not inline,
                     download_name=a["filename"], conditional=True)


@bp.route("/attachments/<int:aid>/download")
@login_required
def attachment_download(aid):
    conn = get_conn()
    a = conn.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    if not a:
        abort(404)
    path = os.path.join(attachment_dir(), a["stored_name"])
    if not os.path.exists(path):
        abort(404)
    return send_file(path, as_attachment=True, download_name=a["filename"], conditional=True)


@bp.route("/attachments/<int:aid>/delete", methods=["POST"])
@login_required
def attachment_delete(aid):
    conn = get_conn()
    a = conn.execute("SELECT * FROM attachments WHERE id=?", (aid,)).fetchone()
    dep_id = None
    if a:
        dep_id = a["owner_id"]
        path = os.path.join(attachment_dir(), a["stored_name"])
        try:
            if os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
        conn.execute("DELETE FROM attachments WHERE id=?", (aid,))
        conn.commit()
        db.log_op(conn, session.get("username"), "删除附件", a["filename"])
        flash("附件已删除", "ok")
    if dep_id:
        return redirect(url_for("main.deposit_detail", dep_id=dep_id))
    return redirect(url_for("main.deposits"))


@bp.route("/deposits/recalc", methods=["POST"])
@login_required
def deposits_recalc():
    conn = get_conn()
    rows = conn.execute("SELECT id,principal,rate,term_days FROM deposits WHERE rate>0 AND term_days>0").fetchall()
    for r in rows:
        interest = calc.compute_interest(r["principal"], r["rate"], r["term_days"])
        conn.execute("UPDATE deposits SET interest=?,total=?,updated_at=datetime('now','localtime') WHERE id=?",
                     (interest, round(_float(r["principal"]) + interest, 2), r["id"]))
    conn.commit()
    db.log_op(conn, session.get("username"), "重算利息", "{} 条".format(len(rows)))
    flash("已重新计算 {} 条记录".format(len(rows)), "ok")
    return redirect(url_for("main.deposits"))


# ---------- 到期结清 / 实际利率 ----------
@bp.route("/deposits/<int:dep_id>/settle", methods=["GET", "POST"])
@login_required
def settle_form(dep_id):
    conn = get_conn()
    row = conn.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
    if row is None:
        flash("记录不存在", "error")
        return redirect(url_for("main.deposits"))
    if request.method == "POST":
        f = request.form
        settled_date = f.get("settled_date", "").strip() or date.today().isoformat()
        actual_total_raw = str(f.get("actual_total") or "").strip()
        actual_interest_raw = str(f.get("actual_interest") or "").strip()
        principal = _float(row["principal"])
        if actual_total_raw:
            actual_total = _float(actual_total_raw)
            actual_interest = round(actual_total - principal, 2)
        else:
            actual_interest = _float(actual_interest_raw)
            actual_total = round(principal + actual_interest, 2)
        days = calc.compute_actual_days(row["start_date"], settled_date, row["term_days"])
        actual_rate = calc.actual_annual_rate(principal, actual_interest, days)
        _archive(conn, row, "结清", actual_interest, actual_total, actual_rate,
                 settled_date, days)
        _purge_attachments(conn, dep_id)
        conn.execute("DELETE FROM deposits WHERE id=?", (dep_id,))
        conn.commit()
        db.log_op(conn, session.get("username"), "结清存款",
                  "{} 实际利息 {}".format(row["account"], actual_interest))
        flash("已结清并归档，实际年化利率 {}".format(
            "{:.3f}%".format(actual_rate) if actual_rate is not None else "无法计算"), "ok")
        return redirect(url_for("main.history"))
    return render_template("settle_form.html", row=row)


def _archive(conn, row, action, actual_interest=None, actual_total=None,
             actual_rate=None, settled_date="", actual_days=None):
    conn.execute(
        "INSERT INTO history(ref_id,action,account,product,principal,interest,total,"
        "maturity_date,start_date,term_days,rate,category,note,actual_interest,"
        "actual_total,actual_rate,settled_date,actual_days) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (row["id"], action, row["account"], row["product"], row["principal"],
         row["interest"], row["total"], row["maturity_date"], row["start_date"],
         row["term_days"], row["rate"], row["category"], row["note"],
         actual_interest, actual_total, actual_rate, settled_date, actual_days),
    )


# ---------- 历史记录 ----------
@bp.route("/history")
@login_required
def history():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM history ORDER BY archived_at DESC, id DESC").fetchall()
    enriched = []
    for r in rows:
        d = dict(r)
        d["expected_rate"] = _float(d.get("rate"))
        enriched.append(d)
    stats = calc.history_summary(rows)
    compare = [(d["account"] + " " + (d["product"] or "")[:8],
                d["expected_rate"], d.get("actual_rate")) for d in enriched
               if d.get("actual_rate") is not None]
    rate_svg = charts.rate_compare_chart(compare[:12])
    return render_template("history.html", rows=enriched, stats=stats, rate_svg=rate_svg)


@bp.route("/history/<int:hid>/restore", methods=["POST"])
@login_required
def history_restore(hid):
    conn = get_conn()
    h = conn.execute("SELECT * FROM history WHERE id=?", (hid,)).fetchone()
    if h:
        conn.execute(
            "INSERT INTO deposits(account,product,principal,interest,total,maturity_date,"
            "note,rate,start_date,term_days,category) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (h["account"], h["product"], h["principal"], h["interest"], h["total"],
             h["maturity_date"], h["note"], h["rate"], h["start_date"],
             h["term_days"], h["category"]),
        )
        conn.execute("DELETE FROM history WHERE id=?", (hid,))
        conn.commit()
        db.log_op(conn, session.get("username"), "恢复历史资产", h["account"])
        flash("已恢复到存款列表", "ok")
    return redirect(url_for("main.history"))


@bp.route("/history/<int:hid>/delete", methods=["POST"])
@login_required
def history_delete(hid):
    conn = get_conn()
    h = conn.execute("SELECT account FROM history WHERE id=?", (hid,)).fetchone()
    conn.execute("DELETE FROM history WHERE id=?", (hid,))
    conn.commit()
    db.log_op(conn, session.get("username"), "删除历史记录", h["account"] if h else "")
    flash("历史记录已永久删除", "ok")
    return redirect(url_for("main.history"))


@bp.route("/history/clear", methods=["POST"])
@login_required
def history_clear():
    conn = get_conn()
    n = conn.execute("SELECT COUNT(*) FROM history").fetchone()[0]
    conn.execute("DELETE FROM history")
    conn.commit()
    db.log_op(conn, session.get("username"), "清空历史记录", "{} 条".format(n))
    flash("已清空 {} 条历史记录".format(n), "ok")
    return redirect(url_for("main.history"))


# ---------- 保单（独立模块，完整增删改） ----------
@bp.route("/insurance")
@login_required
def insurance():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM insurance ORDER BY id").fetchall()
    total_coverage = sum(_float(r["coverage"]) for r in rows)
    total_premium = sum(_float(r["premium"]) for r in rows)
    return render_template("insurance.html", rows=rows,
                           total_coverage=total_coverage, total_premium=total_premium)


@bp.route("/insurance/new", methods=["GET", "POST"])
@bp.route("/insurance/<int:iid>/edit", methods=["GET", "POST"])
@login_required
def insurance_form(iid=None):
    conn = get_conn()
    row = None
    if iid:
        row = conn.execute("SELECT * FROM insurance WHERE id=?", (iid,)).fetchone()
        if row is None:
            flash("保单不存在", "error")
            return redirect(url_for("main.insurance"))
    if request.method == "POST":
        f = request.form
        vals = (
            f.get("name", "").strip(), f.get("company", "").strip(),
            f.get("policy_no", "").strip(), _float(f.get("coverage")),
            f.get("product", "").strip(), f.get("start_date", "").strip(),
            f.get("valid_until", "").strip(), _float(f.get("premium")),
            f.get("channel", "").strip(), f.get("phone", "").strip(),
            f.get("note", "").strip(),
        )
        try:
            if row:
                conn.execute(
                    "UPDATE insurance SET name=?,company=?,policy_no=?,coverage=?,product=?,"
                    "start_date=?,valid_until=?,premium=?,channel=?,phone=?,note=? WHERE id=?",
                    vals + (iid,))
                flash("已更新保单", "ok")
            else:
                conn.execute(
                    "INSERT INTO insurance(name,company,policy_no,coverage,product,"
                    "start_date,valid_until,premium,channel,phone,note) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)", vals)
                flash("已新增保单", "ok")
            conn.commit()
            db.log_op(conn, session.get("username"), "保单保存", f.get("name", ""))
        except Exception as exc:
            flash("保存失败：" + str(exc)[:200], "error")
        return redirect(url_for("main.insurance"))
    return render_template("insurance_form.html", row=row)


@bp.route("/insurance/<int:iid>/delete", methods=["POST"])
@login_required
def insurance_delete(iid):
    conn = get_conn()
    conn.execute("DELETE FROM insurance WHERE id=?", (iid,))
    conn.commit()
    db.log_op(conn, session.get("username"), "删除保单", str(iid))
    flash("已删除保单", "ok")
    return redirect(url_for("main.insurance"))


# ---------- 坏账（独立模块，不纳入存款统计） ----------
@bp.route("/debts")
@login_required
def debts():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM bad_debts ORDER BY id").fetchall()
    total_owe = sum(_float(r["owe"]) for r in rows)
    total_principal = sum(_float(r["principal"]) for r in rows)
    return render_template("debts.html", rows=rows,
                           total_owe=total_owe, total_principal=total_principal)


# ---------- 设置 ----------
@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    conn = get_conn()
    if request.method == "POST":
        f = request.form
        db.set_setting(conn, "app_name", f.get("app_name", "资金管理").strip())
        db.set_setting(conn, "remind_days", f.get("remind_days", "").strip())
        db.set_setting(conn, "remind_time", f.get("remind_time", "08:00").strip())
        db.set_setting(conn, "digest_enabled", "1" if f.get("digest_enabled") else "0")
        db.set_setting(conn, "accounts_preset", f.get("accounts_preset", "").strip())
        db.set_setting(conn, "login_max_fail", f.get("login_max_fail", "5").strip() or "5")
        db.set_setting(conn, "session_timeout_min", f.get("session_timeout_min", "120").strip() or "120")
        # 折现率：限定 0-100，非法值回退默认 3.0
        try:
            dr = float(f.get("discount_rate", "3.0").strip() or 3.0)
            if not (0 <= dr <= 100):
                dr = 3.0
        except (ValueError, TypeError):
            dr = 3.0
        db.set_setting(conn, "discount_rate", "{:g}".format(dr))
        # 自定义 LOGO 上传
        logo = request.files.get("logo_file")
        if logo and logo.filename:
            ext = os.path.splitext(logo.filename)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"):
                flash("LOGO 仅支持 png/jpg/gif/svg/webp 格式", "error")
            else:
                safe = "logo" + ext
                try:
                    # 先删旧的不同扩展名图标，避免残留
                    for old in os.listdir(logo_dir()):
                        if old.startswith("logo."):
                            try:
                                os.remove(os.path.join(logo_dir(), old))
                            except OSError:
                                pass
                    logo.save(os.path.join(logo_dir(), safe))
                    db.set_setting(conn, "custom_logo", safe)
                    flash("LOGO 已更新", "ok")
                except OSError as exc:
                    flash("LOGO 保存失败：" + str(exc)[:100], "error")
        if f.get("remove_logo"):
            db.set_setting(conn, "custom_logo", "")
            flash("已恢复默认图标", "ok")
        cfg = notifier.channels_config(conn)
        for ch, conf in cfg.items():
            if not isinstance(conf, dict):
                continue
            conf["enabled"] = bool(f.get("{}_enabled".format(ch)))
            for key in list(conf):
                if key == "enabled":
                    continue
                field = "{}_{}".format(ch, key)
                if key == "ssl":
                    # 复选框：未勾选时字段可能不存在或为空
                    conf[key] = bool(f.get(field))
                elif field in f:
                    conf[key] = f.get(field, "").strip()
        db.set_setting(conn, "notify_channels", json.dumps(cfg, ensure_ascii=False))
        db.log_op(conn, session.get("username"), "修改设置", "")
        flash("设置已保存", "ok")
        return redirect(url_for("main.settings"))
    cfg = notifier.channels_config(conn)
    logs = conn.execute("SELECT * FROM notify_log ORDER BY id DESC LIMIT 20").fetchall()
    op_logs = conn.execute("SELECT * FROM op_log ORDER BY id DESC LIMIT 30").fetchall()
    users = conn.execute("SELECT id,username,last_login FROM users ORDER BY id").fetchall()
    return render_template(
        "settings.html", cfg=cfg,
        remind_days=db.get_setting(conn, "remind_days", "30,7,1,0,-1,-7"),
        remind_time=db.get_setting(conn, "remind_time", "08:00"),
        digest=db.get_setting(conn, "digest_enabled", "1") == "1",
        app_name=db.get_setting(conn, "app_name", "资金管理"),
        accounts_preset=db.get_setting(conn, "accounts_preset", ""),
        login_max_fail=db.get_setting(conn, "login_max_fail", "5"),
        session_timeout_min=db.get_setting(conn, "session_timeout_min", "120"),
        discount_rate=db.get_setting(conn, "discount_rate", "3.0"),
        has_logo=bool(db.get_setting(conn, "custom_logo", "")),
        logs=logs, op_logs=op_logs, users=users)


@bp.route("/notify/test", methods=["POST"])
@login_required
def notify_test():
    conn = get_conn()
    from datetime import date
    text = "【资金管理】测试消息\n这是一条来自资金管理应用的测试通知，收到即表示配置成功。"
    test_md = ("### ✅ 资金管理 · 通知测试\n\n"
               "> 收到这条消息，说明钉钉推送配置成功。\n\n"
               "---\n"
               "测试时间：{}".format(date.today().isoformat()))
    results = notifier.dispatch(conn, text, "资金管理-测试消息",
                                only=request.form.get("channel") or None,
                                markdown=test_md)
    if not results:
        flash("没有已启用的通知渠道，请先在设置中启用", "error")
    else:
        for name, status, detail in results:
            flash("{}：{}{}".format(name, status,
                                    "（" + detail + "）" if status == "失败" else ""),
                  "ok" if status == "成功" else "error")
    return redirect(url_for("main.settings"))


@bp.route("/notify/check-now", methods=["POST"])
@login_required
def notify_check_now():
    from flask import current_app
    res = scheduler.run_check(current_app._get_current_object())
    count = res.get("count", 0)
    if count == 0:
        near = res.get("nearest")
        if near:
            flash("检查完成：未来 {} 天内没有到期记录，最近一笔还有 {} 天到期（{} {}）".format(
                res.get("future", 30), near[0],
                near[1].get("account") or "", (near[1].get("product") or "")[:20]), "ok")
        else:
            flash("检查完成：没有可提醒的到期记录（存款列表为空或均无到期日）", "ok")
        return redirect(url_for("main.settings"))
    results = res.get("results") or []
    if not results:
        flash("命中 {} 条到期记录，但没有已启用的通知渠道，未推送".format(count), "error")
    else:
        for name, status, detail in results:
            flash("{}：{}{}".format(name, status,
                                    "（" + detail + "）" if status == "失败" else ""),
                  "ok" if status == "成功" else "error")
    flash("检查完成，共 {} 条到期记录已尝试推送".format(count), "ok")
    return redirect(url_for("main.settings"))


@bp.route("/logs/clear", methods=["POST"])
@login_required
def logs_clear():
    conn = get_conn()
    conn.execute("DELETE FROM notify_log")
    conn.commit()
    flash("推送日志已清空", "ok")
    return redirect(url_for("main.settings"))


# ---------- Excel 导入导出 ----------
@bp.route("/import", methods=["GET", "POST"])
@login_required
def import_page():
    if request.method == "POST":
        file = request.files.get("file")
        if not file or not file.filename:
            flash("请选择文件", "error")
            return redirect(url_for("main.import_page"))
        try:
            from openpyxl import load_workbook
            # 流式读取，避免整本工作簿载入内存；read_only 下需 data_only 取公式计算值
            wb = load_workbook(file.stream, data_only=True, read_only=True)
            MAX_ROWS = 10000  # 单个工作表最多解析行数，防止恶意/超大文件耗尽内存
            mode = request.form.get("mode", "replace")
            conn = get_conn()
            if mode == "replace":
                conn.execute("DELETE FROM deposits")
            count = 0
            for ws in wb.worksheets:
                if ws.title in ("保险列表合集", "坏账P2P"):
                    continue
                # 逐行迭代，不落地整张表；每行是 tuple
                header_idx, headers, header_row_idx = None, None, 0
                idx = {}
                first_col = 0
                def val(row, *names):
                    for n in names:
                        j = idx.get(n)
                        if j is not None and j < len(row) and row[j] is not None:
                            return row[j]
                    return None
                scanned = 0
                for i, row in enumerate(ws.iter_rows(values_only=True)):
                    scanned += 1
                    if scanned > MAX_ROWS:
                        break
                    if header_idx is None:
                        if i >= 6:  # 表头只在前 6 行找
                            break
                        cells = [str(c).strip() if c is not None else "" for c in row]
                        if "到期日" in cells and "本金" in cells:
                            header_idx, headers = i, cells
                            for j, nm in enumerate(headers):
                                if nm and nm not in idx:
                                    idx[nm] = j
                            first_col = idx.get("行", idx.get("账户", 0))
                        continue
                    label_first = str(row[first_col]).strip() if first_col < len(row) and row[first_col] else ""
                    if label_first in ("小计", "平均到期日", "Time") or "到期日" in label_first:
                        break
                    principal = val(row, "本金")
                    if principal in (None, ""):
                        continue
                    try:
                        principal = float(principal)
                    except (ValueError, TypeError):
                        continue
                    maturity = val(row, "到期日")
                    if hasattr(maturity, "strftime"):
                        maturity = maturity.strftime("%Y-%m-%d")
                    interest = val(row, "到期利息", "利息")
                    total = val(row, "欠账", "本息合计")
                    interest = _float(interest)
                    total = _float(total, principal + interest)
                    conn.execute(
                        "INSERT INTO deposits(account,product,principal,interest,total,"
                        "maturity_date,note) VALUES(?,?,?,?,?,?,?)",
                        (str(val(row, "行", "账户", "银行") or ""),
                         str(val(row, "产品名", "产品") or ""), principal, interest,
                         total, str(maturity or ""), str(val(row, "备注") or "")),
                    )
                    count += 1
            wb.close()
            conn.commit()
            db.log_op(conn, session.get("username"), "导入Excel", "{} 条".format(count))
            flash("导入完成，共 {} 条存款记录（单表上限 {} 行）".format(count, MAX_ROWS), "ok")
        except Exception as exc:
            conn = get_conn()
            conn.rollback()
            flash("导入失败：" + str(exc)[:300], "error")
        return redirect(url_for("main.deposits"))
    return render_template("import.html")


@bp.route("/export")
@login_required
def export_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits ORDER BY maturity_date").fetchall()
    summary = calc.summarize(rows)
    accounts = calc.by_account(rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "存款明细"
    headers = ["账户", "产品名", "本金", "到期利息", "本息合计", "到期日",
               "剩余天数", "状态", "年利率(%)", "起息日", "期限(天)", "备注"]
    ws.append(headers)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
        c.alignment = Alignment(horizontal="center")
    for d in summary["rows"]:
        ws.append([d["account"], d["product"], d["principal"], d["interest"],
                   d["total"], d["maturity_date"], d["remaining"], d["status"],
                   d["rate"], d["start_date"], d["term_days"], d["note"]])
    for i, w in enumerate([14, 40, 14, 14, 14, 12, 10, 10, 10, 12, 10, 30], 1):
        ws.column_dimensions[get_column_letter(i)].width = w

    ws2 = wb.create_sheet("分档汇总")
    ws2.append(["档位", "笔数", "本金", "利息", "本息合计", "占比(%)"])
    for c in ws2[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
    for name, t in summary["tiers"].items():
        ws2.append([name, t["count"], round(t["principal"], 2), round(t["interest"], 2),
                    round(t["total"], 2), round(t["share"], 2)])
    ws2.append([])
    ws2.append(["合计", summary["count"], summary["total_principal"],
                summary["total_interest"], summary["total_assets"], 100])

    ws3 = wb.create_sheet("账户统计")
    ws3.append(["账户", "笔数", "本金", "利息", "本息合计", "占比(%)", "90天内到期"])
    for c in ws3[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F5597")
    for g in accounts:
        ws3.append([g["account"], g["count"], g["principal"], g["interest"],
                    g["total"], g["share"], g["expiring"]])

    ws4 = wb.create_sheet("历史记录")
    ws4.append(["操作", "账户", "产品", "本金", "预期利息", "实际利息", "实际到账",
                "实际利率(%)", "实际天数", "结清日", "归档时间"])
    for h in conn.execute("SELECT * FROM history ORDER BY id DESC"):
        ws4.append([h["action"], h["account"], h["product"], h["principal"],
                    h["interest"], h["actual_interest"], h["actual_total"],
                    h["actual_rate"], h["actual_days"], h["settled_date"], h["archived_at"]])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True,
                     download_name="资金管理_{}.xlsx".format(date.today().isoformat()),
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------- API ----------
@bp.route("/api/summary")
@login_required
def api_summary():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits").fetchall()
    return jsonify(calc.summarize(rows))


def _fuzzy_score(text, query):
    """简易模糊匹配：query 作为子序列出现在 text 中即命中，越连续得分越高。"""
    if not query:
        return 0
    t, q = text.lower(), query.lower()
    if q in t:
        return 100 - t.index(q)  # 连续子串优先，越靠前越高
    pos = -1
    score = 0
    for ch in q:
        idx = t.find(ch, pos + 1)
        if idx < 0:
            return -1  # 不命中
        score += 1
        pos = idx
    return score


@bp.route("/api/search")
@login_required
def api_search():
    """实时模糊搜索存款：多关键词 AND，跨账户/产品/备注/分类。"""
    q = (request.args.get("q") or "").strip()
    limit = min(_int(request.args.get("limit"), 50), 200)
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits").fetchall()
    if not q:
        return jsonify({"query": q, "count": len(rows), "items": []})
    # 多关键词按空格拆分，全部命中才算
    terms = [t for t in q.replace("，", " ").replace(",", " ").split() if t]
    results = []
    for raw in rows:
        d = calc.enrich(raw)
        hay_parts = [str(d.get("account") or ""), str(d.get("product") or ""),
                     str(d.get("note") or ""), str(d.get("category") or ""),
                     str(d.get("start_date") or ""), str(d.get("maturity_date") or ""),
                     str(d.get("principal") or ""), str(d.get("total") or "")]
        hay = " ".join(hay_parts)
        total = 0
        ok = True
        for term in terms:
            s = _fuzzy_score(hay, term)
            if s < 0:
                ok = False
                break
            total += s
        if not ok:
            continue
        results.append({
            "id": d["id"], "account": d.get("account"), "product": d.get("product"),
            "principal": d.get("principal"), "total": d.get("total"),
            "maturity_date": d.get("maturity_date"), "remaining": d.get("remaining"),
            "status": d.get("status"), "rate": d.get("rate"),
            "_score": total,
        })
    results.sort(key=lambda x: (-x["_score"], x["remaining"] if x.get("remaining") is not None else 99999))
    return jsonify({"query": q, "count": len(results), "items": results[:limit]})
