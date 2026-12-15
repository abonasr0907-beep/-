"""Import approved WhatsApp property offers into the static site's central data."""

import argparse
import json
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path


ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
LOCATIONS = (
    "الرحمانية",
    "الدلم",
    "الخرج",
    "الخريج",
    "الهياثم",
    "العفجة",
    "الشديدة",
    "الضبيعة",
)
MAX_IMAGES_PER_OFFER = 9
TYPE_LABELS = {"land": "أرض سكنية", "resthouse": "استراحة", "farm": "مزرعة"}
DEFAULT_SOURCE = Path(r"C:\Users\user\OneDrive\Desktop\محتوي الموقع")


def normalize(text):
    text = str(text or "").translate(ARABIC_DIGITS)
    text = re.sub(r"[\u200e\u200f\ufeff]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def parse_timestamp(line):
    clean = re.sub(r"[\u200e\u200f\ufeff\xa0]", "", line)
    match = re.search(r"\[(\d{1,2}/\d{1,2}/\d{4})،\s*(\d{1,2}:\d{2}:\d{2})", clean)
    if not match:
        return None
    try:
        return datetime.strptime(
            f"{match.group(1)} {match.group(2)}",
            "%d/%m/%Y %H:%M:%S",
        )
    except ValueError:
        return None


def parse_offer_text(line):
    match = re.search(r"\]\s*[^:]*:\s*(.*)$", line)
    if not match:
        return ""
    text = re.sub(r"<المُرفق:[^>]*>", "", match.group(1))
    return normalize(text)


def parse_type(text):
    lowered = text.casefold()
    if any(word in lowered for word in ("استراحة", "استراحه", "شاليه", "فيلا", "جلسة", "علية", "مجهزة")):
        return "resthouse"
    if any(word in lowered for word in ("مزرعة", "نخيل", "بستان", "زراعية", "أشجار")):
        return "farm"
    if any(word in lowered for word in ("أرض", "ارض", "قطعة", "شارع", "متر مربع", "مستوية")):
        return "land"
    return None


def parse_area(text):
    match = re.search(
        r"مساح(?:تها|تة|ته)?\s*[:\-]?\s*(\d[\d,]*)\s*(الف|ألف|الاف|آلاف)?",
        text,
    )
    if not match:
        match = re.search(r"(\d+)\s*(الف|ألف|الاف|آلاف)\s*(?:متر|م)?", text)
    if match:
        number = int(match.group(1).replace(",", ""))
        return number * 1000 if match.group(2) and number < 1000 else number
    area_text = re.sub(r"شارع\s*\d+\s*(?:متر|م²|م2|م)?", "", text)
    area_text = re.sub(r"\d[\d,]*\s*متر\s*قائم", "", area_text)
    match = re.search(r"(\d[\d,]*)\s*(?:متر مربع|م2|م²|متر|م)(?!\s*قائم)", area_text)
    if match:
        return int(match.group(1).replace(",", ""))
    return None


def parse_street(text):
    match = re.search(r"شارع(?:ين)?\s*(\d+)", text)
    if match:
        return int(match.group(1))
    return None


def parse_location(text):
    for location in LOCATIONS:
        if location in text:
            return location
    return None


def parse_price(text):
    normalized = normalize(text)
    million = re.search(r"(\d+(?:[\.,]\d+)?)\s*مليون", normalized)
    if million:
        try:
            amount = int(float(million.group(1).replace(",", ".")) * 1_000_000)
        except ValueError:
            amount = 0
        remainder = re.search(r"مليون\s*(?:و\s*)?(\d+)", normalized)
        if remainder:
            amount += int(remainder.group(1)) * 1000
        return (amount, None) if amount else (None, "على السوم")
    million_remainder = re.search(r"مليون\s*و\s*(\d+)", normalized)
    if million_remainder:
        return 1_000_000 + int(million_remainder.group(1)) * 1000, None
    amount_match = re.search(r"عليها\s+ال\s*(\d[\d,]*)", normalized)
    if amount_match:
        amount = int(amount_match.group(1).replace(",", ""))
        return (amount * 1000 if amount < 1000 else amount), None
    amount_match = re.search(
        r"(?:السوم|الحد|يمكن|سعر|بـ)\s*(\d[\d,]*)(?:\s*(ألف|الف|آلاف|الاف))?",
        normalized,
    )
    if amount_match:
        amount = int(amount_match.group(1).replace(",", ""))
        if amount_match.group(2) or amount < 1000:
            amount *= 1000
        return (amount, None) if amount else (None, "على السوم")
    return None, "على السوم"


def photo_timestamp(path):
    match = re.search(r"(\d{4}-\d{2}-\d{2})-(\d{2}-\d{2}-\d{2})", path.name)
    if not match:
        return None
    try:
        return datetime.strptime(
            f"{match.group(1)} {match.group(2).replace('-', ':')}",
            "%Y-%m-%d %H:%M:%S",
        )
    except ValueError:
        return None


def load_offer_lines(chat_file):
    source = chat_file.parent
    media_by_name = {
        path.name: path
        for path in source.iterdir()
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    }
    messages = []
    for line in chat_file.read_text(encoding="utf-8-sig").splitlines():
        timestamp = parse_timestamp(line)
        if not timestamp:
            continue
        text = parse_offer_text(line)
        attachments = re.findall(r"<المُرفق:\s*([^>]+)>", line)
        messages.append({
            "timestamp": timestamp,
            "text": text,
            "images": [
                media_by_name[name.strip()]
                for name in attachments
                if name.strip() in media_by_name
            ],
        })

    offers = []
    for index, message in enumerate(messages):
        prop_type = parse_type(message["text"])
        if not prop_type:
            continue
        end = next(
            (later for later in range(index + 1, len(messages))
             if parse_type(messages[later]["text"])),
            len(messages),
        )
        attached = [
            path
            for followup in messages[index:end]
            for path in followup["images"]
        ]
        area = parse_area(message["text"])
        dedupe_key = (
            area,
            re.sub(r"\s+", " ", message["text"].casefold()).strip(),
        )
        offers.append({
            "timestamp": message["timestamp"],
            "text": message["text"],
            "type": prop_type,
            "area": area,
            "images": list(dict.fromkeys(attached))[:MAX_IMAGES_PER_OFFER],
            "dedupe_key": dedupe_key,
        })
    return offers


def next_property_id(properties):
    numbers = []
    for prop in properties:
        match = re.fullmatch(r"PROP-(\d+)", str(prop.get("id", "")))
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


def build_plan(source, chat_file, existing_properties):
    offers = load_offer_lines(chat_file)
    plan = []
    seen_offers = set()
    for offer in offers:
        if offer["dedupe_key"] in seen_offers:
            continue
        seen_offers.add(offer["dedupe_key"])
        area = offer["area"]
        street = parse_street(offer["text"])
        location = parse_location(offer["text"])
        price, price_text = parse_price(offer["text"])
        prop_type = offer["type"]

        unique_matched = offer["images"]
        errors = []
        if not unique_matched:
            errors.append("لا توجد صور مرتبطة")

        title = f"{TYPE_LABELS[prop_type]} في {location}" if location else TYPE_LABELS[prop_type]
        property_data = {
            "type": prop_type,
            "title": title,
            "location": location,
            "area": area,
            "size_sqm": area,
            "street_width_m": street,
            "streets": "3" if re.search(r"ثلاث شوارع|3\s*شوارع", offer["text"]) else (
                "2" if "شارعين" in offer["text"] else None
            ),
            "price": price,
            "price_on_request": price_text == "على السوم",
            "price_text": price_text,
            "description": offer["text"],
            "details": offer["text"],
            "images": unique_matched,
            "photo_urls": [],
            "status": "active",
            "features": {},
            "is_vip": "vip" in offer["text"].casefold(),
            "date_added": offer["timestamp"].isoformat(),
            "created_at": offer["timestamp"].isoformat(),
        }

        plan.append({
            "property": property_data,
            "images": unique_matched,
            "error": "; ".join(errors) if errors else None,
            "timestamp": offer["timestamp"].isoformat(),
            "dedupe_key": offer["dedupe_key"],
        })
    return plan


def apply_plan(plan, repo, data_file, uncertain_file):
    properties = []
    if data_file.exists():
        payload = json.loads(data_file.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            properties = payload.get("properties", [])
        elif isinstance(payload, list):
            properties = payload

    next_id = next_property_id(properties)
    uncertain = []
    imported = []
    copied_files = []
    existing_by_key = {}
    for prop in properties:
        description = normalize(prop.get("description") or prop.get("details"))
        area = prop.get("area") or prop.get("size_sqm")
        if description and area:
            existing_by_key[(int(area), description.casefold())] = prop
    used_ids = {prop.get("id") for prop in properties}

    for entry in plan:
        prop = dict(entry["property"])
        if not entry["images"]:
            uncertain.append({
                "timestamp": entry["timestamp"],
                "details": prop["details"],
                "reason": "لا توجد صور قريبة مرتبطة بهذا العرض",
            })
            continue

        key = entry["dedupe_key"]
        existing = existing_by_key.get(key)
        if existing:
            prop_id = existing["id"]
        else:
            prop_id = f"PROP-{next_id:010d}"
            while prop_id in used_ids:
                next_id += 1
                prop_id = f"PROP-{next_id:010d}"
            next_id += 1
            used_ids.add(prop_id)

        prop_type = prop["type"]
        folder_name = "lands" if prop_type == "land" else "farms" if prop_type == "farm" else "resthouses"
        image_dir = repo / "images" / folder_name / prop_id
        image_dir.mkdir(parents=True, exist_ok=True)
        photo_urls = []

        for index, source_image in enumerate(entry["images"], start=1):
            destination = image_dir / f"{index:02d}{source_image.suffix.lower()}"
            shutil.copy2(source_image, destination)
            copied_files.append(destination)
            photo_urls.append(
                f"images/{folder_name}/{prop_id}/{destination.name}"
            )

        prop["id"] = prop_id
        prop["photo_urls"] = photo_urls
        prop["status"] = "active"
        prop.pop("images", None)
        if existing:
            existing.update(prop)
        else:
            properties.append(prop)
            existing_by_key[key] = prop
        imported.append(prop)

    for prop in properties:
        if not prop.get("photo_urls"):
            raise ValueError(f"رفض الحفظ: العرض {prop.get('id')} بلا صورة")

    data_file.parent.mkdir(parents=True, exist_ok=True)
    temp_data_path = None
    temp_uncertain_path = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=data_file.parent, delete=False
        ) as temp_file:
            temp_data_path = Path(temp_file.name)
            json.dump({"properties": properties}, temp_file, ensure_ascii=False, indent=2)
            temp_file.write("\n")
        uncertain_file.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=uncertain_file.parent, delete=False
        ) as temp_file:
            temp_uncertain_path = Path(temp_file.name)
            json.dump(uncertain, temp_file, ensure_ascii=False, indent=2)
            temp_file.write("\n")
        temp_data_path.replace(data_file)
        temp_data_path = None
        temp_uncertain_path.replace(uncertain_file)
        temp_uncertain_path = None
    except Exception:
        for path in (temp_data_path, temp_uncertain_path):
            if path and path.exists():
                path.unlink()
        for path in copied_files:
            if path.exists():
                path.unlink()
        raise
    return imported, uncertain


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_SOURCE,
    )
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    repo = Path(__file__).resolve().parents[1]
    chat_file = args.source / "_chat.txt"
    if not chat_file.exists():
        chat_file = args.source / "_chat"
    if not chat_file.exists():
        raise SystemExit(f"Chat export not found: {chat_file}")

    data_file = repo / "data" / "properties.json"
    existing_properties = []
    if data_file.exists():
        payload = json.loads(data_file.read_text(encoding="utf-8"))
        existing_properties = payload.get("properties", []) if isinstance(payload, dict) else payload

    plan = build_plan(args.source, chat_file, existing_properties)
    for index, entry in enumerate(plan, start=1):
        prop = entry["property"]
        price = prop["price_text"] or (f"{prop['price']:,} ريال" if prop["price"] else "غير مذكور")
        state = "خطأ" if entry["error"] else "جاهز"
        print(
            f"{index}. {TYPE_LABELS[prop['type']]} | "
            f"{prop['area'] or 'غير واضح'} م² | "
            f"{prop['street_width_m'] or 'غير مذكور'} م | "
            f"{price} | {len(entry['images'])} صور | {state}"
        )
        if entry["error"]:
            print(f"   {entry['error']}")

    if not args.apply:
        print("معاينة فقط. لم تُكتب بيانات أو صور.")
        return

    imported, uncertain = apply_plan(
        plan,
        repo,
        data_file,
        repo / "uncertain-offers.json",
    )
    counts = {property_type: 0 for property_type in TYPE_LABELS}
    image_count = 0
    for prop in imported:
        counts[prop["type"]] += 1
        image_count += len(prop["photo_urls"])
    print(
        f"land: {counts['land']}; chalet/resthouse: {counts['resthouse']}; "
        f"farm: {counts['farm']}; images: {image_count}"
    )


if __name__ == "__main__":
    main()
