# utils/price_utils.py
"""
أدوات تحويل وعرض الأسعار
يدعم الإدخال بالعربية والإنجليزية
العرض بالإنجليزية فقط
"""

import re
from decimal import Decimal, InvalidOperation

# خريطة الأرقام العربية إلى الإنجليزية
ARABIC_TO_ENGLISH_DIGITS = str.maketrans(
    '٠١٢٣٤٥٦٧٨٩',
    '0123456789'
)

def normalize_arabic_numbers(text: str) -> str:
    """
    تحويل الأرقام العربية إلى إنجليزية
    مثال: "١٬٢٣٤٬٥٦٧" -> "1234567"
    """
    if not text:
        return "0"

    normalized = str(text).translate(ARABIC_TO_ENGLISH_DIGITS)

    # إزالة كل شيء غير الرقم
    digits_only = re.sub(r'[^\d]', '', normalized)

    return digits_only if digits_only else "0"

def is_price_on_request(text: str) -> bool:
    normalized = re.sub(r'[\s_-]+', ' ', str(text or '').strip()).casefold()
    return normalized in {"على السوم", "حسب السوم", "على سوم", "السوم"}

def parse_price_input(text: str) -> int:
    """
    تحليل سعر رقمي واضح بالأرقام العربية أو الإنجليزية، مع دعم ألف ومليون.
    مثال: "1,200,000" -> 1200000
    مثال: "١٢٠٠٠٠٠" -> 1200000
    مثال: "650 ألف" -> 650000
    """
    normalized = str(text or '').translate(ARABIC_TO_ENGLISH_DIGITS).strip().casefold()
    normalized = normalized.replace('٫', '.').replace('٬', ',')
    normalized = re.sub(r'\s*(?:ريال(?:\s+سعودي)?|ر\.?\s*س\.?)\s*$', '', normalized).strip()

    multiplier = Decimal(1)
    unit_match = re.fullmatch(r'(.+?)\s*(ألف|الف|آلاف|الاف|مليون|ملايين)', normalized)
    if unit_match:
        normalized = unit_match.group(1).strip()
        unit = unit_match.group(2)
        multiplier = Decimal(1_000_000 if unit in {"مليون", "ملايين"} else 1_000)

    if not re.fullmatch(r'\d[\d,.]*', normalized):
        return 0

    try:
        if multiplier != 1:
            # Commas are grouping separators; a single dot may be a decimal.
            number = Decimal(normalized.replace(',', ''))
        else:
            # Without a unit, accept only integers and correctly grouped thousands.
            if not re.fullmatch(r'\d+|\d{1,3}(?:,\d{3})+|\d{1,3}(?:\.\d{3})+', normalized):
                return 0
            number = Decimal(normalized.replace(',', '').replace('.', ''))
        result = number * multiplier
        if result <= 0 or result != result.to_integral_value():
            return 0
        return int(result)
    except (InvalidOperation, ValueError):
        return 0

def format_price_en(price: int) -> str:
    """
    تنسيق السعر بالإنجليزية
    مثال: 1200000 -> "1,200,000 SAR"
    """
    if not price:
        return "0 SAR"

    formatted = f"{price:,}"
    return f"{formatted} SAR"

def format_price_ar(price: int) -> str:
    """
    تنسيق السعر بالعربية (للبوت فقط)
    مثال: 1200000 -> "1,200,000 ريال"
    """
    if not price:
        return "0 ريال"

    formatted = f"{price:,}"
    return f"{formatted} ريال"
