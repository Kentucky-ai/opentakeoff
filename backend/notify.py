"""Local desktop completion alerts and SMTP transport for durable mention emails and job alerts."""
from __future__ import annotations

import platform
import subprocess


def _osa_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def send(title: str, message: str) -> None:
    """Best-effort desktop notification with a sound. Never raises."""
    try:
        import os
        if platform.system() == "Darwin" and not os.getenv("DATABASE_URL"):
            script = (
                f'display notification "{_osa_escape(message)}" '
                f'with title "{_osa_escape(title)}" sound name "Glass"'
            )
            subprocess.run(["osascript", "-e", script], timeout=10, check=False)
    except Exception:
        pass


def smtp_enabled() -> bool:
    import os
    return os.getenv("OTP_MENTION_EMAIL", "0") == "1"


def _smtp_config() -> dict:
    """The SMTP settings mention emails and job alerts share (OTP_SMTP_*). Raises on a setting unsafe to use."""
    import os
    from urllib.parse import urlsplit
    host=os.environ["OTP_SMTP_HOST"].strip()
    sender=os.environ["OTP_SMTP_FROM"].strip()
    base=os.environ["OTP_PUBLIC_URL"].rstrip('/')
    parsed=urlsplit(base)
    if parsed.scheme not in ('http','https') or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("OTP_PUBLIC_URL must be the app's public origin")
    security=os.getenv('OTP_SMTP_SECURITY','starttls')
    if security not in ('starttls','tls','plain'):
        raise ValueError('OTP_SMTP_SECURITY must be starttls, tls or plain')
    # Cleartext SMTP is only supported for an explicit local development sink.
    if security=='plain' and host not in ('localhost','127.0.0.1','::1'):
        raise ValueError('plain SMTP is limited to loopback')
    port=int(os.getenv('OTP_SMTP_PORT','465' if security=='tls' else '587'))
    return {"host":host,"port":port,"security":security,"sender":sender,"base":base,"hostname":parsed.hostname}


def _smtp_message(cfg: dict, recipient: str, subject: str, unsub: str):
    import os
    import re
    from email import policy
    from email.message import EmailMessage
    # 998 is the RFC 5322 line limit: the signed List-Unsubscribe URL is one long token that must
    # stay a plain header (a shorter limit makes Python RFC 2047-encode it, which breaks one-click).
    msg=EmailMessage(policy=policy.SMTP.clone(max_line_length=998))
    msg['From']=cfg["sender"]
    msg['To']=recipient
    msg['Subject']=subject
    # RFC 8058 one-click: https URL (POSTed by the mail provider) plus an optional mailto that
    # is only advertised when the operator names a mailbox someone actually reads.
    targets=[f'<{unsub}>']
    mailto=os.getenv('OTP_UNSUBSCRIBE_MAILTO','').strip()
    if mailto and re.fullmatch(r'[^\s<>@,;]+@[^\s<>@,;]+',mailto): targets.append(f'<mailto:{mailto}?subject=unsubscribe>')
    msg['List-Unsubscribe']=', '.join(targets)
    msg['List-Unsubscribe-Post']='List-Unsubscribe=One-Click'
    return msg


def _smtp_deliver(cfg: dict, msg) -> None:
    import os
    import smtplib
    import ssl
    factory=smtplib.SMTP_SSL if cfg["security"]=='tls' else smtplib.SMTP
    options={'context':ssl.create_default_context()} if cfg["security"]=='tls' else {}
    with factory(cfg["host"],cfg["port"],timeout=10,**options) as smtp:
        if cfg["security"]=='starttls': smtp.starttls(context=ssl.create_default_context())
        username=os.getenv('OTP_SMTP_USERNAME','')
        if username: smtp.login(username,os.environ['OTP_SMTP_PASSWORD'])
        smtp.send_message(msg)


def send_mention(recipient: str, ref: dict, notification_id: str, user_id: str = "") -> None:
    """SMTP transport. Raises to the durable worker, which owns retry policy."""
    from collab.team_gate import team
    mention_prefs = team("mention_prefs")

    if not smtp_enabled():
        raise RuntimeError("mention email is disabled")
    cfg=_smtp_config()
    unsub=mention_prefs.unsubscribe_url(cfg["base"],user_id)
    msg=_smtp_message(cfg,recipient,'You were mentioned in OpenTakeoff',unsub)
    msg['Message-ID']=f'<otp-mention-{notification_id}@{cfg["hostname"]}>'
    msg.set_content(f"{ref['author_name']} mentioned you on {ref['anchor_label']}.\n\nOpen the thread: {cfg['base']}{ref['href']}\n\n"
                    f"Unsubscribe from mention emails: {unsub}\n")
    _smtp_deliver(cfg,msg)


def send_activity(recipient: str, ref: dict, notification_id: str, user_id: str = "", count: int = 1) -> None:
    """A low-noise activity alert (assignment, review request, conflict, bid status) the person has not read in the
    bell by the end of its digest window. One email per collapsed row, whatever its count."""
    from collab.team_gate import team
    mention_prefs = team("mention_prefs")

    if not smtp_enabled():
        raise RuntimeError("activity email is disabled")
    cfg=_smtp_config()
    unsub=f"{cfg['base'].rstrip('/')}/api/email/activity-unsubscribe?t={mention_prefs.sign(user_id,'activity')}"
    title=str(ref.get('title') or 'Activity on a project')
    msg=_smtp_message(cfg,recipient,title[:180],unsub)
    msg['Message-ID']=f'<otp-activity-{notification_id}-{count}@{cfg["hostname"]}>'
    more=f"\n\n(and {count-1} more like it)" if count>1 else ""
    msg.set_content(f"{title}.{more}\n\nOpen it: {cfg['base']}{ref.get('href','')}\n\n"
                    f"Stop these activity emails: {unsub}\n")
    _smtp_deliver(cfg,msg)


def send_alert(recipient: str, subject: str, text: str, unsub: str, key: str) -> None:
    """A job alert (job_alerts.py) over the same SMTP settings; its Message-ID derives from the alert's dedupe key."""
    import hashlib
    if not smtp_enabled():
        raise RuntimeError("email is disabled")
    cfg=_smtp_config()
    msg=_smtp_message(cfg,recipient,subject,unsub)
    msg['Message-ID']=f'<otp-alert-{hashlib.sha256(key.encode()).hexdigest()[:32]}@{cfg["hostname"]}>'
    msg.set_content(text)
    _smtp_deliver(cfg,msg)
