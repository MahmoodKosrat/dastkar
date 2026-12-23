"""The words of the emails, in the account's language. No name or anything else a person typed goes into them: anyone
can sign up with a stranger's address. Kurdish and Arabic are drafts for native review."""

from html import escape

TEXTS = {
    "reset": {
        "en": ("Your Dastkar password code",
               "Use this code in Dastkar to set a new password.",
               "It works for 15 minutes. If you did not ask for it, you can ignore this email."),
        "ckb": ("کۆدی وشەی نهێنی دەستکار",
                "ئەم کۆدە لە دەستکار بەکاربهێنە بۆ دانانی وشەی نهێنی نوێ.",
                "بۆ ماوەی 15 خولەک کاردەکات. ئەگەر داوات نەکردووە، دەتوانیت ئەم ئیمەیڵە پشتگوێ بخەیت."),
        "ar": ("رمز كلمة المرور في دستكار",
               "استخدم هذا الرمز في دستكار لتعيين كلمة مرور جديدة.",
               "يعمل لمدة 15 دقيقة. إن لم تطلبه فيمكنك تجاهل هذه الرسالة."),
    },
    "activate": {
        "en": ("Set up your Dastkar account",
               "Use this code in Dastkar to choose your password.",
               "It works for 15 minutes. If you did not expect it, you can ignore this email."),
        "ckb": ("هەژماری دەستکارەکەت ئامادە بکە",
                "ئەم کۆدە لە دەستکار بەکاربهێنە بۆ هەڵبژاردنی وشەی نهێنییەکەت.",
                "بۆ ماوەی 15 خولەک کاردەکات. ئەگەر چاوەڕێت نەدەکرد، دەتوانیت ئەم ئیمەیڵە پشتگوێ بخەیت."),
        "ar": ("أعدّ حسابك في دستكار",
               "استخدم هذا الرمز في دستكار لاختيار كلمة مرورك.",
               "يعمل لمدة 15 دقيقة. إن لم تكن تنتظره فيمكنك تجاهل هذه الرسالة."),
    },
    "verify": {
        "en": ("Confirm your email for Dastkar",
               "Type this code in Dastkar, signed in to your account, to confirm this email address.",
               "It works for 15 minutes. If you did not ask for it, you can ignore this email."),
        "ckb": ("ئیمەیڵەکەت بۆ دەستکار پشتڕاست بکەرەوە",
                "ئەم کۆدە لە دەستکار بنووسە، لە کاتێکدا چوویتەتە ناو هەژمارەکەت، بۆ پشتڕاستکردنەوەی ئەم ئیمەیڵە.",
                "بۆ ماوەی 15 خولەک کاردەکات. ئەگەر داوات نەکردووە، دەتوانیت ئەم ئیمەیڵە پشتگوێ بخەیت."),
        "ar": ("أكّد بريدك الإلكتروني في دستكار",
               "اكتب هذا الرمز في دستكار وأنت داخل حسابك لتأكيد هذا البريد الإلكتروني.",
               "يعمل لمدة 15 دقيقة. إن لم تطلبه فيمكنك تجاهل هذه الرسالة."),
    },
    "invite": {
        "en": ("An account was made for you on Dastkar",
               "To start using it, open Dastkar, choose “Forgot password” on the sign-in screen and enter this email address.",
               "If you did not expect this, you can ignore this email."),
        "ckb": ("هەژمارێک لە دەستکار بۆت دروستکرا",
                "بۆ دەستپێکردن، دەستکار بکەرەوە، لە شاشەی چوونەژوورەوە «وشەی نهێنیم بیرچووە» هەڵبژێرە و ئەم ئیمەیڵە بنووسە.",
                "ئەگەر چاوەڕێی ئەمە نەبوویت، دەتوانیت ئەم ئیمەیڵە پشتگوێ بخەیت."),
        "ar": ("أُنشئ لك حساب في دستكار",
               "للبدء باستخدامه افتح دستكار، واختر «نسيت كلمة المرور» في شاشة الدخول، وأدخل هذا البريد الإلكتروني.",
               "إن لم تكن تنتظر هذا فيمكنك تجاهل هذه الرسالة."),
    },
    "recovered": {
        "en": ("Your Dastkar account was moved to this address",
               "To get back in, open Dastkar, choose “Forgot password” on the sign-in screen and enter this email address.",
               "If you did not ask for this, contact Dastkar support."),
        "ckb": ("هەژماری دەستکارەکەت گوازرایەوە بۆ ئەم ئیمەیڵە",
                "بۆ گەڕانەوە، دەستکار بکەرەوە، لە شاشەی چوونەژوورەوە «وشەی نهێنیم بیرچووە» هەڵبژێرە و ئەم ئیمەیڵە بنووسە.",
                "ئەگەر تۆ داوای ئەمەت نەکردووە، پەیوەندی بە پشتگیری دەستکارەوە بکە."),
        "ar": ("نُقل حسابك في دستكار إلى هذا العنوان",
               "للعودة إليه افتح دستكار، واختر «نسيت كلمة المرور» في شاشة الدخول، وأدخل هذا البريد الإلكتروني.",
               "إن لم تطلب هذا فتواصل مع دعم دستكار."),
    },
    "email_changed": {
        "en": ("Your Dastkar email address was changed",
               "The email address of your Dastkar account was changed. This address will not receive its messages any more.",
               "If you did not do this, contact Dastkar support."),
        "ckb": ("ئیمەیڵی هەژماری دەستکارەکەت گۆڕدرا",
                "ئیمەیڵی هەژمارەکەت لە دەستکار گۆڕدرا. ئەم ئیمەیڵە چیتر پەیامەکانی وەرناگرێت.",
                "ئەگەر تۆ ئەمەت نەکردووە، پەیوەندی بە پشتگیری دەستکارەوە بکە."),
        "ar": ("تغيّر البريد الإلكتروني لحسابك في دستكار",
               "تغيّر البريد الإلكتروني لحسابك في دستكار. لن يستقبل هذا العنوان رسائله بعد الآن.",
               "إن لم تكن أنت من فعل ذلك فتواصل مع دعم دستكار."),
    },
    "password_reset": {
        "en": ("Your Dastkar password was changed",
               "A new password was just set with a code sent to this address, and every device was signed out.",
               "If you did not do this, contact Dastkar support."),
        "ckb": ("وشەی نهێنی دەستکارەکەت گۆڕدرا",
                "وشەی نهێنییەکی نوێ دانرا بە کۆدێک کە نێردرا بۆ ئەم ئیمەیڵە، و لە هەموو ئامێرەکان چوویتە دەرەوە.",
                "ئەگەر تۆ ئەمەت نەکردووە، پەیوەندی بە پشتگیری دەستکارەوە بکە."),
        "ar": ("تغيّرت كلمة مرورك في دستكار",
               "عُيّنت كلمة مرور جديدة برمز أُرسل إلى هذا العنوان، وسُجّل خروج كل الأجهزة.",
               "إن لم تكن أنت من فعل ذلك فتواصل مع دعم دستكار."),
    },
    "recovery_started": {
        "en": ("Recovery of your Dastkar account was asked for",
               "Someone asked the owner of Dastkar to recover your account and move it to another email address. "
               "Nothing changes for at least 72 hours.",
               "If this was not you, contact Dastkar support now."),
        "ckb": ("داوای گەڕاندنەوەی هەژماری دەستکارەکەت کراوە",
                "کەسێک داوای لە خاوەنی دەستکار کردووە هەژمارەکەت بگەڕێنێتەوە و بیگوازێتەوە بۆ ئیمەیڵێکی تر. "
                "بۆ ماوەی لانیکەم 72 کاتژمێر هیچ ناگۆڕێت.",
                "ئەگەر تۆ نەبوویت، ئێستا پەیوەندی بە پشتگیری دەستکارەوە بکە."),
        "ar": ("طُلب استرداد حسابك في دستكار",
               "طلب أحدهم من مالك دستكار استرداد حسابك ونقله إلى بريد إلكتروني آخر. لن يتغير شيء قبل 72 ساعة على الأقل.",
               "إن لم تكن أنت، فتواصل مع دعم دستكار الآن."),
    },
}


def compose(template, language, code=None):
    """(subject, plain text, HTML). A code stands alone on its line."""
    language = language if language in ("ckb", "ar") else "en"
    subject, first, last = TEXTS[template][language]
    parts = [first, *([code] if code else []), last]
    direction = "ltr" if language == "en" else "rtl"
    shown = [
        f'<p dir="ltr" style="font-size:1.6em;letter-spacing:3px">{escape(part)}</p>' if part == code
        else f"<p>{escape(part)}</p>"
        for part in parts
    ]  # fmt: skip
    html = f'<div dir="{direction}" lang="{language}">{"".join(shown)}</div>'
    return subject, "\n\n".join(parts) + "\n", html
