"""
gmail_service.py (IMAP Version) - مع فك ترميز MIME وحذف الـ quoted text
"""

import imaplib
import email
from email.header import decode_header, make_header
from email.mime.text import MIMEText
from typing import List, Dict, Optional
from pathlib import Path
import os
from dotenv import load_dotenv
import logging
import re

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

GMAIL_EMAIL = os.getenv("GMAIL_EMAIL", "automaticdelegate@gmail.com")
GMAIL_PASSWORD = os.getenv("GMAIL_PASSWORD", "").replace(" ", "")


# ============ فك ترميز MIME ============

def decode_mime(value: str) -> str:
    """فك ترميز الـ headers (=?UTF-8?B?...?=) إلى نص مقروء."""
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


# ============ IMAP Connection ============

def get_imap_connection():
    """الاتصال بـ Gmail IMAP"""
    try:
        imap = imaplib.IMAP4_SSL('imap.gmail.com', 993)
        imap.login(GMAIL_EMAIL, GMAIL_PASSWORD)
        logger.info(f"✅ IMAP Login: {GMAIL_EMAIL}")
        return imap
    except imaplib.IMAP4.error as e:
        logger.error(f"❌ IMAP Error: {e}")
        raise Exception(f"فشل الاتصال بـ Gmail IMAP: {e}")
    except Exception as e:
        logger.error(f"❌ Connection Error: {e}")
        raise


# ============ قراءة الإيميلات ============

def list_unread_messages(max_results: int = 10) -> List[Dict]:
    """قائمة الإيميلات الجديدة (Unread فقط)"""
    try:
        imap = get_imap_connection()
        imap.select("INBOX")

        status, email_ids = imap.search(None, 'UNSEEN')

        if status != 'OK':
            logger.warning("⚠️ لم توجد رسائل Unread")
            imap.close()
            imap.logout()
            return []

        email_id_list = email_ids[0].split()
        email_id_list = email_id_list[-max_results:]

        messages = [{"id": email_id.decode()} for email_id in email_id_list]

        imap.close()
        imap.logout()

        logger.info(f"📧 وُجدت {len(messages)} رسالة جديدة")
        return messages

    except Exception as e:
        logger.error(f"❌ List Error: {e}")
        return []


def get_message(email_id: str) -> Optional[email.message.Message]:
    """جلب الإيميل الكامل"""
    try:
        imap = get_imap_connection()
        imap.select("INBOX")

        status, email_data = imap.fetch(email_id, '(RFC822)')

        if status != 'OK':
            logger.warning(f"⚠️ لم يتم جلب الإيميل {email_id}")
            imap.close()
            imap.logout()
            return None

        email_body = email_data[0][1]
        message = email.message_from_bytes(email_body)

        imap.close()
        imap.logout()

        return message

    except Exception as e:
        logger.error(f"❌ Fetch Error: {e}")
        return None


# ============ استخراج البيانات ============

def extract_headers(message) -> Dict[str, str]:
    """استخراج الـ Headers الأساسية مع فك الترميز"""
    return {
        "from": decode_mime(message.get("From", "Unknown")),
        "subject": decode_mime(message.get("Subject", "(بدون موضوع)")),
        "to": decode_mime(message.get("To", "")),
        "date": message.get("Date", ""),
    }


def parse_sender(from_header: str) -> tuple:
    """تحليل From -> (الاسم, الإيميل)
    مثال: 'Ibrahim <ibrahimboudjenane10@gmail.com>' -> ('Ibrahim', 'ibrahimboudjenane10@gmail.com')
    """
    try:
        if '<' in from_header and '>' in from_header:
            name = from_header.split('<')[0].strip().strip('"')
            email_addr = from_header.split('<')[1].split('>')[0].strip()
            return name or email_addr, email_addr.lower()
        return from_header, from_header.lower()
    except Exception:
        return from_header, from_header.lower()


def extract_body(message) -> str:
    """استخراج نص الإيميل (text/plain أولاً، ثم HTML) مع حذف الـ quoted text"""
    body = ""

    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    break
                except Exception:
                    pass
            elif part.get_content_type() == "text/html" and not body:
                try:
                    html_body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    body = re.sub(r'<[^<]+?>', '', html_body)
                    break
                except Exception:
                    pass
    else:
        try:
            body = message.get_payload(decode=True).decode('utf-8', errors='ignore')
        except Exception:
            body = message.get_payload()

    body = remove_quoted_text(body)

    return body.strip() if body else ""


QUOTE_MARKERS = [
    re.compile(r"\n\s*Le [\s\S]{0,250}?a écrit\s*:"),                      # فرنسي، متعدد الأسطر
    re.compile(r"\n\s*On [\s\S]{0,250}?wrote:"),                           # إنجليزي
    re.compile(r"\n\s*-{2,}\s*Message d.origine\s*-{2,}", re.IGNORECASE),  # Message d'origine
    re.compile(r"\n\s*_{5,}"),                                             # خط فاصل
    re.compile(r"\n\s*De ?:[\s\S]{0,300}?Envoy[ée] ?:", re.IGNORECASE),    # ترويسة Outlook بالفرنسية
]


def remove_quoted_text(text: str) -> str:
    """حذف النص المقتبس من الردود (يبقى الرد الجديد فقط)."""
    if not text:
        return ""

    # 1) القطع عند أول علامة اقتباس
    cut_at = len(text)
    for pattern in QUOTE_MARKERS:
        m = pattern.search(text)
        if m and m.start() < cut_at:
            cut_at = m.start()
    text = text[:cut_at]

    # 2) حذف الأسطر المقتبسة التي تبدأ بـ ">"
    lines = [l for l in text.split('\n') if not l.lstrip().startswith('>')]

    return '\n'.join(lines).strip()


def extract_attachments_meta(message, email_id=None) -> List[Dict]:
    """استخراج معلومات المرفقات بدون تخزين كائن Message"""
    attachments = []

    if message.is_multipart():
        for part in message.walk():
            if part.get_content_disposition() == "attachment":
                filename = part.get_filename()
                if filename:
                    payload = part.get_payload(decode=True)
                    attachments.append({
                        "filename": decode_mime(filename),
                        "mime_type": part.get_content_type(),
                        "size": len(payload) if payload else 0,
                        "email_id": email_id,
                    })

    return attachments


def download_attachment(service, att_meta: Dict) -> bytes:
    """تحميل المرفق من Gmail باستخدام email_id و filename
    service parameter ignored (for IMAP, part is in att_meta)
    """
    email_id = att_meta.get("email_id")
    filename = att_meta.get("filename")

    if not email_id or not filename:
        logger.error("❌ معلومات المرفق ناقصة")
        return b""

    try:
        imap = get_imap_connection()
        imap.select("INBOX")

        status, email_data = imap.fetch(email_id, "(RFC822)")

        if status != "OK":
            logger.error(f"❌ لم يتم جلب الإيميل: {email_id}")
            imap.close()
            imap.logout()
            return b""

        raw_email = email_data[0][1]
        message = email.message_from_bytes(raw_email)

        for part in message.walk():
            if part.get_content_disposition() == "attachment":
                part_filename = decode_mime(part.get_filename() or "")

                if part_filename == filename:
                    data = part.get_payload(decode=True) or b""
                    imap.close()
                    imap.logout()
                    return data

        imap.close()
        imap.logout()

        logger.error(f"❌ المرفق غير موجود: {filename}")
        return b""

    except Exception as e:
        logger.error(f"❌ Attachment Download Error: {e}")
        return b""


# ============ تغيير حالة الإيميل ============

def mark_as_read(email_id: str):
    """وضع علامة مقروء على الإيميل"""
    try:
        imap = get_imap_connection()
        imap.select("INBOX")
        imap.store(email_id, '+FLAGS', '\\Seen')
        imap.close()
        imap.logout()
        logger.info(f"✅ Marked as read: {email_id}")
    except Exception as e:
        logger.error(f"❌ Mark Read Error: {e}")


def archive_email(email_id: str):
    """نقل الإيميل للأرشيف"""
    try:
        imap = get_imap_connection()
        imap.select("INBOX")
        imap.copy(email_id, 'Archive')
        imap.store(email_id, '+FLAGS', '\\Deleted')
        imap.expunge()
        imap.close()
        imap.logout()
        logger.info(f"📁 Archived: {email_id}")
    except Exception as e:
        logger.error(f"❌ Archive Error: {e}")


# ============ اختبار الاتصال ============

def test_connection() -> bool:
    """اختبار الاتصال بـ Gmail IMAP"""
    try:
        imap = get_imap_connection()
        print("✅ Gmail IMAP Connection Successful!")
        imap.close()
        imap.logout()
        return True
    except Exception as e:
        print(f"❌ Connection Failed: {e}")
        return False


if __name__ == "__main__":
    test_connection()