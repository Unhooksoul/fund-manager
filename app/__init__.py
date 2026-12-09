"""资金管理 Flask 应用工厂。"""
import os
from datetime import timedelta

from flask import Flask, send_file, abort

from . import db, notifier, scheduler


def create_app():
    app = Flask(__name__)
    data_dir = os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    app.secret_key = db.get_or_create_secret(data_dir)
    app.config["DATA_DIR"] = data_dir
    app.config["DB_PATH"] = os.path.join(data_dir, "fund.db")
    # 会话安全：HttpOnly + SameSite，默认超时 120 分钟（可在设置里调整后由 before_request 校验）
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(minutes=120)
    app.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024  # 单次请求上限 32MB（支撑附件上传）

    db.init_db(app.config["DB_PATH"])

    notifier.init(app)

    from . import auth, routes
    app.register_blueprint(auth.bp)
    app.register_blueprint(routes.bp)
    app.teardown_appcontext(routes.close_conn)
    app.context_processor(routes.inject_globals)
    app.add_template_filter(routes.money, "money")

    @app.after_request
    def _security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self' 'unsafe-inline'; connect-src 'self'; frame-ancestors 'self'",
        )
        return resp

    @app.after_request
    def _gzip(resp):
        """对文本类响应做 gzip 压缩，降低传输与内存占用（免额外依赖）。"""
        import gzip
        from flask import request as req
        ctype = (resp.content_type or "")
        if resp.direct_passthrough or resp.status_code >= 300:
            return resp
        if not any(t in ctype for t in ("text/", "application/json", "image/svg+xml")):
            return resp
        if "gzip" not in (req.headers.get("Accept-Encoding") or ""):
            return resp
        data = resp.get_data()
        if len(data) < 800:
            return resp
        resp.set_data(gzip.compress(data, 6))
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = str(len(resp.get_data()))
        resp.headers.add("Vary", "Accept-Encoding")
        return resp

    auth.install_guard(app)
    scheduler.start(app)
    return app
