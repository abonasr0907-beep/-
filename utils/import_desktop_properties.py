"""Preview and import property folders into the static site's local data."""

import argparse
import json
import re
import shutil
import sys
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps

from utils.price_utils import is_price_on_request, parse_price_input

DEFAULT_SOURCE = Path(r"C:\Users\user\OneDrive\Desktop\عروض الموقع")
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
IMAGE_LIMITS = {"land": 6, "resthouse": 25, "farm": 25}
TYPE_LABELS = {"land": "أرض سكنية", "resthouse": "استراحة", "farm": "مزرعة"}
TYPE_ALIASES = {
    "أرض": "land",
    "ارض": "land",
    "أرض سكنية": "land",
    "ارض سكنية": "land",
    "استراحة": "resthouse",
    "استراحات": "resthouse",
    "مزرعة": "farm",
    "مزارع": "farm",
}
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _normalize(value):
    return unicodedata.normalize("NFKC", str(value)).translate(ARABIC_DIGITS).strip()


def parse_folder_name(name):
    """Parse TYPE__LOCATION__AREA__STREET-WIDTH__PRICE without guessing."""
    parts = str(name).split("__")
    if len(parts) != 5:
        raise ValueError("اسم المجلد يجب أن يتكون من خمسة أجزاء مفصولة بـ __")

    type_name, location, area_text, street_text, price_text = [
        _normalize(part) for part in parts
    ]
    prop_type = TYPE_ALIASES.get(type_name)
    if not prop_type:
        raise ValueError("نوع العقار غير معروف")
    if not re.fullmatch(r"[\w -]+", location):
        raise ValueError("الموقع فارغ أو يحتوي رموزاً غير مدعومة")

    area_match = re.fullmatch(r"(\d+|\d{1,3}(?:[,٬]\d{3})+)\s*(?:م2|متر مربع)", area_text)
    if not area_match:
        raise ValueError("المساحة يجب أن تكون مثل 5000م2")
    area = int(area_match.group(1).replace(",", "").replace("٬", ""))
    if area <= 0:
        raise ValueError("المساحة يجب أن تكون أكبر من صفر")

    street_match = re.fullmatch(r"شارع[- ]+(\d+)\s*م", street_text)
    if not street_match:
        raise ValueError("عرض الشارع يجب أن يكون بصيغة مثل شارع-15م")
    street_width = int(street_match.group(1))
    if street_width <= 0:
        raise ValueError("عرض الشارع يجب أن يكون أكبر من صفر")

    if is_price_on_request(price_text):
        price = None
        price_on_request = True
        display_price = "على السوم"
    else:
        price = parse_price_input(price_text.replace("-", " "))
        if price <= 0:
            raise ValueError("السعر غير واضح؛ استخدم مبلغاً رقمياً أو على-السوم")
        price_on_request = False
        display_price = None

    return {
        "type": prop_type,
        "title": f"{TYPE_LABELS[prop_type]} في {location}",
        "location": location,
        "area": area,
        "size_sqm": area,
        "street_width_m": street_width,
        "price": price,
        "price_on_request": price_on_request,
        "price_text": display_price,
    }


def _validate_image(path):
    try:
        with Image.open(path) as image:
            image.verify()
        with Image.open(path) as image:
            if image.width <= 0 or image.height <= 0:
                raise ValueError("أبعاد الصورة غير صالحة")
            expected_formats = {
                ".jpg": "JPEG",
                ".jpeg": "JPEG",
                ".png": "PNG",
                ".webp": "WEBP",
            }
            if image.format != expected_formats[path.suffix.lower()]:
                raise ValueError("امتداد الصورة لا يطابق محتواها")
    except (OSError, ValueError) as error:
        raise ValueError(f"صورة غير صالحة ({path.name}): {error}") from error


def build_import_plan(source_root):
    """Inspect property folders only; never writes to the source or project."""
    source_root = Path(source_root)
    if not source_root.is_dir():
        raise FileNotFoundError(f"مجلد المصدر غير موجود: {source_root}")

    plan = []
    for folder in sorted(path for path in source_root.iterdir() if path.is_dir()):
        entry = {"folder": folder.name, "source_dir": folder, "images": [], "property": None, "error": None}
        try:
            entry["property"] = parse_folder_name(folder.name)
            images = sorted(
                path for path in folder.rglob("*")
                if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
            )
            if not images:
                raise ValueError("لا توجد صور مدعومة داخل المجلد")
            image_limit = IMAGE_LIMITS[entry["property"]["type"]]
            if len(images) > image_limit:
                raise ValueError(f"عدد الصور {len(images)} يتجاوز الحد لهذا النوع ({image_limit})")
            for image_path in images:
                _validate_image(image_path)
            entry["images"] = images
        except ValueError as error:
            entry["error"] = str(error)
        plan.append(entry)
    return plan


def _load_properties(data_file):
    data_file = Path(data_file)
    if not data_file.exists():
        return [], True
    with data_file.open("r", encoding="utf-8") as file:
        payload = json.load(file)
    if isinstance(payload, list):
        if not all(isinstance(prop, dict) for prop in payload):
            raise ValueError("قائمة properties تحتوي سجلات غير صالحة")
        return payload, False
    if isinstance(payload, dict) and isinstance(payload.get("properties"), list):
        if not all(isinstance(prop, dict) for prop in payload["properties"]):
            raise ValueError("قائمة properties تحتوي سجلات غير صالحة")
        return payload["properties"], True
    raise ValueError("ملف البيانات يجب أن يكون قائمة أو كائناً يحتوي properties")


def _next_property_number(properties):
    numbers = []
    for prop in properties:
        match = re.fullmatch(r"PROP-(\d+)", str(prop.get("id", "")))
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def _enhance_image(source, destination):
    with Image.open(source) as image:
        image_format = image.format
        image = ImageOps.exif_transpose(image)
        original_size = image.size
        image = ImageEnhance.Brightness(image).enhance(1.03)
        image = ImageEnhance.Color(image).enhance(1.06)
        image = ImageEnhance.Sharpness(image).enhance(1.08)
        if image_format == "JPEG" and image.mode != "RGB":
            image = image.convert("RGB")
        save_options = {"optimize": True}
        if image_format == "JPEG":
            save_options["quality"] = 90
        image.save(destination, format=image_format, **save_options)
        if image.size != original_size:
            raise ValueError(f"تغيرت أبعاد النسخة المحسنة للصورة {source.name}")


def apply_import(plan, data_file, images_dir, enhance=False):
    """Write all valid planned properties as hidden drafts; refuse partial plans."""
    errors = [entry for entry in plan if entry["error"]]
    if errors:
        raise ValueError("صحح المجلدات ذات الأخطاء في المعاينة قبل تطبيق أي استيراد")
    if not plan:
        raise ValueError("لا توجد مجلدات عقارات صالحة للاستيراد")

    properties, wrapped = _load_properties(data_file)
    next_number = _next_property_number(properties)
    data_file = Path(data_file)
    images_dir = Path(images_dir)
    created_dirs = []
    temp_data_path = None
    imported = []

    try:
        for offset, entry in enumerate(plan):
            prop_id = f"PROP-{next_number + offset:010d}"
            property_dir = images_dir / prop_id
            if property_dir.exists():
                raise FileExistsError(f"مجلد الصور موجود مسبقاً: {property_dir}")
            property_dir.mkdir(parents=True)
            created_dirs.append(property_dir)

            original_urls = []
            display_urls = []
            for index, source_image in enumerate(entry["images"], start=1):
                filename = f"{index:02d}{source_image.suffix.lower()}"
                original_dir = property_dir / "original"
                original_dir.mkdir(exist_ok=True)
                original_path = original_dir / filename
                shutil.copy2(source_image, original_path)
                original_url = f"images/properties/{prop_id}/original/{filename}"
                original_urls.append(original_url)

                if enhance:
                    display_dir = property_dir / "display"
                    display_dir.mkdir(exist_ok=True)
                    display_path = display_dir / filename
                    _enhance_image(original_path, display_path)
                    display_urls.append(f"images/properties/{prop_id}/display/{filename}")
                else:
                    display_urls.append(original_url)

            property_data = dict(entry["property"])
            property_data.update({
                "id": prop_id,
                "status": "draft",
                "photo_urls": display_urls,
                "original_photo_urls": original_urls,
                "features": {},
                "is_vip": False,
                "created_at": datetime.now().isoformat(),
            })
            properties.append(property_data)
            imported.append(property_data)

        payload = {"properties": properties} if wrapped else properties
        data_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=data_file.parent, delete=False
        ) as temp_file:
            temp_data_path = Path(temp_file.name)
            json.dump(payload, temp_file, ensure_ascii=False, indent=2)
            temp_file.write("\n")
        temp_data_path.replace(data_file)
        temp_data_path = None
    except Exception:
        if temp_data_path and temp_data_path.exists():
            temp_data_path.unlink()
        for created_dir in created_dirs:
            shutil.rmtree(created_dir, ignore_errors=True)
        raise

    return imported


def _print_preview(plan):
    for entry in plan:
        if entry["error"]:
            print(f"[تخطي] {entry['folder']}: {entry['error']}")
        else:
            prop = entry["property"]
            price = prop["price_text"] or f"{prop['price']:,} ريال"
            print(
                f"[مسودة] {entry['folder']}: {prop['title']}، "
                f"{prop['area']:,} م²، {price}، {len(entry['images'])} صورة"
            )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_SOURCE, help="جذر مجلدات العقارات")
    parser.add_argument("--data-file", type=Path, default=Path("data/properties.json"))
    parser.add_argument("--apply", action="store_true", help="تأكيد حفظ العقارات كمسودات مخفية")
    parser.add_argument("--enhance", action="store_true", help="إنشاء نسخ عرض محسنة بـ Pillow مع إبقاء الأصل")
    args = parser.parse_args(argv)

    try:
        plan = build_import_plan(args.root)
        _print_preview(plan)
        if not args.apply:
            print("معاينة فقط؛ لم تُكتب بيانات أو صور. أعد التشغيل مع --apply للحفظ كمسودات.")
            return 0
        imported = apply_import(
            plan, args.data_file, Path("images/properties"), enhance=args.enhance
        )
        print(f"تم حفظ {len(imported)} عرض كمسودات محلية؛ لم يتم نشر أي عرض.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"خطأ: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
