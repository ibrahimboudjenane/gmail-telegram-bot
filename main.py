"""
main.py (محدّث لـ IMAP)
البرنامج الرئيسي: يراقب Gmail عبر IMAP، ويبعث للـ Telegram (مباشرة أو عبر موافقة)
تشغيل: python main.py
"""

import logging
import os
import html
from pathlib import Path
from datetime import time
import asyncio

import nest_asyncio
nest_asyncio.apply()

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

import database as db
import gmail_service as gmail
from file_processor import process_attachment, text_to_image, cleanup_file

# ============ الإعدادات ============
BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN")
CHAT_ID = int(os.getenv("CHAT_ID", "0"))
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

config = db.load_config()
TOPICS: dict = config.get("topics", {})
CHECK_INTERVAL = config.get("gmail", {}).get("check_interval_seconds", 30)
MAX_RESULTS = config.get("gmail", {}).get("max_results_per_check", 10)

# ============ Logging ============
logging.basicConfig(
    filename=str(BASE_DIR / "bot.log"),
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    encoding="utf-8",
)
console = logging.StreamHandler()
console.setLevel(logging.INFO)
logging.getLogger().addHandler(console)
logger = logging.getLogger(__name__)

def topic_name_for_id(topic_id: int) -> str:
    for name, tid in TOPICS.items():
        if tid == topic_id:
            return name
    return "General"

# ============ Gmail Job (دوري) ============

async def check_gmail_job(context: ContextTypes.DEFAULT_TYPE):
    """يفحص الإيميلات الجديدة كل X ثانية"""
    try:
        messages = gmail.list_unread_messages(max_results=MAX_RESULTS)

        for msg_meta in messages:
            msg_id = msg_meta["id"]
            
            # تحقق: موجود في pending؟
            if db.get_pending_email(msg_id):
                gmail.mark_as_read(msg_id)
                continue

            # جلب الإيميل الكامل
            full_msg = gmail.get_message(msg_id)
            if not full_msg:
                continue

            headers = gmail.extract_headers(full_msg)
            sender_name, sender_email = gmail.parse_sender(headers["from"])
            subject = headers["subject"]
            body = gmail.extract_body(full_msg)
            attachments_meta = gmail.extract_attachments_meta(full_msg, msg_id)
            entry = {
                "id": msg_id,
                "sender_name": sender_name,
                "sender_email": sender_email,
                "subject": subject,
                "body": body,
                "attachments": attachments_meta,
            }

            # تحقق: Private Email؟
            if db.is_private_email(subject) or db.is_private_email(body):
                await context.bot.send_message(
                    chat_id=ADMIN_ID,
                    text=(
                        f"🔒 <b>إيميل خاص</b>\n\n"
                        f"من: {html.escape(sender_name)}\n"
                        f"الموضوع: {html.escape(subject)}"
                    ),
                    parse_mode="HTML"
                )
                
                gmail.mark_as_read(msg_id)
                logger.info(f"🔒 إيميل خاص: {sender_email}")
                continue

            # تحقق: Permanent Professor؟
            permanent = db.get_permanent_professor(sender_email)

            if permanent:
                await send_email_content(context, entry, permanent["topic_id"], permanent["topic_name"])
                gmail.mark_as_read(msg_id)
                db.add_to_history(entry, "approved")
                logger.info(f"✅ تم الإرسال مباشرة (Permanent): {sender_email}")
            else:
                db.add_pending_email(entry)
                gmail.mark_as_read(msg_id)
                await notify_pending(context, entry)
                logger.info(f"⏳ أضيف للـ pending: {sender_email}")

    except Exception as e:
        logger.error(f"❌ خطأ في فحص Gmail: {e}")
        try:
            await context.bot.send_message(ADMIN_ID, f"⚠️ خطأ في فحص Gmail:\n{str(e)[:200]}")
        except Exception:
            pass

async def send_email_content(context, entry: dict, topic_id: int, topic_name: str):
    """يبعث محتوى الإيميل (مرفقات + نص) لـ Topic معين"""
    sent_something = False

    for att_meta in entry["attachments"]:
        try:
            data = gmail.download_attachment(None, att_meta)  # IMAP: pass None for service
            file_path = process_attachment(att_meta["filename"], att_meta["mime_type"], data)
            is_image = Path(file_path).suffix.lower() in (".png", ".jpg", ".jpeg", ".gif", ".webp")
            await send_file_to_topic(
                context, file_path, topic_id,
                caption=f"📎 {att_meta['filename']}", is_photo=is_image,
            )
            cleanup_file(file_path)
            sent_something = True
        except Exception as e:
            logger.error(f"خطأ في معالجة مرفق {att_meta.get('filename')}: {e}")

    if entry["body"] and (len(entry["body"].strip()) > 15 or not sent_something):
        try:
            img_path = text_to_image(entry["sender_name"], entry["subject"], entry["body"], topic_name)
            await send_file_to_topic(context, img_path, topic_id, is_photo=True)
            cleanup_file(img_path)
        except Exception as e:
            logger.error(f"خطأ في تحويل النص لصورة: {e}")
            # Fallback: إرسال نص عادي
            try:
                await context.bot.send_message(
                    CHAT_ID,
                    f"📧 من: {entry['sender_name']}\n📌 {entry['subject']}\n\n{entry['body'][:3000]}",
                    message_thread_id=topic_id,
                )
            except Exception:
                pass

async def send_file_to_topic(context, file_path, topic_id, caption="", is_photo=False):
    """يبعث ملف لـ Topic"""
    with open(file_path, "rb") as f:
        if is_photo:
            await context.bot.send_photo(CHAT_ID, photo=f, caption=caption, message_thread_id=topic_id)
        else:
            await context.bot.send_document(CHAT_ID, document=f, caption=caption, message_thread_id=topic_id)

async def notify_pending(context, entry: dict):
    """يبعث تنبيه للأدمن مع أزرار موافق/رفض"""

    preview = entry["body"][:150] + (
        "..." if len(entry["body"]) > 150 else ""
    )

    preview = html.escape(preview)
    sender_name = html.escape(entry["sender_name"])
    sender_email = html.escape(entry["sender_email"])
    subject = html.escape(entry["subject"])

    att_info = (
        f"\n📎 مرفقات: {len(entry['attachments'])}"
        if entry["attachments"]
        else ""
    )

    text = (
        f"📧 <b>إيميل جديد - محتاج موافقة</b>\n\n"
        f"👤 من: {sender_name} ({sender_email})\n"
        f"📌 الموضوع: {subject}"
        f"{att_info}\n\n"
        f"📝 معاينة:\n<i>{preview or '(بدون نص)'}</i>"
    )

    keyboard = [[
        InlineKeyboardButton(
            "✅ وافق",
            callback_data=f"appr:{entry['id']}"
        ),
        InlineKeyboardButton(
            "❌ رفض",
            callback_data=f"rej:{entry['id']}"
        ),
    ]]

    await context.bot.send_message(
        ADMIN_ID,
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

# ============ أزرار Telegram (Callbacks) ============

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data

    # خطوة 1: ضغط "وافق" -> اختيار الـ Topic
    if data.startswith("appr:"):
        email_id = data.split(":", 1)[1]
        buttons, row = [], []
        for name, tid in TOPICS.items():
            row.append(InlineKeyboardButton(name, callback_data=f"top:{email_id}:{tid}"))
            if len(row) == 2:
                buttons.append(row)
                row = []
        if row:
            buttons.append(row)
        await query.edit_message_text(
            text=(query.message.text or "") + "\n\n📍 اختر الـ Topic:",
            reply_markup=InlineKeyboardMarkup(buttons),
        )

    # رفض
    elif data.startswith("rej:"):
        email_id = data.split(":", 1)[1]
        entry = db.get_pending_email(email_id)
        if entry:
            db.add_to_history(entry, "rejected")
            db.remove_pending_email(email_id)
        await query.edit_message_text(text="❌ تم رفض الإيميل")

    # خطوة 2: تم اختيار الـ Topic -> إرسال المحتوى
    elif data.startswith("top:"):
        _, email_id, topic_id_str = data.split(":")
        topic_id = int(topic_id_str)
        topic_name = topic_name_for_id(topic_id)

        entry = db.get_pending_email(email_id) or db.find_in_history(email_id)
        if not entry:
            await query.edit_message_text(text="⚠️ الإيميل ماعادش موجود")
            return

        await send_email_content(context, entry, topic_id, topic_name)
        db.add_to_history(entry, "approved")
        db.remove_pending_email(email_id)

        keyboard = [[
            InlineKeyboardButton("🔒 خليه Permanent", callback_data=f"perm:{email_id}:{topic_id}"),
            InlineKeyboardButton("⏳ مرة واحدة", callback_data=f"skip:{email_id}"),
        ]]
        await query.edit_message_text(
            text=f"✅ تم الإرسال إلى: {topic_name}\n\nخليه Permanent باش يتبعث تلقائياً؟",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )

    # خطوة 3أ: خليه Permanent
    elif data.startswith("perm:"):
        _, email_id, topic_id_str = data.split(":")
        topic_id = int(topic_id_str)
        topic_name = topic_name_for_id(topic_id)

        entry = db.get_pending_email(email_id) or db.find_in_history(email_id)
        if entry:
            db.add_permanent_professor(entry["sender_email"], entry["sender_name"], topic_name, topic_id)
        db.remove_pending_email(email_id)

        name = entry["sender_name"] if entry else "المرسل"
        await query.edit_message_text(text=f"🔒 تم إضافة {name} كـ Permanent في: {topic_name}")

    # خطوة 3ب: مرة واحدة (بدون permanent)
    elif data.startswith("skip:"):
        email_id = data.split(":", 1)[1]
        db.remove_pending_email(email_id)
        await query.edit_message_text(text="✅ تم (بدون Permanent)")

# ============ أوامر البوت (Commands) ============

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 بوت Gmail → Telegram شغّال!\n\n"
        "الأوامر:\n"
        "/pending - شوف الإيميلات المعلقة\n"
        "/permanent - شوف قائمة Permanent Professors"
    )

async def pending_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ بدون صلاحية")
        return
    
    pending = db.get_all_pending()
    if not pending:
        await update.message.reply_text("✅ ماكاينش إيميلات معلقة حالياً")
        return
    lines = [f"⏳ عندك {len(pending)} إيميل معلق:\n"]
    for e in pending[:15]:
        lines.append(f"• {e['sender_name']} — {e['subject'][:40]}")
    await update.message.reply_text("\n".join(lines))

async def permanent_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    profs = db.load_professors().get("permanent", [])
    if not profs:
        await update.message.reply_text("ماكاين حتى Professor Permanent بعد")
        return
    lines = ["🔒 Permanent Professors:\n"]
    for p in profs:
        lines.append(f"• {p['name']} ({p['email']}) → {p['topic_name']}")
    await update.message.reply_text("\n".join(lines))

# ============ Cleanup Job ============

async def auto_cleanup_job(context: ContextTypes.DEFAULT_TYPE):
    """تنظيف السجل كل يوم الساعة 12 صباحاً"""
    try:
        history_path = BASE_DIR / "approved_history.json"
        if history_path.exists():
            os.remove(history_path)
            db.save_history({"approved": [], "rejected": []})
            logger.info("🗑️ تم حذف السجل")
            await context.bot.send_message(ADMIN_ID, "🌙 تم تحديث السجل تلقائياً")
    except Exception as e:
        logger.error(f"❌ خطأ تنظيف: {e}")

# ============ Main ============

async def main():
    if not BOT_TOKEN or not CHAT_ID or not ADMIN_ID:
        raise RuntimeError("❌ تأكد من ملف .env فيه BOT_TOKEN و CHAT_ID و ADMIN_ID")

    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("pending", pending_command))
    app.add_handler(CommandHandler("permanent", permanent_command))
    app.add_handler(CallbackQueryHandler(button_callback))

    app.job_queue.run_repeating(check_gmail_job, interval=CHECK_INTERVAL, first=10)
    app.job_queue.run_daily(auto_cleanup_job, time=time(hour=0, minute=0))

    logger.info(f"🚀 البوت بدأ الشغل (فحص كل {CHECK_INTERVAL} ثانية) - IMAP Mode")
    await app.run_polling()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("⏹️ تم إيقاف البوت")