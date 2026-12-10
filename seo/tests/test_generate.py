
import json
from pathlib import Path
import pytest
from seo.config import (
    FEATURES,
    STORE_ORDER,
)
from seo.generate import (
    fmt,
    number,
    safe_url,
    is_official_product_url,
    is_nationwide,
    is_standard_serving,
    normalize_product,
    matches_feature,
    protein_cost,
    select_products,
    load_data,
    generate,
    render_sitemap,
)
def fixture_product(**overrides):
    product = {
        "name": "テスト用アイス",
        "cat": "sweets",
        "p": 2,
        "f": 3,
        "c": 25,
        "kcal": 135,
        "price": 150,
        "region": None,
        "per": None,
        "url": (
            "https://www.sej.co.jp/"
            "products/test"
        ),
    }
    product.update(overrides)
    return product
def normalized(**overrides):
    return normalize_product(
        fixture_product(**overrides),
        "seven",
    )
def test_number_valid():
    assert number(3) == 3
    assert number("3.5") == 3.5
    assert number(0) == 0
@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        " ",
        True,
        False,
        -1,
        float("nan"),
        float("inf"),
        "invalid",
    ],
)
def test_number_invalid(value):
    assert number(value) is None
def test_fmt():
    assert fmt(3) == "3"
    assert fmt(3.5) == "3.5"
    assert fmt(None) == "不明"
def test_safe_url():
    assert safe_url(
        "https://www.sej.co.jp/"
    )
    assert not safe_url(
        "javascript:alert(1)"
    )
    assert not safe_url(
        "http://www.sej.co.jp/"
    )
    assert not safe_url(
        "https://user:pass@www.sej.co.jp/"
    )
def test_official_domain():
    assert is_official_product_url(
        "https://www.sej.co.jp/products/",
        "seven",
    )
    assert not is_official_product_url(
        "https://sej.co.jp.example.com/",
        "seven",
    )
    assert not is_official_product_url(
        "https://example.com/",
        "seven",
    )
def test_nationwide():
    assert is_nationwide(
        {"region": None}
    )
    assert is_nationwide(
        {"region": "全国"}
    )
    assert not is_nationwide(
        {"region": "東京都"}
    )
def test_serving_unit():
    assert is_standard_serving(
        {"per": None}
    )
    assert is_standard_serving(
        {"per": "1包装当たり"}
    )
    assert not is_standard_serving(
        {"per": "100g当たり"}
    )
def test_missing_fat():
    assert normalized(
        f=None
    ) is None
def test_missing_price():
    assert normalized(
        price=None
    ) is None
def test_zero_price():
    assert normalized(
        price=0
    ) is None
def test_region_exclusion():
    assert normalized(
        region="北海道"
    ) is None
def test_bulk_exclusion():
    assert normalized(
        name="大容量ファミリーパック"
    ) is None
def test_low_fat_sweets():
    assert matches_feature(
        normalized(f=15),
        "low_fat_sweets",
    )
    assert not matches_feature(
        normalized(f=15.1),
        "low_fat_sweets",
    )
def test_low_fat_ice():
    assert matches_feature(
        normalized(
            name="テスト用アイス",
            f=5,
        ),
        "low_fat_ice",
    )
    assert not matches_feature(
        normalized(
            name="テスト用アイス",
            f=5.1,
        ),
        "low_fat_ice",
    )
    assert not matches_feature(
        normalized(
            name="アイスコーヒー",
        ),
        "low_fat_ice",
    )
def test_high_protein():
    assert matches_feature(
        normalized(p=20),
        "high_protein",
    )
    assert not matches_feature(
        normalized(p=19.9),
        "high_protein",
    )
def test_protein_cost():
    product = normalized(
        p=20,
        price=200,
    )
    assert protein_cost(
        product
    ) == 10
def test_store_food():
    assert matches_feature(
        normalized(
            cat="side",
            p=10,
            f=15,
        ),
        "store_food",
    )
    assert not matches_feature(
        normalized(
            cat="sweets",
            p=10,
            f=15,
        ),
        "store_food",
    )
def test_sort_and_deduplicate():
    feature = next(
        item
        for item in FEATURES
        if item["slug"] ==
        "low-fat-sweets"
    )
    products = {
        "seven": [
            normalized(
                name="商品A",
                f=5,
            ),
            normalized(
                name="商品B",
                f=2,
            ),
            normalized(
                name="商品B",
                f=2,
            ),
        ]
    }
    selected = select_products(
        products,
        feature,
    )
    assert [
        item["name"]
        for item in selected["seven"]
    ] == [
        "商品B",
        "商品A",
    ]
def test_sitemap():
    xml = render_sitemap(
        {"high-protein"}
    )
    assert (
        "/guide/high-protein/"
        in xml
    )
    assert (
        "/guide/low-fat-sweets/"
        not in xml
    )
def write_fixture_data(
    tmp_path,
    sample=False,
):
    urls = {
        "seven": (
            "https://www.sej.co.jp/test"
        ),
        "lawson": (
            "https://www.lawson.co.jp/test"
        ),
        "famima": (
            "https://www.family.co.jp/test"
        ),
    }
    data = {
        "updated": (
            "2026-12-07T03:17:00+09:00"
        ),
        "sample": sample,
        "stores": {},
    }
    for store in STORE_ORDER:
        data["stores"][store] = [
            fixture_product(
                name=f"{store} テスト用アイスA",
                url=urls[store],
            ),
            fixture_product(
                name=f"{store} テスト用アイスB",
                url=urls[store],
                f=4,
            ),
            fixture_product(
                name=f"{store} テスト用おかず",
                cat="side",
                p=30,
                f=10,
                url=urls[store],
            ),
        ]
    path = tmp_path / "products.json"
    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return path
def test_reject_sample(tmp_path):
    data_path = write_fixture_data(
        tmp_path,
        sample=True,
    )
    with pytest.raises(ValueError):
        load_data(data_path)
def test_generate_pages(tmp_path):
    data_path = write_fixture_data(
        tmp_path
    )
    output_root = tmp_path / "public"
    generate(
        root=output_root,
        data_path=data_path,
    )
    index = (
        output_root
        / "guide"
        / "index.html"
    )
    assert index.exists()
    sweets = (
        output_root
        / "guide"
        / "low-fat-sweets"
        / "index.html"
    )
    assert sweets.exists()
    content = sweets.read_text(
        encoding="utf-8"
    )
    assert "低脂質スイーツ" in content
    assert "テスト用アイス" in content
    assert "index,follow" in content
    assert 'lang="ja"' in content
    assert (
        output_root / "sitemap.xml"
    ).exists()
def test_generation_is_deterministic(
    tmp_path,
):
    data_path = write_fixture_data(
        tmp_path
    )
    output_root = tmp_path / "public"
    first = generate(
        root=output_root,
        data_path=data_path,
    )
    second = generate(
        root=output_root,
        data_path=data_path,
    )
    assert first == second
    generate(
        root=output_root,
        data_path=data_path,
        check=True,
    )
def test_html_escaping(tmp_path):
    data_path = write_fixture_data(
        tmp_path
    )
    source = json.loads(
        data_path.read_text(
            encoding="utf-8"
        )
    )
    source["stores"]["seven"][0][
        "name"
    ] = '<script>alert("test")</script>'
    data_path.write_text(
        json.dumps(
            source,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    output_root = tmp_path / "public"
    generate(
        root=output_root,
        data_path=data_path,
    )
    document = (
        output_root
        / "guide"
        / "low-fat-sweets"
        / "index.html"
    ).read_text(
        encoding="utf-8"
    )
    assert (
        '<script>alert("test")</script>'
        not in document
    )
    assert "&lt;script&gt;" in document



# ---- ここから追加テスト（実データ・安全性・GA4） ----
import re
from seo.config import GA_MEASUREMENT_ID
from seo.generate import ROOT, DATA_PATH, build, is_bulk, is_ice


def test_store_area_nationwide():
    # セブン: 沖縄だけ無い10地域は「ほぼ全国」、2地域以上欠けると対象外
    ten = "北海道、東北、関東、甲信越、北陸、東海、近畿、中国、四国、九州"
    assert is_nationwide({"region": ten}, "seven")
    assert not is_nationwide({"region": "東北、関東、甲信越、北陸、東海、近畿、中国、四国、九州"}, "seven")
    # ファミマ独自の区分（関西・中国・四国）
    assert is_nationwide({"region": "北海道、東北、関東、東海、北陸、関西、中国・四国、九州"}, "famima")
    assert not is_nationwide({"region": "関東"}, "famima")


def test_missing_values_are_not_zero():
    for key in ("p", "f", "c", "kcal"):
        assert normalized(**{key: None}) is None
        assert normalized(**{key: ""}) is None
    assert normalized(p=0) is not None  # 0g はちゃんと0gとして扱う


def test_per_100g_excluded():
    assert normalized(per="100g当たり") is None
    assert normalized(per="1枚当たり") is None
    assert normalized(per="1包装当たり") is not None


def test_bulk_matches_app_rules():
    assert is_bulk({"name": "ミックスナッツ 徳用", "cat": "snack", "url": ""})
    assert is_bulk({"name": "半熟ゆでたまご 2個入", "cat": "pro", "url": "https://www.sej.co.jp/x"})
    assert not is_bulk({"name": "半熟ゆでたまご 2個入", "cat": "pro", "url": "https://www.lawson.co.jp/x"})
    assert is_bulk({"name": "ロースハム 160g", "cat": "side", "url": ""})
    assert not is_bulk({"name": "大盛ごはん 300g", "cat": "carb", "url": ""})


def test_noindex_page_not_in_sitemap(tmp_path):
    # アイスが2品しかない → low-fat-ice は noindex で、サイトマップ・一覧に載らない
    data_path = write_fixture_data(tmp_path)
    source = json.loads(data_path.read_text(encoding="utf-8"))
    for store in STORE_ORDER:
        source["stores"][store][0]["name"] = f"{store} テスト用ケーキ"
        source["stores"][store][1]["name"] = f"{store} テスト用プリン"
    source["stores"]["seven"][0]["name"] = "テスト用アイスA"
    source["stores"]["seven"][1]["name"] = "テスト用アイスB"
    data_path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    root = tmp_path / "public"
    generate(root=root, data_path=data_path)
    ice = (root / "guide" / "low-fat-ice" / "index.html").read_text(encoding="utf-8")
    assert "noindex,follow" in ice
    sitemap = (root / "sitemap.xml").read_text(encoding="utf-8")
    assert "/guide/low-fat-ice/" not in sitemap
    assert "/guide/low-fat-ice/" not in (root / "guide" / "index.html").read_text(encoding="utf-8")


@pytest.mark.parametrize("broken", [
    {"sample": False, "stores": {}},
    {"updated": "2026-12-07T03:17:00+09:00", "sample": False, "stores": {"seven": [], "lawson": [], "famima": []}},
    "not a dict",
])
def test_broken_data_does_not_overwrite(tmp_path, broken):
    good = write_fixture_data(tmp_path)
    root = tmp_path / "public"
    generate(root=root, data_path=good)
    before = {p: p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
    with pytest.raises((ValueError, KeyError, TypeError)):
        generate(root=root, data_path=bad)
    after = {p: p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}
    assert before == after


def test_invalid_json_does_not_overwrite(tmp_path):
    good = write_fixture_data(tmp_path)
    root = tmp_path / "public"
    generate(root=root, data_path=good)
    before = {p: p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}
    bad = tmp_path / "bad.json"
    bad.write_text("{broken", encoding="utf-8")
    with pytest.raises(json.JSONDecodeError):
        generate(root=root, data_path=bad)
    after = {p: p.read_text(encoding="utf-8") for p in root.rglob("*") if p.is_file()}
    assert before == after


def test_official_links_three_stores():
    assert is_official_product_url("https://www.sej.co.jp/products/a/item/1/", "seven")
    assert is_official_product_url("https://www.lawson.co.jp/recommend/original/detail/1_1996.html", "lawson")
    assert is_official_product_url("https://www.family.co.jp/goods/1.html", "famima")
    assert not is_official_product_url("https://www.lawson.co.jp/x", "seven")
    assert not is_official_product_url("https://www.family.co.jp.evil.example/x", "famima")


# ---- 実データ（data/products.json）での確認 ----
real = pytest.mark.skipif(not DATA_PATH.exists(), reason="実データがありません")


@real
def test_real_data_classification():
    output, updated, products, selected, available = build(ROOT, DATA_PATH)
    feats = {f["slug"]: f for f in FEATURES}
    for slug, by_store in selected.items():
        kind = feats[slug]["kind"]
        for store, items in by_store.items():
            assert len(items) <= 12
            for item in items:
                assert item["store"] == store
                assert is_official_product_url(item["url"], store)
                assert matches_feature(item, kind)
                if kind == "low_fat_ice":
                    assert is_ice(item) and "コーヒー" not in item["name"]
                if kind in ("low_fat_sweets", "low_fat_ice"):
                    assert item["cat"] == "sweets"
    # 掲載品はすべて全国（または1地域除く）・1包装当たり・価格あり
    for store, items in products.items():
        for item in items:
            assert item["price"] > 0


@real
def test_real_generated_files_are_current():
    generate(check=True)


@real
def test_real_sitemap_matches_noindex():
    output, *_ , available = build(ROOT, DATA_PATH)
    sitemap = (ROOT / "sitemap.xml").read_text(encoding="utf-8")
    for f in FEATURES:
        page = (ROOT / "guide" / f["slug"] / "index.html").read_text(encoding="utf-8")
        url = f"https://konbini-pfc.github.io/guide/{f['slug']}/"
        if f["slug"] in available:
            assert "index,follow" in page and url in sitemap
        else:
            assert "noindex,follow" in page and url not in sitemap
        assert f'<link rel="canonical" href="{url}">' in page
    assert "utm_" not in sitemap


def test_ga_measurement_id():
    assert GA_MEASUREMENT_ID == "G-85JMSKT15F"
    index_html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert GA_MEASUREMENT_ID in index_html


@real
def test_ga_not_duplicated():
    for page in (ROOT / "guide").rglob("index.html"):
        text = page.read_text(encoding="utf-8")
        assert text.count("gtag('config'") == 1, page
        assert text.count("googletagmanager.com/gtag/js") == 1, page
        assert text.count("'guide_open'") == 1, page
        assert "pfcAnalyticsExcluded" in text
        assert "utm_" not in text
