"""
gmail_service.py
الاتصال بـ Gmail عبر OAuth 2.0 (وليس Service Account - الشرح في README.md)
"""

import base64
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

BASE_DIR = Path(__file__).parent
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.modify"]

CLIENT_SECRET_FILE = BASE_DIR / "client_secret.json"
TOKEN_FILE = BASE_DIR / "token.json"


def get_gmail_service():
    """يرجع كائن Gmail API جاهز للاستعمال (يفتح المتصفح أول مرة فقط)"""
    creds = None

    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CLIENT_SECRET_FILE.exists():
                raise FileNotFoundError(
                    "❌ ملف client_secret.json مفقود!\n"
                    "لازم تحمله من Google Cloud Console (OAuth Client ID - Desktop app)\n"
                    "وتحطو بجانب main.py. راجع README.md للخطوات."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET_FILE), SCOPES)
            creds = flow.run_local_server(port=0)

        TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=creds)


def list_unread_messages(service, max_results=10):
    results = (
        service.users()
        .messages()
        .list(userId="me", q="is:unread", maxResults=max_results)
        .execute()
    )
    return results.get("messages", [])


def get_message(service, msg_id):
    return service.users().messages().get(userId="me", id=msg_id, format="full").execute()


def mark_as_read(service, msg_id):
    service.users().messages().modify(
        userId="me", id=msg_id, body={"removeLabelIds": ["UNREAD"]}
    ).execute()


def extract_headers(msg):
    headers = msg["payload"].get("headers", [])

    def get(name):
        return next((h["value"] for h in headers if h["name"].lower() == name.lower()), "")

    return {
        "from": get("From"),
        "subject": get("Subject") or "(بدون عنوان)",
    }


def parse_sender(from_header: str):
    """يرجع (name, email) من هيدر From مثل: 'Prof Name <prof@essa.dz>'"""
    from_header = from_header or ""
    if "<" in from_header and ">" in from_header:
        name = from_header.split("<")[0].strip().strip('"')
        email = from_header.split("<")[1].split(">")[0].strip()
    else:
        name = from_header
        email = from_header
    return (name or email), email.lower()


def extract_body(msg) -> str:
    """يرجع أول نص عادي (text/plain) يلقاه في الرسالة"""
    payload = msg["payload"]

    def find_plain_text(part):
        if part.get("mimeType") == "text/plain" and "data" in part.get("body", {}):
            return base64.urlsafe_b64decode(part["body"]["data"]).decode("utf-8", errors="ignore")
        for sub in part.get("parts", []) or []:
            found = find_plain_text(sub)
            if found:
                return found
        return None

    text = find_plain_text(payload)
    return text.strip() if text else ""


def extract_attachments_meta(msg):
    """يرجع لائحة معلومات عن المرفقات (بدون تحميل المحتوى بعد)"""
    attachments = []

    def walk(part):
        filename = part.get("filename")
        body = part.get("body", {})
        if filename and body.get("attachmentId"):
            attachments.append(
                {
                    "filename": filename,
                    "attachment_id": body["attachmentId"],
                    "mime_type": part.get("mimeType", ""),
                    "size": body.get("size", 0),
                }
            )
        for sub in part.get("parts", []) or []:
            walk(sub)

    walk(msg["payload"])
    return attachments


def download_attachment(service, msg_id, attachment_id) -> bytes:
    att = (
        service.users()
        .messages()
        .attachments()
        .get(userId="me", messageId=msg_id, id=attachment_id)
        .execute()
    )
    return base64.urlsafe_b64decode(att["data"])
from google.cloud import pubsub_v1
from google.oauth2 import service_account
import json

def setup_gmail_watch(service):
    """تفعيل Gmail Push Notifications"""
    
    topic_name = "projects/gmail-bot-503209/topics/gmail-notifications"
    
    try:
        # تفعيل Watch على INBOX:
        watch_request = {
            "topicName": topic_name,
            "labelIds": ["INBOX"]
        }
        
        response = service.users().watch(
            userId="me", 
            body=watch_request
        ).execute()
        
        print(f"✅ Gmail Watch تم تفعيله: {response}")
        return True
    except Exception as e:
        print(f"❌ خطأ في تفعيل Watch: {e}")
        return False