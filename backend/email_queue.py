import os
import queue
import smtplib
import threading
from email.mime.text import MIMEText

import requests

# Global queue for background email processing
email_queue = queue.Queue()
_worker_lock = threading.Lock()
_worker_pid = None
_thread_state = threading.local()


def _clean_env(name, default=""):
    raw = os.environ.get(name)
    if raw is None:
        return default
    cleaned = raw.strip()
    if len(cleaned) >= 2 and ((cleaned[0] == '"' and cleaned[-1] == '"') or (cleaned[0] == "'" and cleaned[-1] == "'")):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _set_last_email_error(reason):
    _thread_state.last_error = reason or ""


def get_last_email_error():
    return getattr(_thread_state, "last_error", "")


def _collect_smtp_senders():
    senders = []
    primary_email = _clean_env("EMAIL_SENDER")
    primary_pwd = _clean_env("EMAIL_PASSWORD")
    if primary_email and primary_pwd:
        senders.append((primary_email, primary_pwd))

    for i in range(1, 5):
        b_email = _clean_env(f"EMAIL_SENDER_BACKUP_{i}") or _clean_env(f"EMAIL_SENDER_{i}")
        b_pwd = _clean_env(f"EMAIL_PASSWORD_BACKUP_{i}") or _clean_env(f"EMAIL_PASSWORD_{i}")
        if b_email and b_pwd:
            senders.append((b_email, b_pwd))

    return senders


def deliver_email_sync(receiver_email, subject, body):
    """Send an email via Resend HTTPS API first, falling back to configured SMTP senders."""
    reasons = []
    resend_api_key = _clean_env("RESEND_API_KEY")
    if resend_api_key:
        configured_from = _clean_env("RESEND_FROM")
        from_candidates = []
        for candidate in (
            configured_from,
            "Chess Club IITK <otp@chessclubiitk.in>",
            "Chess Club IITK <onboarding@resend.dev>",
        ):
            if candidate and candidate not in from_candidates:
                from_candidates.append(candidate)

        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {resend_api_key}",
            "Content-Type": "application/json",
        }
        for sender_from in from_candidates:
            payload = {
                "from": sender_from,
                "to": [receiver_email],
                "subject": subject,
                "text": body,
            }
            try:
                response = requests.post(url, json=payload, headers=headers, timeout=5)
                if response.status_code in (200, 201):
                    _set_last_email_error("")
                    print(f"Email dispatched to {receiver_email} via Resend API ({sender_from})")
                    return True
                print(f"Resend dispatch failure ({response.status_code}) from {sender_from}: {response.text}")
                reasons.append(f"Resend HTTP {response.status_code}")
                if response.status_code in (401, 403) and "api key" in (response.text or "").lower():
                    break
            except Exception as exc:
                print(f"Resend API connection error: {exc}")
                reasons.append(f"Resend error: {type(exc).__name__}")
                break
    else:
        reasons.append("RESEND_API_KEY not set")

    senders = _collect_smtp_senders()
    if not senders:
        reasons.append("SMTP credentials not set")
        summary = "; ".join(dict.fromkeys(reasons))
        _set_last_email_error(summary)
        print(f"CRITICAL: Email delivery failed for {receiver_email}: {summary}")
        return False

    last_error = None
    for sender_email, sender_password in senders:
        msg = MIMEText(body)
        msg["Subject"] = subject
        msg["From"] = sender_email
        msg["To"] = receiver_email

        try:
            with smtplib.SMTP("smtp.gmail.com", 587, timeout=4) as server:
                server.starttls()
                server.login(sender_email, sender_password)
                server.send_message(msg)
            _set_last_email_error("")
            print(f"Email dispatched to {receiver_email} using {sender_email} (port 587)")
            return True
        except Exception as e1:
            try:
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=4) as server:
                    server.login(sender_email, sender_password)
                    server.send_message(msg)
                _set_last_email_error("")
                print(f"Email dispatched to {receiver_email} using {sender_email} (port 465)")
                return True
            except Exception as e2:
                last_error = e2
                reasons.append(f"SMTP {type(e2).__name__}")
                print(f"SMTP failure for {sender_email} (587: {e1}, 465: {e2})")

    summary = "; ".join(dict.fromkeys(reasons))
    _set_last_email_error(summary)
    print(f"CRITICAL: All email senders failed for {receiver_email} ({summary}). Last error: {last_error}")
    return False


def _send_email_sync(receiver_email, subject, body):
    return deliver_email_sync(receiver_email, subject, body)


def _email_worker():
    """Background worker thread that continually processes the queue."""
    print("Background email worker started.")
    while True:
        email_data = email_queue.get()
        try:
            if email_data is None:
                break

            receiver_email = email_data.get("receiver_email")
            subject = email_data.get("subject")
            body = email_data.get("body")

            print(f"Processing queued email for: {receiver_email}")
            if not _send_email_sync(receiver_email, subject, body):
                print(f"Failed to send email to {receiver_email}.")
        except Exception as exc:
            print(f"Error in email worker thread: {exc}")
        finally:
            email_queue.task_done()


def start_email_worker():
    """Ensure the background worker thread is running in the current process."""
    global _worker_pid
    current_pid = os.getpid()
    with _worker_lock:
        if _worker_pid == current_pid:
            return
        worker_thread = threading.Thread(target=_email_worker, daemon=True)
        worker_thread.start()
        _worker_pid = current_pid


def queue_email(receiver_email, subject, body):
    """Public interface to enqueue an email for asynchronous delivery."""
    start_email_worker()
    email_queue.put({
        "receiver_email": receiver_email,
        "subject": subject,
        "body": body,
    })
