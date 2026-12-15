import json

from utils.import_whatsapp_offers import apply_plan, build_plan


def _chat_line(time, text, filename=None):
    attachment = f" <المُرفق: {filename}>" if filename else ""
    return f"[15/12/2026، {time} ص] مكتب افاق الانجاز: {text}{attachment}"


def test_images_are_bound_until_next_offer_and_capped_at_nine(tmp_path):
    image_names = [
        f"{index:08d}-PHOTO-2026-12-15-10-00-{index:02d}.jpg"
        for index in range(1, 13)
    ]
    for name in image_names:
        (tmp_path / name).write_bytes(b"image")

    lines = [_chat_line("10:00:00", "استراحة 5الف مجهزة على السوم", image_names[0])]
    lines.extend(_chat_line(f"10:00:{index:02d}", "", image_names[index]) for index in range(1, 10))
    lines.append(_chat_line("10:00:20", "أرض 5000متر شارع 15", image_names[10]))
    lines.append(_chat_line("10:00:21", "", image_names[11]))
    chat_file = tmp_path / "_chat.txt"
    chat_file.write_text("\n".join(lines), encoding="utf-8")

    plan = build_plan(tmp_path, chat_file, [])

    assert len(plan) == 2
    assert len(plan[0]["images"]) == 9
    assert len(plan[1]["images"]) == 2
    assert [path.name for path in plan[1]["images"]] == image_names[10:12]


def test_import_migrates_all_photo_backed_offers_and_leaves_no_image_offers_uncertain(tmp_path):
    first_image = tmp_path / "00000001-PHOTO-2026-12-15-10-00-00.jpg"
    first_image.write_bytes(b"first")
    chat_file = tmp_path / "_chat.txt"
    chat_file.write_text(
        _chat_line("10:00:00", "استراحة 5000متر على السوم", first_image.name)
        + "\n"
        + _chat_line("10:01:00", "أرض 5000متر شارع 15"),
        encoding="utf-8",
    )
    repo = tmp_path / "repo"
    data_file = repo / "data" / "properties.json"
    data_file.parent.mkdir(parents=True)
    data_file.write_text(
        json.dumps({
            "properties": [{
                "id": "PROP-0000000001",
                "type": "resthouse",
                "area": 5000,
                "description": "استراحة 5000متر على السوم",
                "photo_urls": ["old/image.jpg"],
            }]
        }),
        encoding="utf-8",
    )
    uncertain_file = repo / "uncertain-offers.json"
    plan = build_plan(tmp_path, chat_file, [])

    imported, uncertain = apply_plan(plan, repo, data_file, uncertain_file)

    assert len(imported) == 1
    assert len(imported[0]["photo_urls"]) == 1
    assert len(uncertain) == 1
    saved = json.loads(data_file.read_text(encoding="utf-8"))["properties"]
    assert len(saved) == 1
    assert saved[0]["status"] == "active"
    assert saved[0]["photo_urls"] != ["old/image.jpg"]
    assert json.loads(uncertain_file.read_text(encoding="utf-8")) == uncertain

