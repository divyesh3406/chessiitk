import os
import smtplib
from email.mime.text import MIMEText
from dotenv import load_dotenv

load_dotenv()

sender_email = os.environ.get("EMAIL_SENDER")
sender_password = os.environ.get("EMAIL_PASSWORD")

print(f"Sender Email: {sender_email}")
print(f"Password Loaded: {'Yes' if sender_password else 'No'}")

msg = MIMEText("This is a test email")
msg['Subject'] = "Test"
msg['From'] = sender_email
msg['To'] = sender_email

try:
    with smtplib.SMTP_SSL('smtp.gmail.com', 465) as server:
        server.set_debuglevel(1)
        server.login(sender_email, sender_password)
        server.send_message(msg)
    print("Email sent successfully!")
except Exception as e:
    import traceback
    traceback.print_exc()
    print(f"Exception: {e}")
