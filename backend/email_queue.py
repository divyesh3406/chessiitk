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


def _collect_smtp_senders():
    senders = []
    primary_email = os.environ.get("EMAIL_SENDER")
    primary_pwd = os.environ.get("EMAIL_PASSWORD")
    if primary_email and primary_pwd:
        senders.append((primary_email, primary_pwd))

    for i in range(1, 5):
        b_email = os.environ.get(f"EMAIL_SENDER_BACKUP_{i}") or os.environ.get(f"EMAIL_SENDER_{i}")
        b_pwd = os.environ.get(f"EMAIL_PASSWORD_BACKUP_{i}") or os.environ.get(f"EMAIL_PASSWORD_{i}")
        if b_email and b_pwd:
            senders.append((b_email, b_pwd))

    return senders


def deliver_email_sync(receiver_email, subject, body):
    """Send an email via Resend HTTPS API first, falling back to configured SMTP senders."""
    resend_api_key = os.environ.get("RESEND_API_KEY")
    if resend_api_key:
        resend_from = os.environ.get("RESEND_FROM") or "Chess Club IITK <otp@chessclubiitk.in>"
        url = "https://api.resend.com/emails"
        headers = {
            "Authorization": f"Bearer {resend_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "from": resend_from,
            "to": [receiver_email],
            "subject": subject,
            "text": body,
        }
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=5)
            if response.status_code in (200, 201):
                print(f"Email dispatched to {receiver_email} via Resend API ({resend_from})")
                return True
            print(f"Resend dispatch failure ({response.status_code}): {response.text}")
            if "onboarding@resend.dev" not in resend_from:
                fallback_payload = {**payload, "from": "Chess Club IITK <onboarding@resend.dev>"}
                fallback_res = requests.post(url, json=fallback_payload, headers=headers, timeout=5)
                if fallback_res.status_code in (200, 201):
                    print(f"Email dispatched to {receiver_email} via Resend onboarding fallback")
                    return True
                print(f"Resend onboarding fallback failure ({fallback_res.status_code}): {fallback_res.text}")
        except Exception as exc:
            print(f"Resend API connection error: {exc}")

    senders = _collect_smtp_senders()
    if not senders:
        print("CRITICAL: No SMTP credentials available after Resend failure/absence.")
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
            print(f"Email dispatched to {receiver_email} using {sender_email} (port 587)")
            return True
        except Exception as e1:
            try:
                with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=4) as server:
                    server.login(sender_email, sender_password)
                    server.send_message(msg)
                print(f"Email dispatched to {receiver_email} using {sender_email} (port 465)")
                return True
            except Exception as e2:
                last_error = e2
                print(f"SMTP failure for {sender_email} (587: {e1}, 465: {e2})")

    print(f"CRITICAL: All email senders failed for {receiver_email}. Last error: {last_error}")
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
