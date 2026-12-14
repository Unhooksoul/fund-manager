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


def send_dingtalk(cfg, text, markdown=None):
    """钉钉推送：优先用 markdown 卡片格式，兼容旧配置的纯文本。"""
    webhook = (cfg.get("webhook") or "").strip()
    if not webhook:
        raise RuntimeError("未填写 Webhook 地址")
    if markdown:
        payload = {
            "msgtype": "markdown",
            "markdown": {
                "title": "资金管理 · 到期提醒",
                "text": markdown,
            },
        }
    else:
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


def dispatch(conn, text, subject="资金管理提醒", only=None, markdown=None):
    """向所有已启用渠道推送，返回 [(channel, status, detail)]。

    markdown: 钉钉专用的富文本正文；其他渠道仍用 text 纯文本。
    """
    from . import db
    cfg = channels_config(conn)
    results = []
    for name, conf in cfg.items():
        if only and name != only:
            continue
        if not isinstance(conf, dict) or not conf.get("enabled"):
            continue
        try:
            if name == "email":
                detail = send_email(conf, text, subject)
            elif name == "dingtalk":
                detail = send_dingtalk(conf, text, markdown=markdown)
            else:
                detail = SENDERS[name](conf, text)
            status = "成功"
            db.log_notify(conn, None, name, "推送", text, status)
        except Exception as exc:
            detail = str(exc)[:300]
            status = "失败"
            db.log_notify(conn, None, name, "推送", text, status + ":" + detail)
        results.append((name, status, detail))
    return results


def build_reminder_text(items):
    """items: list of (deposit_dict, days_text) —— 纯文本（邮件/微信/飞书/TG）。"""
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


def build_reminder_markdown(items, today=None):
    """钉钉 markdown 卡片：按紧急度分组、金额汇总、层次清晰。

    items: list of (deposit_dict, days_text)
    """
    if not items:
        return None
    from datetime import date
    today = today or date.today()
    total_principal = sum(float(d.get("principal") or 0) for d, _ in items)
    total_amount = sum(float(d.get("total") or 0) for d, _ in items)

    def remain(d):
        raw = d.get("_remaining")
        if raw is not None:
            try:
                return int(raw)
            except (ValueError, TypeError):
                pass
        md = str(d.get("maturity_date") or "")[:10]
        try:
            y, m, dd = [int(x) for x in md.split("-")]
            return (date(y, m, dd) - today).days
        except (ValueError, TypeError):
            return 9999

    groups = [("已逾期", "🔴", []), ("今天到期", "🟠", []),
              ("7 天内", "🟡", []), ("30 天内", "🟢", [])]
    for d, label in items:
        r = remain(d)
        if r < 0:
            bucket, icon = groups[0][0], groups[0][1]
        elif r == 0:
            bucket, icon = groups[1][0], groups[1][1]
        elif r <= 7:
            bucket, icon = groups[2][0], groups[2][1]
        else:
            bucket, icon = groups[3][0], groups[3][1]
        for g in groups:
            if g[0] == bucket:
                g[2].append((d, label, r))
                break

    lines = [
        "### 💰 资金管理 · 存款到期提醒",
        "",
        "> **{}** 检查　共 **{}** 笔需关注".format(today.isoformat(), len(items)),
        "> 待到手本息合计 **¥{:,.2f}**（本金 ¥{:,.2f}）".format(total_amount, total_principal),
        "",
    ]
    for name, icon, rows in groups:
        if not rows:
            continue
        lines.append("#### {} {}（{} 笔）".format(icon, name, len(rows)))
        for d, label, r in rows:
            product = (d.get("product") or "").strip()
            if len(product) > 18:
                product = product[:17] + "…"
            lines.append("- **{}** · {}".format(d.get("account") or "账户", product or "—"))
            lines.append("  - 到期 {} ｜ {}".format(d.get("maturity_date") or "-", label))
            lines.append("  - 本息 **¥{:,.2f}**（本金 ¥{:,.2f} · 利息 ¥{:,.2f}）".format(
                float(d.get("total") or 0), float(d.get("principal") or 0),
                float(d.get("interest") or 0)))
        lines.append("")
    lines.append("---")
    lines.append("请及时关注续存或支取，避免资金闲置。")
    return "\n".join(lines)
