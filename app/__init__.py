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

    # 静态资源版本戳：文件内容变了 URL 就变，避免更新镜像后浏览器用旧缓存
    static_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
    def _static_ver(name):
        try:
            return str(int(os.path.getmtime(os.path.join(static_dir, name))))
        except OSError:
            return "1"
    ctx_globals = {
        "css_ver": _static_ver("style.css"),
        "js_ver": _static_ver("app.js"),
    }
    app.jinja_env.globals.update(ctx_globals)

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
        compressed = gzip.compress(data, 4)
        resp.set_data(compressed)
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Content-Length"] = str(len(compressed))
        resp.headers.add("Vary", "Accept-Encoding")
        return resp

    @app.after_request
    def _cache_static(resp):
        """静态资源加缓存头，减少重复下载（拾光坞弱性能设备提速关键）。"""
        from flask import request as req
        if req.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "public, max-age=86400"
        elif req.path == "/favicon.ico" or req.path == "/branding/logo":
            resp.headers["Cache-Control"] = "public, max-age=3600"
        else:
            resp.headers.setdefault("Cache-Control", "no-store")
        return resp

    auth.install_guard(app)
    scheduler.start(app)
    return app
