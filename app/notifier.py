"""通知推送：钉钉、企业微信、飞书、邮件、Telegram，支持测试与到期提醒。"""
import json
import smtplib
from email.header import Header
from email.mime.text import MIMEText
from email.utils import formataddr
from flask import current_app

_app = None


def init(app):
    global _app
    _app = app


def channels_config(conn):
    from . import db
    raw = db.get_setting(conn, "notify_channels", "{}")
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return {}


def _post_json(url, payload, timeout=10):
    # 延迟导入 requests，仅在真正推送时才加载，降低常驻内存
    import requests
    r = requests.post(url, json=payload, timeout=timeout)
    r.raise_for_status()
    return r.text[:200]


def send_dingtalk(cfg, text):
    webhook = (cfg.get("webhook") or "").strip()
    if not webhook:
        raise RuntimeError("未填写 Webhook 地址")
    payload = {"msgtype": "text", "text": {"content": text}}
    secret = (cfg.get("secret") or "").strip()
    if secret:
        import time, hmac, hashlib, base64, urllib.parse
        ts = str(round(time.time() * 1000))
        sign = urllib.parse.quote_plus(
            base64.b64encode(
                hmac.new(secret.encode(), (ts + "\n" + secret).encode(), hashlib.sha256).digest()
            ).decode()
        )
        webhook = webhook + "&timestamp=" + ts + "&sign=" + sign
    return _post_json(webhook, payload)


def send_wecom(cfg, text):
    webhook = (cfg.get("webhook") or "").strip()
    if not webhook:
        raise RuntimeError("未填写 Webhook 地址")
    return _post_json(webhook, {"msgtype": "text", "text": {"content": text}})


def send_feishu(cfg, text):
    webhook = (cfg.get("webhook") or "").strip()
    if not webhook:
        raise RuntimeError("未填写 Webhook 地址")
    return _post_json(webhook, {"msg_type": "text", "content": {"text": text}})


def send_telegram(cfg, text):
    token = (cfg.get("token") or "").strip()
    chat_id = (cfg.get("chat_id") or "").strip()
    if not token or not chat_id:
        raise RuntimeError("未填写 Token 或 Chat ID")
    url = "https://api.telegram.org/bot{}/sendMessage".format(token)
    return _post_json(url, {"chat_id": chat_id, "text": text})


def send_email(cfg, text, subject="资金管理提醒"):
    host = (cfg.get("smtp_host") or "").strip()
    user = (cfg.get("user") or "").strip()
    password = (cfg.get("password") or "").strip()
    to = (cfg.get("to") or "").strip()
    if not host or not to:
        raise RuntimeError("未填写 SMTP 主机或收件人")
    # 兼容旧配置里误用的 smtp_port 字段
    port = int(cfg.get("port") or cfg.get("smtp_port") or 465)
    msg = MIMEText(text, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr((str(Header("资金管理", "utf-8")), user))
    msg["To"] = to
    if str(cfg.get("ssl", "true")).lower() in ("1", "true", "yes"):
        server = smtplib.SMTP_SSL(host, port, timeout=15)
    else:
        server = smtplib.SMTP(host, port, timeout=15)
        server.starttls()
    try:
        if user:
            server.login(user, password)
        server.sendmail(user, [x.strip() for x in to.split(",") if x.strip()], msg.as_string())
    finally:
        server.quit()
    return "ok"


SENDERS = {
    "dingtalk": send_dingtalk,
    "wecom": send_wecom,
    "feishu": send_feishu,
    "telegram": send_telegram,
    "email": send_email,
}


def dispatch(conn, text, subject="资金管理提醒", only=None):
    """向所有已启用渠道推送，返回 [(channel, status, detail)]。"""
    from . import db
    cfg = channels_config(conn)
    results = []
    for name, conf in cfg.items():
        if only and name != only:
            continue
        if not isinstance(conf, dict) or not conf.get("enabled"):
            continue
        try:
            detail = SENDERS[name](conf, text) if name != "email" else send_email(conf, text, subject)
            status = "成功"
            db.log_notify(conn, None, name, "推送", text, status)
        except Exception as exc:
            detail = str(exc)[:300]
            status = "失败"
            db.log_notify(conn, None, name, "推送", text, status + ":" + detail)
        results.append((name, status, detail))
    return results


def build_reminder_text(items):
    """items: list of (deposit_dict, days_text)"""
    if not items:
        return None
    lines = ["【资金管理】到期提醒", ""]
    for d, label in items:
        lines.append(
            "· {}｜{}｜到期日 {}｜{}".format(
                d.get("account") or "账户", d.get("product") or "产品",
                d.get("maturity_date") or "-", label,
            )
        )
        lines.append("  本金 ¥{:,.2f}  预计利息 ¥{:,.2f}  本息 ¥{:,.2f}".format(
            float(d.get("principal") or 0), float(d.get("interest") or 0),
            float(d.get("total") or 0)))
    lines.append("")
    lines.append("请及时关注续存或支取。")
    return "\n".join(lines)
