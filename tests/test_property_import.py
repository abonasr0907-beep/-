import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

import main
from bot.modules.add_property import (
    UPLOADING_PHOTOS,
    get_photo_limit,
    handle_photo_upload_step,
    save_on_request_price,
)
from utils.import_desktop_properties import (
    apply_import,
    build_import_plan,
    main as run_import_cli,
    parse_folder_name,
)
from utils.price_utils import is_price_on_request, parse_price_input


def _write_image(path, color=(80, 120, 160)):
    Image.new("RGB", (12, 8), color).save(path)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("425000", 425000),
        ("٤٢٥٠٠٠", 425000),
        ("1,200,000", 1200000),
        ("650 ألف", 650000),
        ("١٫٥ مليون", 1500000),
        ("650 ألف ريال", 650000),
        ("650.5", 0),
        ("650 ألف تقريباً", 0),
    ],
)
def test_price_parser_handles_explicit_units_without_guessing(text, expected):
    assert parse_price_input(text) == expected


def test_on_request_price_is_a_distinct_choice():
    assert is_price_on_request("على-السوم")
    assert is_price_on_request(" حسب السوم ")
    assert not is_price_on_request("650 ألف")

    async def save_price():
        message = SimpleNamespace(reply_text=AsyncMock())
        update = SimpleNamespace(message=message, callback_query=None)
        context = SimpleNamespace(user_data={"property": {"type": "farm"}})
        state = await save_on_request_price(update, context)
        assert state == UPLOADING_PHOTOS
        assert context.user_data["property"]["price"] is None
        assert context.user_data["property"]["price_on_request"] is True
        assert context.user_data["property"]["price_text"] == "على السوم"
        assert "1 - 25 صورة" in message.reply_text.call_args.args[0]

    asyncio.run(save_price())


@pytest.mark.parametrize(
    ("prop_type", "limit"),
    [("land", 6), ("farm", 25), ("resthouse", 25)],
)
def test_photo_limits_vary_by_property_type(prop_type, limit):
    assert get_photo_limit(prop_type) == limit


@pytest.mark.parametrize(
    ("prop_type", "current_count", "should_add", "counter"),
    [
        ("land", 5, True, "6/6"),
        ("land", 6, False, "6 صورة"),
        ("farm", 24, True, "25/25"),
        ("resthouse", 25, False, "25 صورة"),
    ],
)
def test_photo_upload_respects_type_limit(prop_type, current_count, should_add, counter):
    async def upload():
        existing = [f"photo-{index}" for index in range(current_count)]
        message = SimpleNamespace(
            photo=[SimpleNamespace(file_id="new-photo")],
            reply_text=AsyncMock(),
        )
        update = SimpleNamespace(message=message, callback_query=None)
        context = SimpleNamespace(user_data={
            "property": {"type": prop_type, "photos": existing}
        })

        assert await handle_photo_upload_step(update, context) == UPLOADING_PHOTOS
        assert len(context.user_data["property"]["photos"]) == current_count + int(should_add)
        assert counter in message.reply_text.call_args.args[0]

    asyncio.run(upload())


@pytest.mark.parametrize(
    ("folder", "expected_type", "expected_price", "on_request"),
    [
        ("أرض__الرحمانية__٥٠٠٠م٢__شارع-١٥م__على-السوم", "land", None, True),
        ("مزرعة__الدلم__10000م2__شارع-20م__650 ألف", "farm", 650000, False),
        ("استراحة__العفجة__2500م2__شارع-15م__1.5 مليون", "resthouse", 1500000, False),
    ],
)
def test_folder_name_parser(folder, expected_type, expected_price, on_request):
    parsed = parse_folder_name(folder)
    assert parsed["type"] == expected_type
    assert parsed["price"] == expected_price
    assert parsed["price_on_request"] is on_request
    assert parsed["area"] > 0
    assert parsed["street_width_m"] > 0


@pytest.mark.parametrize(
    ("prop_type", "photo_count", "error_part"),
    [("أرض", 7, "الحد"), ("مزرعة", 26, "الحد"), ("استراحة", 26, "الحد")],
)
def test_import_plan_rejects_photo_count_over_limit(tmp_path, prop_type, photo_count, error_part):
    root = tmp_path / "source"
    folder = root / f"{prop_type}__الرحمانية__5000م2__شارع-15م__على-السوم"
    folder.mkdir(parents=True)
    for index in range(photo_count):
        _write_image(folder / f"{index:02}.jpg")

    plan = build_import_plan(root)
    assert len(plan) == 1
    assert error_part in plan[0]["error"]


def test_import_plan_reports_unparseable_and_empty_folders(tmp_path):
    root = tmp_path / "source"
    (root / "اسم غير مفهوم").mkdir(parents=True)
    (root / "أرض__الرحمانية__500م2__شارع-15م__100000").mkdir()

    plan = build_import_plan(root)
    assert len(plan) == 2
    assert any("خمسة أجزاء" in entry["error"] for entry in plan)
    assert any("لا توجد صور" in entry["error"] for entry in plan)


def test_import_plan_rejects_empty_or_invalid_image_files(tmp_path):
    root = tmp_path / "source"
    folder = root / "أرض__الرحمانية__5000م2__شارع-15م__100000"
    folder.mkdir(parents=True)
    (folder / "empty.jpg").write_bytes(b"")

    plan = build_import_plan(root)

    assert "صورة غير صالحة" in plan[0]["error"]


def test_cli_dry_run_does_not_write_property_data_or_images(tmp_path, capsys, monkeypatch):
    root = tmp_path / "source"
    folder = root / "أرض__الرحمانية__5000م2__شارع-15م__على-السوم"
    folder.mkdir(parents=True)
    _write_image(folder / "photo.jpg")
    data_file = tmp_path / "data" / "properties.json"
    images_dir = tmp_path / "images" / "properties"
    monkeypatch.chdir(tmp_path)

    result = run_import_cli([
        "--root", str(root),
        "--data-file", str(data_file),
    ])

    assert result == 0
    assert "معاينة فقط" in capsys.readouterr().out
    assert not data_file.exists()
    assert not images_dir.exists()


def test_folder_parser_rejects_unsafe_location_text():
    with pytest.raises(ValueError, match="رموزاً غير مدعومة"):
        parse_folder_name("أرض__الرحمانية <حي>__5000م2__شارع-15م__على-السوم")


def test_apply_import_saves_hidden_draft_and_preserves_original(tmp_path):
    root = tmp_path / "source"
    folder = root / "مزرعة__الدلم__10000م2__شارع-20م__650 ألف"
    folder.mkdir(parents=True)
    original = folder / "source.jpg"
    _write_image(original)
    original_bytes = original.read_bytes()
    data_file = tmp_path / "data" / "properties.json"
    data_file.parent.mkdir()
    data_file.write_text('{"properties":[]}', encoding="utf-8")
    images_dir = tmp_path / "images" / "properties"

    imported = apply_import(
        build_import_plan(root), data_file, images_dir, enhance=True
    )

    assert len(imported) == 1
    prop = imported[0]
    assert prop["status"] == "draft"
    assert prop["price"] == 650000
    assert prop["photo_urls"][0].startswith("images/properties/")
    assert prop["original_photo_urls"][0].endswith("/original/01.jpg")
    saved_data = json.loads(data_file.read_text(encoding="utf-8"))["properties"][0]
    assert saved_data["status"] == "draft"
    stored_original = images_dir / prop["id"] / "original" / "01.jpg"
    display_copy = images_dir / prop["id"] / "display" / "01.jpg"
    assert stored_original.read_bytes() == original_bytes
    assert display_copy.read_bytes() != original_bytes
    with Image.open(display_copy) as image:
        assert image.size == (12, 8)


def test_public_api_hides_drafts_but_keeps_legacy_statusless_properties(monkeypatch):
    monkeypatch.setattr(main, "load_properties", lambda: [
        {"id": "active", "status": "active"},
        {"id": "draft", "status": "draft"},
        {"id": "legacy"},
        {"id": "archived", "status": "archived"},
    ])
    visible = asyncio.run(main.get_properties_api())
    assert [prop["id"] for prop in visible] == ["active", "legacy"]

    monkeypatch.setattr(main, "get_property", lambda _property_id: {"id": "draft", "status": "draft"})
    hidden = asyncio.run(main.get_single_property_api("draft"))
    assert hidden.status_code == 404
