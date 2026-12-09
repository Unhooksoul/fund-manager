"""登录认证：会话、密码校验、路由保护、修改密码。"""
import functools
from datetime import datetime

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

bp = Blueprint("auth", __name__)

# 无需登录即可访问的路径
PUBLIC_ENDPOINTS = {"auth.login", "auth.static"}
PUBLIC_PATHS = ("/login", "/static/")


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


def install_guard(app):
    """全局请求守卫：未登录跳转登录页。"""
    @app.before_request
    def _guard():
        from flask import request as req
        path = req.path
        if path.startswith(PUBLIC_PATHS) or req.endpoint in PUBLIC_ENDPOINTS:
            return None
        if not session.get("user_id"):
            return redirect(url_for("auth.login", next=path))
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
            user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if user and check_password_hash(user["password_hash"], password):
                session.clear()
                session["user_id"] = user["id"]
                session["username"] = user["username"]
                conn.execute("UPDATE users SET last_login=? WHERE id=?",
                             (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user["id"]))
                db.log_op(conn, user["username"], "登录", "登录成功")
                nxt = request.form.get("next") or request.args.get("next") or url_for("main.dashboard")
                if not nxt.startswith("/"):
                    nxt = url_for("main.dashboard")
                return redirect(nxt)
            error = "用户名或密码错误"
            db.log_op(conn, username or "-", "登录失败", request.remote_addr or "")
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


@bp.route("/change-password", methods=["POST"])
def change_password():
    if not session.get("user_id"):
        return redirect(url_for("auth.login"))
    old = request.form.get("old_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    if len(new) < 6:
        flash("新密码至少 6 位", "error")
    elif new != confirm:
        flash("两次输入的新密码不一致", "error")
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
