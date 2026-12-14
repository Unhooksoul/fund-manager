"""登录认证：会话、失败限流锁定、会话超时、密码强度、路由保护。"""
import functools
import re
from datetime import datetime

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

bp = Blueprint("auth", __name__)

PUBLIC_ENDPOINTS = {"auth.login", "auth.static", "main.branding_logo", "main.favicon"}
PUBLIC_PATHS = ("/login", "/static/", "/branding/", "/favicon")


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    conn = db.connect(current_db_path())
    try:
        return conn.execute("SELECT id,username FROM users WHERE id=?", (uid,)).fetchone()
    finally:
        conn.close()


def current_db_path():
    from flask import current_app
    return current_app.config["DB_PATH"]


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def password_ok(password):
    """密码强度：至少 8 位，且同时包含字母和数字。返回 (是否通过, 提示)。"""
    if len(password) < 8:
        return False, "密码至少 8 位"
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return False, "密码需同时包含字母和数字"
    return True, ""


def install_guard(app):
    """全局请求守卫：未登录跳转登录页；已登录会话超时校验。"""
    @app.before_request
    def _guard():
        from flask import request as req, current_app
        path = req.path
        if path.startswith(PUBLIC_PATHS) or req.endpoint in PUBLIC_ENDPOINTS:
            return None
        if not session.get("user_id"):
            return redirect(url_for("auth.login", next=path))
        # 会话空闲超时
        conn = db.connect(current_app.config["DB_PATH"])
        try:
            timeout = int(db.get_setting(conn, "session_timeout_min", "120") or 120)
        except (ValueError, TypeError):
            timeout = 120
        finally:
            conn.close()
        now = datetime.now()
        last = session.get("last_active")
        if last:
            try:
                if (now - datetime.fromisoformat(last)).total_seconds() > timeout * 60:
                    session.clear()
                    return redirect(url_for("auth.login", next=path))
            except ValueError:
                pass
        session["last_active"] = now.isoformat()
        return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("main.dashboard"))
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = db.connect(current_db_path())
        try:
            max_fail = int(db.get_setting(conn, "login_max_fail", "5") or 5)
            fails = db.recent_fail_count(conn, username, window_min=15)
            if fails >= max_fail:
                error = "尝试次数过多，请 15 分钟后再试"
                db.log_op(conn, username or "-", "登录锁定", request.remote_addr or "")
            else:
                user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
                if user and check_password_hash(user["password_hash"], password):
                    db.log_login_attempt(conn, username, request.remote_addr, True)
                    session.clear()
                    session["user_id"] = user["id"]
                    session["username"] = user["username"]
                    session["last_active"] = datetime.now().isoformat()
                    session.permanent = True
                    conn.execute("UPDATE users SET last_login=? WHERE id=?",
                                 (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user["id"]))
                    db.log_op(conn, user["username"], "登录", "登录成功")
                    nxt = request.form.get("next") or request.args.get("next") or url_for("main.dashboard")
                    if not nxt.startswith("/") or nxt.startswith("//"):
                        nxt = url_for("main.dashboard")
                    return redirect(nxt)
                db.log_login_attempt(conn, username, request.remote_addr, False)
                db.log_op(conn, username or "-", "登录失败", "IP " + (request.remote_addr or ""))
                remain = max_fail - fails - 1
                error = "用户名或密码错误"
                if remain > 0:
                    error += "（还可尝试 {} 次）".format(remain)
        finally:
            conn.close()
    return render_template("login.html", error=error,
                           next=request.args.get("next", ""))


@bp.route("/logout")
def logout():
    user = session.get("username", "-")
    session.clear()
    conn = db.connect(current_db_path())
    try:
        db.log_op(conn, user, "登出", "")
    finally:
        conn.close()
    flash("已安全退出", "ok")
    return redirect(url_for("auth.login"))


def username_ok(name):
    """用户名：3-20 位，字母/数字/下划线/点/连字符，字母或数字开头。"""
    if not (3 <= len(name) <= 20):
        return False, "用户名需 3-20 位"
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$", name):
        return False, "用户名仅支持字母、数字、下划线、点、连字符，且以字母或数字开头"
    return True, ""


@bp.route("/change-username", methods=["POST"])
def change_username():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    new = request.form.get("new_username", "").strip()
    confirm = request.form.get("confirm_username", "").strip()
    password = request.form.get("password", "")
    ok, msg = username_ok(new)
    if not ok:
        flash(msg, "error")
    elif new != confirm:
        flash("两次输入的新用户名不一致", "error")
    else:
        conn = db.connect(current_db_path())
        try:
            user = conn.execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()
            if not user or not check_password_hash(user["password_hash"], password):
                flash("密码不正确，无法修改用户名", "error")
            elif new == user["username"]:
                flash("新用户名与原用户名相同", "error")
            elif conn.execute("SELECT 1 FROM users WHERE username=? AND id<>?",
                              (new, user["id"])).fetchone():
                flash("该用户名已被占用", "error")
            else:
                conn.execute("UPDATE users SET username=? WHERE id=?", (new, user["id"]))
                conn.commit()
                session["username"] = new
                db.log_op(conn, new, "修改用户名", "原用户名 " + (user["username"] or ""))
                flash("用户名已修改为 " + new, "ok")
        finally:
            conn.close()
    return redirect(url_for("main.settings"))


@bp.route("/change-password", methods=["POST"])
def change_password():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    old = request.form.get("old_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    ok, msg = password_ok(new)
    if not ok:
        flash(msg, "error")
    elif new != confirm:
        flash("两次输入的新密码不一致", "error")
    elif new == old:
        flash("新密码不能与原密码相同", "error")
    else:
        conn = db.connect(current_db_path())
        try:
            user = conn.execute("SELECT * FROM users WHERE id=?",
                                (session["user_id"],)).fetchone()
            if not user or not check_password_hash(user["password_hash"], old):
                flash("原密码不正确", "error")
            else:
                conn.execute("UPDATE users SET password_hash=? WHERE id=?",
                             (generate_password_hash(new, method="pbkdf2:sha256"), user["id"]))
                conn.commit()
                db.log_op(conn, user["username"], "修改密码", "")
                flash("密码修改成功", "ok")
        finally:
            conn.close()
    return redirect(url_for("main.settings"))
