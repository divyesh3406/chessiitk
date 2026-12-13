import os
import smtplib
import threading
import queue
from email.mime.text import MIMEText
import time

# Global queue for background email processing
email_queue = queue.Queue()

def _send_email_sync(receiver_email, subject, body):
    """Actual synchronous SMTP logic"""
    sender_email = os.environ.get("EMAIL_SENDER")
    sender_password = os.environ.get("EMAIL_PASSWORD")
    
    msg = MIMEText(body)
    msg['Subject'] = subject
    msg['From'] = sender_email
    msg['To'] = receiver_email

    try:
        with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
            server.login(sender_email, sender_password)
            server.send_message(msg)
        return True
    except Exception as e:
        print(f"Email Dispatch Failure: {e}")
        return False

def _email_worker():
    """Background worker thread that continually processes the queue"""
    print("Background email worker started.")
    while True:
        try:
            # Blocks until an item is available in the queue
            email_data = email_queue.get()
            
            # If we receive a poison pill, exit the thread gracefully (useful for testing/shutdown)
            if email_data is None:
                break
                
            receiver_email = email_data.get("receiver_email")
            subject = email_data.get("subject")
            body = email_data.get("body")
            
            print(f"Processing queued email for: {receiver_email}")
            
            success = _send_email_sync(receiver_email, subject, body)
            
            if not success:
                print(f"Failed to send email to {receiver_email}.")
                # Note: We do not requeue automatically to prevent infinite loops, 
                # but you could implement a retry counter here if desired.
                
        except Exception as e:
            print(f"Error in email worker thread: {e}")
        finally:
            email_queue.task_done()

def start_email_worker():
    """Starts the daemonized background worker thread"""
    worker_thread = threading.Thread(target=_email_worker, daemon=True)
    worker_thread.start()

def queue_email(receiver_email, subject, body):
    """Public interface to enqueue an email for asynchronous delivery"""
    email_queue.put({
        "receiver_email": receiver_email,
        "subject": subject,
        "body": body
    })
