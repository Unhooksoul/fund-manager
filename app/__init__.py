"""资金管理 Flask 应用工厂。"""
import os
from flask import Flask

from . import db, notifier, scheduler


def create_app():
    app = Flask(__name__)
    data_dir = os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    app.secret_key = db.get_or_create_secret(data_dir)
    app.config["DATA_DIR"] = data_dir
    app.config["DB_PATH"] = os.path.join(data_dir, "fund.db")

    db.init_db(app.config["DB_PATH"])
    db.seed_if_empty(app.config["DB_PATH"])

    notifier.init(app)

    from . import auth, routes
    app.register_blueprint(auth.bp)
    app.register_blueprint(routes.bp)
    app.teardown_appcontext(routes.close_conn)
    app.context_processor(routes.inject_globals)
    app.add_template_filter(routes.money, "money")

    auth.install_guard(app)
    scheduler.start(app)
    return app
