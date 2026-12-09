"""Web 路由：仪表盘、存款管理、账户统计、历史、保单、坏账、设置、导入导出。"""
import io
import json
from datetime import date, datetime

from flask import (Blueprint, flash, g, jsonify, redirect, render_template,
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
    return {
        "app_name": db.get_setting(conn, "app_name", "资金管理"),
        "today": date.today().isoformat(),
        "username": session.get("username", ""),
    }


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


# ---------- 仪表盘 ----------
@bp.route("/")
@login_required
def dashboard():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits ORDER BY maturity_date").fetchall()
    summary = calc.summarize(rows)
    accounts = calc.by_account(rows)
    expiring = sorted(
        [r for r in summary["rows"] if r["remaining"] is not None and -7 <= r["remaining"] <= 90],
        key=lambda x: x["remaining"] or 0,
    )[:12]
    forecast = calc.maturity_forecast(rows, months=12)
    pie = charts.pie_chart([(a["account"], a["total"]) for a in accounts], "账户资产占比")
    tier_bar = charts.bar_chart(
        [(n, summary["tiers"][n]["total"]) for n in calc.TIER_ORDER if summary["tiers"][n]["count"]],
        "到期分档资金", color="#3b82f6")
    forecast_svg = charts.forecast_chart(forecast)
    growth_svg = charts.growth_projection_chart(
        summary["total_assets"], summary["weighted_rate"], years=5)
    return render_template("dashboard.html", summary=summary, accounts=accounts,
                           expiring=expiring, forecast=forecast, pie=pie,
                           tier_bar=tier_bar, forecast_svg=forecast_svg,
                           growth_svg=growth_svg)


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
        term_days = _int(f.get("term_days"))
        interest_raw = str(f.get("interest") or "").strip()
        if interest_raw == "":
            interest = calc.compute_interest(principal, rate, term_days)
        else:
            interest = _float(interest_raw)
        total = _float(f.get("total"), principal + interest)
        values = (
            f.get("account", "").strip(), f.get("product", "").strip(),
            principal, interest, total, f.get("maturity_date", "").strip(),
            f.get("note", "").strip(), rate, f.get("start_date", "").strip(),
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
    return render_template("deposit_form.html", row=row)


@bp.route("/deposits/<int:dep_id>/delete", methods=["POST"])
@login_required
def deposit_delete(dep_id):
    """删除存款：移入历史归档，可恢复。"""
    conn = get_conn()
    row = conn.execute("SELECT * FROM deposits WHERE id=?", (dep_id,)).fetchone()
    if row:
        _archive(conn, row, "删除")
        conn.execute("DELETE FROM deposits WHERE id=?", (dep_id,))
        conn.commit()
        db.log_op(conn, session.get("username"), "删除存款到历史", row["account"])
        flash("已删除并移入历史记录", "ok")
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


# ---------- 账户分类 ----------
@bp.route("/accounts")
@login_required
def accounts():
    conn = get_conn()
    rows = conn.execute("SELECT * FROM deposits").fetchall()
    groups = calc.by_account(rows)
    pie = charts.pie_chart([(g["account"], g["total"]) for g in groups], "账户资产占比")
    bar = charts.bar_chart([(g["account"], g["total"]) for g in groups], "各账户资产总额")
    interest_bar = charts.bar_chart([(g["account"], g["interest"]) for g in groups],
                                    "各账户到期利息", color="#10b981")
    return render_template("accounts.html", groups=groups, pie=pie, bar=bar,
                           interest_bar=interest_bar)


# ---------- 保单 / 坏账 ----------
@bp.route("/insurance")
@login_required
def insurance():
    conn = get_conn()
    return render_template("insurance.html",
                           rows=conn.execute("SELECT * FROM insurance").fetchall())


@bp.route("/debts")
@login_required
def debts():
    conn = get_conn()
    return render_template("debts.html",
                           rows=conn.execute("SELECT * FROM bad_debts").fetchall())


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
        logs=logs, op_logs=op_logs, users=users)


@bp.route("/notify/test", methods=["POST"])
@login_required
def notify_test():
    conn = get_conn()
    text = "【资金管理】测试消息\n这是一条来自资金管理应用的测试通知，收到即表示配置成功。"
    results = notifier.dispatch(conn, text, "资金管理-测试消息",
                                only=request.form.get("channel") or None)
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
    count = scheduler.run_check(current_app._get_current_object())
    flash("检查完成，发现 {} 条需提醒记录".format(count), "ok")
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
            wb = load_workbook(file.stream, data_only=True)
            mode = request.form.get("mode", "replace")
            conn = get_conn()
            if mode == "replace":
                conn.execute("DELETE FROM deposits")
            count = 0
            for ws in wb.worksheets:
                if ws.title in ("保险列表合集", "坏账P2P"):
                    continue
                rows = list(ws.iter_rows(values_only=True))
                header_idx, headers = None, None
                for i, row in enumerate(rows[:6]):
                    cells = [str(c).strip() if c is not None else "" for c in row]
                    if "到期日" in cells and "本金" in cells:
                        header_idx, headers = i, cells
                        break
                if header_idx is None:
                    continue
                idx = {}
                for j, name in enumerate(headers):
                    if name and name not in idx:
                        idx[name] = j
                first_col = idx.get("行", idx.get("账户", 0))

                def val(row, *names):
                    for n in names:
                        j = idx.get(n)
                        if j is not None and j < len(row) and row[j] is not None:
                            return row[j]
                    return None

                for row in rows[header_idx + 1:]:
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
            conn.commit()
            db.log_op(conn, session.get("username"), "导入Excel", "{} 条".format(count))
            flash("导入完成，共 {} 条存款记录".format(count), "ok")
        except Exception as exc:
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
