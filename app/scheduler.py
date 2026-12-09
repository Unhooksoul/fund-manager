"""后台定时提醒线程：每天在设定时间检查到期存款并推送。"""
import threading
import time
from datetime import date, datetime

from . import calc, db, notifier

_started = False
_lock = threading.Lock()


def _should_run_today(conn, today_str):
    row = conn.execute(
        "SELECT 1 FROM settings WHERE key=?", ("_last_remind_date",)
    ).fetchone()
    return not (row and row[0] == today_str)


def _mark_run(conn, today_str):
    db.set_setting(conn, "_last_remind_date", today_str)


def run_check(app):
    """执行一次到期检查，返回提醒条数。"""
    with app.app_context():
        conn = db.connect(app.config["DB_PATH"])
        try:
            raw = db.get_setting(conn, "remind_days", "30,7,1,0,-1,-7")
            try:
                thresholds = [int(x.strip()) for x in raw.split(",") if x.strip()]
            except ValueError:
                thresholds = [30, 7, 1, 0, -1, -7]
            rows = conn.execute("SELECT * FROM deposits").fetchall()
            today = date.today()
            items = []
            for r in rows:
                d = calc.enrich(r, today)
                rem = d["remaining"]
                if rem is None:
                    continue
                if rem in thresholds:
                    if rem < 0:
                        label = "已逾期 {} 天".format(abs(rem))
                    elif rem == 0:
                        label = "今天到期"
                    else:
                        label = "还有 {} 天到期".format(rem)
                    items.append((d, label))
            if not items:
                return 0
            text = notifier.build_reminder_text(items)
            notifier.dispatch(conn, text, "资金管理-存款到期提醒")
            return len(items)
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
