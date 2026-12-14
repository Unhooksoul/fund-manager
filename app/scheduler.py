"""后台定时提醒线程：每天在设定时间检查到期存款并推送。"""
import threading
import time
from datetime import date, datetime

from . import calc, db, notifier

_started = False
_lock = threading.Lock()


def _should_run_today(conn, today_str):
    row = conn.execute(
        "SELECT value FROM settings WHERE key=?", ("_last_remind_date",)
    ).fetchone()
    return not (row and row[0] == today_str)


def _mark_run(conn, today_str):
    db.set_setting(conn, "_last_remind_date", today_str)


def run_check(app):
    """执行一次到期检查并推送。

    返回 dict：count（命中条数）、results（各渠道推送结果）、
    future（提醒提前天数）、nearest（最近一笔 (剩余天数, 记录)）。
    """
    with app.app_context():
        conn = db.connect(app.config["DB_PATH"])
        try:
            raw = db.get_setting(conn, "remind_days", "30,7,1,0,-1,-7")
            try:
                thresholds = sorted({int(x.strip()) for x in raw.split(",") if x.strip()})
            except ValueError:
                thresholds = [30, 7, 1, 0, -1, -7]
            # 提醒窗口：未来 N 天内到期 + 已逾期 M 天内（不再要求天数精确等于阈值）
            future = max([t for t in thresholds if t >= 0], default=30)
            overdue = min([t for t in thresholds if t < 0], default=-7)
            rows = conn.execute("SELECT * FROM deposits").fetchall()
            today = date.today()
            items = []
            nearest = None
            for r in rows:
                d = calc.enrich(r, today)
                rem = d["remaining"]
                if rem is None:
                    continue
                if nearest is None or rem < nearest[0]:
                    nearest = (rem, d)
                if not (overdue <= rem <= future):
                    continue
                if rem < 0:
                    label = "已逾期 {} 天".format(abs(rem))
                elif rem == 0:
                    label = "今天到期"
                else:
                    label = "还有 {} 天到期".format(rem)
                d["_remaining"] = rem  # 供 markdown 分组使用
                items.append((d, label))
            if not items:
                return {"count": 0, "results": [], "future": future, "nearest": nearest}
            text = notifier.build_reminder_text(items)
            markdown = notifier.build_reminder_markdown(items)
            results = notifier.dispatch(conn, text, "资金管理-存款到期提醒", markdown=markdown)
            return {"count": len(items), "results": results,
                    "future": future, "nearest": nearest}
        finally:
            conn.close()


def _loop(app):
    while True:
        try:
            with app.app_context():
                conn = db.connect(app.config["DB_PATH"])
                remind_time = db.get_setting(conn, "remind_time", "08:00")
                conn.close()
            now = datetime.now()
            h, m = [int(x) for x in remind_time.split(":")[:2]]
            target = now.replace(hour=h, minute=m, second=0, microsecond=0)
            if now >= target and _should_run_today_for(app, now.date().isoformat()):
                run_check(app)
                with app.app_context():
                    conn = db.connect(app.config["DB_PATH"])
                    _mark_run(conn, now.date().isoformat())
                    conn.close()
        except Exception:
            pass
        time.sleep(60)


def _should_run_today_for(app, today_str):
    with app.app_context():
        conn = db.connect(app.config["DB_PATH"])
        try:
            return _should_run_today(conn, today_str)
        finally:
            conn.close()


def start(app):
    global _started
    with _lock:
        if _started:
            return
        _started = True
    t = threading.Thread(target=_loop, args=(app,), daemon=True, name="fund-reminder")
    t.start()
