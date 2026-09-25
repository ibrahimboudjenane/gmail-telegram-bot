"""
database.py
إدارة كل ملفات JSON (config, professors, pending emails, history)
مع معالجة الأخطاء والتطبيع
"""

import json
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).parent

CONFIG_FILE = BASE_DIR / "config.json"
PROFESSORS_FILE = BASE_DIR / "professors.json"
PENDING_FILE = BASE_DIR / "pending_emails.json"
HISTORY_FILE = BASE_DIR / "approved_history.json"


def _load_json(path: Path, default):
    """حمّل JSON مع معالجة الأخطاء وإنشاء افتراضي"""
    if not path.exists():
        _save_json(path, default)
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError:
        # ملف تالف -> رجّع الافتراضي بدون ما يكسر البرنامج
        return default


def _save_json(path: Path, data):
    """احفظ JSON بصيغة جميلة"""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ============ CONFIG ============

def load_config():
    """حمّل الإعدادات"""
    return _load_json(CONFIG_FILE, {
        "topics": {},
        "gmail": {
            "check_interval_seconds": 300,
            "max_results_per_check": 10
        }
    })


# ============ PROFESSORS ============

def load_professors():
    """حمّل قائمة الأساتذة Permanent"""
    return _load_json(PROFESSORS_FILE, {"permanent": []})


def save_professors(data):
    """احفظ قائمة الأساتذة"""
    _save_json(PROFESSORS_FILE, data)


def get_permanent_professor(email: str):
    """ابحث عن أستاذ Permanent"""
    email = (email or "").lower().strip()
    data = load_professors()
    for prof in data.get("permanent", []):
        if prof["email"].lower().strip() == email:
            return prof
    return None


def add_permanent_professor(email, name, topic_name, topic_id):
    """أضيف أستاذ Permanent (أو حدّثه إذا موجود)"""
    email = (email or "").lower().strip()
    data = load_professors()
    
    # حذف القديم إذا موجود (تحديث)
    data["permanent"] = [p for p in data.get("permanent", []) if p["email"].lower() != email]
    
    # أضيف الجديد
    data["permanent"].append({
        "email": email,
        "name": name,
        "topic_name": topic_name,
        "topic_id": topic_id,
        "added_on": datetime.now().isoformat(timespec="seconds"),
    })
    save_professors(data)


def remove_permanent_professor(email):
    """احذف أستاذ Permanent"""
    email = (email or "").lower().strip()
    data = load_professors()
    data["permanent"] = [p for p in data.get("permanent", []) if p["email"].lower() != email]
    save_professors(data)


# ============ PENDING EMAILS ============

def load_pending():
    """حمّل الإيميلات المعلقة"""
    return _load_json(PENDING_FILE, {"pending": []})


def save_pending(data):
    """احفظ الإيميلات المعلقة"""
    _save_json(PENDING_FILE, data)


def add_pending_email(entry: dict):
    """أضيف إيميل معلق"""
    data = load_pending()
    data["pending"].append(entry)
    save_pending(data)


def get_pending_email(email_id: str):
    """ابحث عن إيميل معلق"""
    data = load_pending()
    for e in data.get("pending", []):
        if e["id"] == email_id:
            return e
    return None


def remove_pending_email(email_id: str):
    """احذف إيميل معلق"""
    data = load_pending()
    data["pending"] = [e for e in data.get("pending", []) if e["id"] != email_id]
    save_pending(data)


def get_all_pending():
    """احصل على كل الإيميلات المعلقة"""
    return load_pending().get("pending", [])


# ============ HISTORY ============

def load_history():
    """حمّل السجل (موافق + رفض)"""
    return _load_json(HISTORY_FILE, {"approved": [], "rejected": []})


def save_history(data):
    """احفظ السجل"""
    _save_json(HISTORY_FILE, data)


def add_to_history(entry: dict, status: str):
    """أضيف إيميل للسجل"""
    data = load_history()
    
    # نسخة عشان ما نأثرش على الأصل
    record = dict(entry)
    record["status"] = status
    record["decided_on"] = datetime.now().isoformat(timespec="seconds")
    
    if status == "approved":
        data["approved"].append(record)
    else:
        data["rejected"].append(record)
    save_history(data)


def find_in_history(email_id: str):
    """ابحث عن إيميل في السجل"""
    data = load_history()
    for e in data.get("approved", []) + data.get("rejected", []):
        if e["id"] == email_id:
            return e
    return None


def is_private_email(text: str) -> bool:
    """تحقق إذا الإيميل خاص (مسؤول فقط)"""
    if not text:
        return False
    keywords = ["خاص", "private", "confidential", "للمسؤول فقط", "admin only", "مسؤول فقط"]
    text_lower = text.lower()
    return any(k in text_lower for k in keywords)