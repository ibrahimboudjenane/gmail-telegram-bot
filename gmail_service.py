"""
gmail_service.py (IMAP Version) - مع حذف الـ quoted text من الـ replies
"""

import imaplib
import email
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

        # ابحث عن رسائل Unread
        status, email_ids = imap.search(None, 'UNSEEN')

        if status != 'OK':
            logger.warning("⚠️ لم توجد رسائل Unread")
            imap.close()
            imap.logout()
            return []

        email_id_list = email_ids[0].split()

        # خذ آخر X رسائل
        email_id_list = email_id_list[-max_results:]

        messages = []
        for email_id in email_id_list:
            messages.append({"id": email_id.decode()})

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
    """استخراج الـ Headers الأساسية"""
    return {
        "from": message.get("From", "Unknown"),
        "subject": message.get("Subject", "(بدون موضوع)"),
        "to": message.get("To", ""),
        "date": message.get("Date", ""),
    }

def parse_sender(from_header: str) -> tuple:
    """تحليل From header -> (name, email)
    مثال: 'Ibrahim <ibrahimboudjenane10@gmail.com>' -> ('Ibrahim', 'ibrahimboudjenane10@gmail.com')
    """
    try:
        if '<' in from_header and '>' in from_header:
            name = from_header.split('<')[0].strip().strip('"')
            email_addr = from_header.split('<')[1].split('>')[0].strip()
            return name or email_addr, email_addr.lower()
        else:
            return from_header, from_header.lower()
    except:
        return from_header, from_header.lower()

def extract_body(message) -> str:
    """استخراج نص الإيميل (text/plain أولاً، ثم HTML)
    مع حذف الـ quoted text من الـ replies
    """
    body = ""

    if message.is_multipart():
        # جزّء multipart: ابحث عن text/plain
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    break
                except:
                    pass
            # fallback: HTML
            elif part.get_content_type() == "text/html" and not body:
                try:
                    html_body = part.get_payload(decode=True).decode('utf-8', errors='ignore')
                    # نظّف HTML البسيط
                    import re
                    body = re.sub('<[^<]+?>', '', html_body)
                    break
                except:
                    pass
    else:
        # simple text message
        try:
            body = message.get_payload(decode=True).decode('utf-8', errors='ignore')
        except:
            body = message.get_payload()

    # ✅ حذف الـ quoted text (الرسائل السابقة)
    body = remove_quoted_text(body)

    return body.strip() if body else ""


def remove_quoted_text(text: str) -> str:
    """حذف الـ quoted text من الـ replies
    يحذف أي شيء بعد:
    - On ... wrote:
    - -------- Original Message --------
    - ___________________________________
    - > (في بداية السطر)
    """
    lines = text.split('\n')
    result = []
    in_quote = False

    for line in lines:
        # علامات بداية الـ quote
        if any(marker in line for marker in [
            'On ',
            'wrote:',
            '-------- Original Message --------',
            '_______________________________',
            'From:',
            'Sent:',
            'To:',
            'Subject:'
        ]):
            in_quote = True

        # علامات الـ quoted lines (> في البداية)
        if line.strip().startswith('>'):
            in_quote = True

        # إذا ما في quote، أضف السطر
        if not in_quote:
            result.append(line)

        # إذا كان السطر فارغ، نهاية الـ quote section
        if in_quote and line.strip() == '':
            in_quote = False

    # احذف الأسطر الفارغة في النهاية
    while result and result[-1].strip() == '':
        result.pop()

    return '\n'.join(result)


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
                        "filename": filename,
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
                part_filename = part.get_filename()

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