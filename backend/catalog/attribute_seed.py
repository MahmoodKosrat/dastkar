"""Initial product attributes per category slug: (key, type, required, unit, (en, ckb, ar), options[, (min, max)]).
Options are (key, en, ckb, ar); the optional limits are for numbers and measurements. Kurdish and Arabic are drafts for native-speaker review. These are
examples the Super Admin can change, not fixed forms; the food fields are not a food-safety
certification."""

S, L, N, M, B, ONE, MANY = "short_text", "long_text", "number", "measurement", "boolean", "single", "multiple"

SIZE = [("xs", "XS", "XS", "XS"), ("s", "S", "S", "S"), ("m", "M", "M", "M"), ("l", "L", "L", "L"), ("xl", "XL", "XL", "XL"), ("xxl", "XXL", "XXL", "XXL"), ("custom", "Custom size", "قەبارەی تایبەت", "مقاس خاص")]
DIM = [
    ("width_cm", M, False, "cm", ("Width", "پانی", "العرض"), [], (0.1, 1000)),
    ("height_cm", M, False, "cm", ("Height", "بەرزی", "الارتفاع"), [], (0.1, 1000)),
]
CARE = ("care_instructions", L, False, "", ("Care instructions", "ڕێنمایی چاودێری", "تعليمات العناية"), [])

ATTRIBUTES = {
    "homemade-food": [
        ("ingredients", L, True, "", ("Ingredients", "پێکهاتەکان", "المكونات"), []),
        ("allergens", MANY, False, "", ("Allergens", "هەستیارییەکان", "مسببات الحساسية"), [
            ("gluten", "Gluten", "گلوتین", "غلوتين"), ("nuts", "Tree nuts", "گوێز و بادەم", "مكسرات"),
            ("peanuts", "Peanuts", "فستق", "فول سوداني"), ("dairy", "Dairy", "شیرەمەنی", "ألبان"),
            ("eggs", "Eggs", "هێلکە", "بيض"), ("sesame", "Sesame", "کونجی", "سمسم"),
        ]),
        ("serving_size", S, False, "", ("Portion or serving size", "قەبارەی بەش", "حجم الحصة"), []),
        ("shelf_life", S, False, "", ("Shelf life", "ماوەی بەکارهێنان", "مدة الصلاحية"), []),
        ("storage_instructions", L, False, "", ("Storage instructions", "ڕێنماییی هەڵگرتن", "تعليمات التخزين"), []),
        ("preparation_notes", L, False, "", ("How it is prepared", "چۆنیەتی ئامادەکردن", "طريقة التحضير"), []),
    ],
    "art-and-paintings": [
        ("art_medium", ONE, True, "", ("Art medium", "جۆری ماددەی هونەری", "الخامة الفنية"), [
            ("oil", "Oil", "ڕۆن", "زيت"), ("acrylic", "Acrylic", "ئەکریلیک", "أكريليك"),
            ("watercolor", "Watercolor", "ئاوڕەنگ", "ألوان مائية"), ("pencil", "Pencil or charcoal", "پێنووس یان خەڵوز", "قلم رصاص أو فحم"),
            ("digital", "Digital", "دیجیتاڵ", "رقمي"), ("mixed", "Mixed media", "تێکەڵ", "خامات مختلطة"),
        ]),
        ("art_kind", ONE, True, "", ("Original or print", "ئەسڵ یان چاپ", "أصلي أو مطبوع"), [
            ("original", "Original artwork", "کاری ئەسڵی", "عمل أصلي"), ("print", "Print", "چاپ", "مطبوعة"),
        ]),
        ("width_cm", M, True, "cm", ("Width", "پانی", "العرض"), [], (1, 1000)),
        ("height_cm", M, True, "cm", ("Height", "بەرزی", "الارتفاع"), [], (1, 1000)),
        ("framing", ONE, False, "", ("Framing", "چوارچێوە", "الإطار"), [
            ("framed", "Framed", "چوارچێوەدار", "مؤطر"), ("unframed", "Unframed", "بێ چوارچێوە", "بدون إطار"),
        ]),
    ],
    "handmade-crafts": [
        ("materials", S, True, "", ("Materials", "ماددەکان", "المواد"), []),
        *DIM,
        ("weight_g", M, False, "g", ("Weight", "کێش", "الوزن"), [], (1, 100000)),
        CARE,
    ],
    "accessories-and-jewelry": [
        ("material", S, True, "", ("Material or metal", "ماددە یان مەعدەن", "المادة أو المعدن"), []),
        ("gemstone", S, False, "", ("Gemstone", "بەردی بەنرخ", "حجر كريم"), []),
        ("length_cm", M, False, "cm", ("Length or size", "درێژی یان قەبارە", "الطول أو المقاس"), [], (0.1, 500)),
        ("color", S, False, "", ("Color", "ڕەنگ", "اللون"), []),
        CARE,
    ],
    "clothing-and-embroidery": [
        ("fabric", S, True, "", ("Fabric", "قوماش", "القماش"), []),
        ("size", ONE, True, "", ("Size", "قەبارە", "المقاس"), SIZE),
        ("measurements", L, False, "", ("Measurements", "پێوانەکان", "القياسات"), []),
        ("color", S, False, "", ("Color", "ڕەنگ", "اللون"), []),
        ("washing_instructions", L, False, "", ("Washing instructions", "ڕێنماییی شتن", "تعليمات الغسيل"), []),
    ],
    "personalized-gifts": [
        ("materials", S, True, "", ("Materials", "ماددەکان", "المواد"), []),
        ("personalization_details", L, False, "", ("What can be personalized", "چی دەتوانرێت تایبەت بکرێت", "ما يمكن تخصيصه"), []),
        ("packaging", S, False, "", ("Packaging", "پێچان", "التغليف"), []),
        ("occasion", ONE, False, "", ("Occasion", "بۆنە", "المناسبة"), [
            ("wedding", "Wedding", "هاوسەرگیری", "زفاف"), ("birthday", "Birthday", "ڕۆژی لەدایکبوون", "عيد ميلاد"),
            ("graduation", "Graduation", "دەرچوون", "تخرج"), ("newborn", "New baby", "منداڵی نوێ", "مولود جديد"),
            ("other", "Other", "تر", "أخرى"),
        ]),
    ],
    "other-handmade-products": [
        ("materials", S, False, "", ("Materials", "ماددەکان", "المواد"), []),
        *DIM,
        ("care_information", L, False, "", ("Care or additional information", "چاودێری یان زانیاریی زیاتر", "العناية أو معلومات إضافية"), []),
    ],
}  # fmt: skip
