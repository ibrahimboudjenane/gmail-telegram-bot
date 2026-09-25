from PIL import Image, ImageDraw, ImageFont
import arabic_reshaper
from bidi.algorithm import get_display

def create_twitter_post(name, title, email, message):
    """ينشئ صورة مثل Twitter Post"""
    
    width, height = 600, 800
    img = Image.new('RGB', (width, height), color='#000000')
    draw = ImageDraw.Draw(img)
    
    try:
        font_name = ImageFont.truetype("fonts/Thmanyah-Regular.otf", 28)
        font_title = ImageFont.truetype("fonts/Thmanyah-Bold.otf", 24)
        font_email = ImageFont.truetype("fonts/Thmanyah-Regular.otf", 16)
        font_message = ImageFont.truetype("fonts/Thmanyah-Regular.otf", 18)
    except:
        font_name = ImageFont.load_default()
        font_title = font_name
        font_email = font_name
        font_message = font_name
    
    def ar(text):
        try:
            return get_display(arabic_reshaper.reshape(text))
        except:
            return text
    
    white = '#FFFFFF'
    gray = '#A0A0A0'
    
    y_pos = 40
    name_ar = ar(name)
    draw.text((40, y_pos), name_ar, font=font_name, fill=white)
    y_pos += 50
    
    title_ar = ar(title)
    draw.text((40, y_pos), title_ar, font=font_title, fill=white)
    y_pos += 60
    
    email_ar = ar(email)
    draw.text((40, y_pos), email_ar, font=font_email, fill=gray)
    y_pos += 50
    
    message_ar = ar(message)
    words = message_ar.split()
    line = ""
    for word in words:
        if len(line + word) < 35:
            line += word + " "
        else:
            draw.text((40, y_pos), line, font=font_message, fill=white)
            y_pos += 35
            line = word + " "
    if line:
        draw.text((40, y_pos), line, font=font_message, fill=white)
    
    img.save("twitter_post.png")
    print("✅ تم إنشاء الصورة: twitter_post.png")