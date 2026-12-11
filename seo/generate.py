"""商品データ（data/products.json）からSEO特集ページ（guide/）と sitemap.xml を生成する。

使い方:  python -m seo.generate          # 生成（変更があったファイルだけ書き換える）
         python -m seo.generate --check  # 生成済みファイルが最新か確認（違えばエラー）

生成済みの HTML は直接編集しない。文章は seo/config.py、条件はこのファイルを編集する。
データが壊れているとき（空・サンプル・形式不正）は何も書き換えずに例外で止まる。
"""
from __future__ import annotations

import argparse
import html
import json
import math
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET

from seo.config import (
    BASE_URL,
    COMMON_CONDITION,
    FEATURES,
    GA_MEASUREMENT_ID,
    MAX_PRODUCTS_PER_STORE,
    MIN_PRODUCTS_PER_PAGE,
    SITE_NAME,
    STORE_ORDER,
    STORES,
)

ROOT = Path(__file__).resolve().parents[1]
DATA_PATH = ROOT / "data" / "products.json"

CAT_NAMES = {
    "carb": "ごはん・パン・麺", "side": "おかず・サラダ", "pro": "たまご・チーズ・日配",
    "snack": "ホットスナック", "sweets": "スイーツ", "drink": "ヨーグルト・飲料",
}
# 各社の地域区分。region がこの区分の「1地域を除く全部」以上なら、ほぼ全国として扱う
AREA_UNITS = {
    "seven": ("北海道", "東北", "関東", "甲信越", "北陸", "東海", "近畿", "中国", "四国", "九州", "沖縄"),
    "lawson": ("北海道", "東北", "関東", "甲信越", "北陸", "東海", "近畿", "中国", "四国", "九州", "沖縄"),
    "famima": ("北海道", "東北", "関東", "東海", "北陸", "関西", "中国・四国", "九州", "沖縄"),
}
ICE_PATTERN = re.compile(r"アイス|氷菓|シャーベット|ソルベ|ジェラート|かき氷")
EXCLUDED_ICE_PATTERN = re.compile(r"アイスコーヒー|アイスティー|アイスカフェ|アイスラテ")
# セブンの商品詳細ID 45xxxx は「セブンプレミアム アイス」カテゴリ（collect.py の 7premium/sweets_ice_cream）
SEVEN_ICE_ID = re.compile(r"/products/a/item/45\d{4}/")
OFFICIAL_DOMAINS = {"seven": ("sej.co.jp",), "lawson": ("lawson.co.jp",), "famima": ("family.co.jp",)}


def esc(value):
    return html.escape(str(value), quote=True)


def number(value):
    """数値に直せないもの・負の数・NaN・真偽値は None（0g とはみなさない）。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(result) or result < 0:
        return None
    return result


def fmt(value):
    value = number(value)
    if value is None:
        return "不明"
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def safe_url(value):
    if not isinstance(value, str) or any(ch.isspace() for ch in value):
        return ""
    try:
        parsed = urlsplit(value)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return ""
    if parsed.username or parsed.password:
        return ""
    return value


def is_official_product_url(url, store):
    url = safe_url(url)
    if not url:
        return False
    host = urlsplit(url).hostname or ""
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS.get(store, ()))


def nfkc(text):
    import unicodedata
    return unicodedata.normalize("NFKC", str(text or ""))


def is_nationwide(product, store=None):
    """region が None（全国扱い）・「全国」、またはその店の地域区分のうち欠けているのが1つ以下。"""
    region = product.get("region")
    if region is None:
        return True
    if not isinstance(region, str):
        return False
    region = region.strip()
    if "全国" in region:
        return True
    units = AREA_UNITS.get(store)
    if not units:
        return False
    parts = set(re.split(r"[、,]", region))
    missing = [u for u in units if u not in parts]
    return len(missing) <= 1


def is_standard_serving(product):
    """1包装（1個・1食など）当たりの表示だけを比較対象にする。100g当たりなどは除外。"""
    per = product.get("per")
    if per is None:
        return True
    if not isinstance(per, str):
        return False
    per = per.strip()
    return per == "" or bool(re.match(r"1(包装|食|パック|カップ|個|本)", per))


def is_bulk(product):
    """index.html の isBulk() と同じ条件（大容量品・まとめ売り・セブンの複数個入りなど）。"""
    n = nfkc(product.get("name"))
    url = str(product.get("url") or "")
    if re.search(r"徳用|ファミリー|大容量|業務用|BOX|ボックス|大袋|詰め合わせ|マルチパック", n, re.I):
        return True
    if re.search(r"\d\s*斤|[×x]\s*\d", n, re.I):
        return True
    m = re.search(r"(\d+)\s*(個|本|枚|パック)入", n)
    if "sej.co.jp" in url and m and int(m.group(1)) >= 2:
        return True
    m = re.search(r"(\d+)\s*枚(入|スライス)?", n)
    if m and int(m.group(1)) >= 3:
        return True
    m = re.search(r"(\d+)\s*個(入り?)?", n)
    if m and int(m.group(1)) >= 6:
        return True
    m = re.search(r"(\d+)\s*本入", n)
    if m and int(m.group(1)) >= 5:
        return True
    m = re.search(r"(\d+)\s*g(?![a-z])", n, re.I)
    if m and int(m.group(1)) >= 150 and product.get("cat") != "carb":
        return True
    m = re.search(r"(\d+)\s*ml", n, re.I)
    if m and int(m.group(1)) >= 700:
        return True
    return False


def normalize_product(product, store):
    """掲載できる商品だけを共通の形にする。条件に合わなければ None。"""
    if not isinstance(product, dict):
        return None
    name = product.get("name")
    if not isinstance(name, str) or not name.strip():
        return None
    if not is_nationwide(product, store) or not is_standard_serving(product) or is_bulk(product):
        return None
    values = {key: number(product.get(key)) for key in ("p", "f", "c", "kcal", "price")}
    if any(value is None for value in values.values()):
        return None
    if values["price"] <= 0 or not values["price"].is_integer():
        return None
    url = safe_url(product.get("url"))
    if not is_official_product_url(url, store):
        return None
    return {
        "store": store,
        "name": re.sub(r"[\s　]+", " ", name).strip(),
        "cat": str(product.get("cat", "")),
        "url": url,
        **values,
    }


def protein_cost(product):
    return product["p"] / product["price"] * 100


def is_ice(product):
    if product["cat"] != "sweets":
        return False
    name = product["name"]
    if EXCLUDED_ICE_PATTERN.search(name):
        return False
    if product["store"] == "seven" and SEVEN_ICE_ID.search(product["url"]):
        return True
    return bool(ICE_PATTERN.search(name))


def matches_feature(product, kind):
    if kind == "low_fat_sweets":
        return product["cat"] == "sweets" and product["f"] <= 15
    if kind == "low_fat_ice":
        return is_ice(product) and product["f"] <= 5
    if kind == "high_protein":
        return product["p"] >= 20
    if kind == "protein_cost":
        return product["p"] >= 10
    if kind == "store_food":
        return product["cat"] in {"carb", "side", "pro", "snack"} and product["p"] >= 10 and product["f"] <= 15
    return False


def product_sort_key(product, kind):
    if kind in {"low_fat_sweets", "low_fat_ice"}:
        return (product["f"], product["price"], product["name"])
    if kind == "protein_cost":
        return (-protein_cost(product), product["price"], product["name"])
    return (-product["p"], product["f"], product["price"], product["name"])


def select_products(products, feature):
    result = {}
    for store in feature["stores"]:
        candidates = [item for item in products.get(store, []) if matches_feature(item, feature["kind"])]
        candidates.sort(key=lambda item: product_sort_key(item, feature["kind"]))
        unique, seen = [], set()
        for item in candidates:
            key = (item["store"], item["name"])
            if key in seen:
                continue
            seen.add(key)
            unique.append(item)
        result[store] = unique[:MAX_PRODUCTS_PER_STORE]
    return result


def load_data(path=DATA_PATH):
    """products.json を読み、掲載できる商品に絞る。おかしなデータなら ValueError（何も書き換えない）。"""
    source = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(source, dict):
        raise ValueError("商品データの形式が不正です")
    if source.get("sample") is not False:
        raise ValueError("サンプルデータは公開できません")
    stores = source.get("stores")
    if not isinstance(stores, dict):
        raise ValueError("storesが見つかりません")
    updated = source.get("updated")
    if not isinstance(updated, str):
        raise ValueError("商品データ更新日が不正です")
    parsed = datetime.fromisoformat(updated.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("商品データ更新日にタイムゾーンがありません")
    result = {}
    for store in STORE_ORDER:
        rows = stores.get(store)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{store}の商品データが空か不正です")
        result[store] = [item for item in (normalize_product(row, store) for row in rows) if item is not None]
        if not result[store]:
            raise ValueError(f"{store}の掲載可能商品が0件です")
    return parsed, result


def page_url(slug):
    return f"{BASE_URL}/guide/{slug}/"


STORE_SHORT = {"seven": "セブン", "lawson": "ローソン", "famima": "ファミマ"}

# 「まず見てほしい」の選び方。(タグ, 並べ方, 一言の作り方) を上から順に、ページに載っている商品の中で決める
PICK_RULES = {
    "low_fat_sweets": ("f_min", "kcal_min", "price_min", "p_max"),
    "low_fat_ice": ("f_min", "kcal_min", "price_min", "p_max"),
    "high_protein": ("p_max", "f_min", "kcal_min", "cost_max"),
    "protein_cost": ("cost_max", "p_max", "f_min", "price_min"),
    "store_food": ("p_max", "f_min", "kcal_min", "cost_max"),
}
PICK_DEFS = {
    "f_min": ("脂質がいちばん少ない", lambda x: (x["f"], x["price"]),
              lambda x, n: f"脂質{fmt(x['f'])}gは、{n}品の中でいちばん少ない。炭水化物は{fmt(x['c'])}g"),
    "kcal_min": ("いちばん低カロリー", lambda x: (x["kcal"], x["price"]),
                 lambda x, n: f"{fmt(x['kcal'])}kcalは、{n}品の中でいちばん低い"),
    "price_min": ("いちばん安い", lambda x: (x["price"], x["f"]),
                  lambda x, n: f"{fmt(x['price'])}円は、{n}品の中でいちばん安い。脂質は{fmt(x['f'])}g"),
    "p_max": ("たんぱく質がいちばん多い", lambda x: (-x["p"], x["f"]),
              lambda x, n: f"たんぱく質{fmt(x['p'])}gは、{n}品の中でいちばん多い。脂質は{fmt(x['f'])}g"),
    "cost_max": ("100円あたりのたんぱく質がいちばん多い", lambda x: (-protein_cost(x), x["price"]),
                 lambda x, n: f"100円あたりのたんぱく質は{fmt(round(protein_cost(x), 1))}g"),
}


def make_picks(items, kind):
    """ページに載っている商品の中から「いちばん〇〇」を選ぶ。同じ商品が複数に当てはまればタグをまとめる。"""
    if len(items) < 2:
        return []
    n = len(items)
    picks = []
    for rule in PICK_RULES.get(kind, ()):
        tag, key, note = PICK_DEFS[rule]
        best = min(items, key=lambda x: (*key(x), x["name"]))
        for entry in picks:
            if entry["item"] is best:
                entry["tags"].append(tag)
                entry["notes"].append(note(best, n))
                break
        else:
            picks.append({"item": best, "tags": [tag], "notes": [note(best, n)]})
    return picks


def macro_line(product):
    return (f'<span class="P">P {fmt(product["p"])}</span><span class="F">F {fmt(product["f"])}</span>'
            f'<span class="C">C {fmt(product["c"])}</span><span>{fmt(product["kcal"])}kcal</span>'
            f'<span>{fmt(product["price"])}円</span>')


def picks_section(feature, selected):
    items = [x for store in feature["stores"] for x in selected.get(store, [])]
    picks = make_picks(items, feature["kind"])
    if not picks:
        return ""
    cards = []
    for entry in picks:
        x = entry["item"]
        tags = "".join(f'<span class="tag">{esc(t)}</span>' for t in entry["tags"])
        store = "" if len(feature["stores"]) == 1 else f'<span class="who">{esc(STORE_SHORT[x["store"]])}</span>'
        cards.append(f"""<div class="pick">
  <div class="pick-tags">{tags}{store}</div>
  <a class="pick-name official-link" href="{esc(x["url"])}" target="_blank" rel="noopener noreferrer">{esc(x["name"])}</a>
  <div class="nums">{macro_line(x)}</div>
  <p>{esc("。".join(entry["notes"]))}</p>
</div>""")
    return f"""<section class="picks">
<h2>まず見てほしい{len(picks)}品</h2>
{"".join(cards)}
</section>"""


def product_table(items, kind):
    rows = []
    for x in items:
        sub = f'{fmt(x["kcal"])}kcal'
        if kind == "protein_cost":
            sub += f'・100円あたりP {fmt(round(protein_cost(x), 1))}g'
        rows.append(f"""<tr><td><a class="official-link" href="{esc(x["url"])}" target="_blank" rel="noopener noreferrer">{esc(x["name"])}</a><small>{sub}</small></td><td class="P">{fmt(x["p"])}</td><td class="F">{fmt(x["f"])}</td><td class="C">{fmt(x["c"])}</td><td class="yen">{fmt(x["price"])}<small>円</small></td></tr>""")
    return ('<table class="items"><thead><tr><th scope="col">商品名</th><th scope="col">P</th><th scope="col">F</th>'
            '<th scope="col">C</th><th scope="col">税込</th></tr></thead><tbody>' + "".join(rows) + "</tbody></table>")


def product_section(feature, selected):
    stores = feature["stores"]
    jump = ""
    if len(stores) > 1:
        jump = '<nav class="store-jump" aria-label="お店">' + "".join(
            f'<a href="#{esc(s)}">{esc(STORE_SHORT[s])}<small>{len(selected.get(s, []))}</small></a>' for s in stores) + "</nav>"
    parts = []
    for store in stores:
        items = selected.get(store, [])
        if items:
            body = product_table(items, feature["kind"])
        else:
            body = ('<p class="empty">いまのデータでは、条件に合う商品が見つかりませんでした'
                    '（お店に無いという意味ではありません）。</p>')
        head = f'<h3>{esc(STORES[store])}<small>{len(items)}品</small></h3>' if len(stores) > 1 else ""
        parts.append(f'<section class="store" id="{esc(store)}">{head}{body}</section>')
    return f"""<section class="all">
<h2>ぜんぶの一覧</h2>
{jump}
{"".join(parts)}
<p class="small">商品名を押すと各社の公式ページが開きます。</p>
</section>"""


def store_insight(feature, products, selected):
    """店舗別ページだけの、実データに基づく一文（同じ文章の店名違いにならないように）。"""
    if feature["kind"] != "store_food":
        return ""
    store = feature["stores"][0]
    allp = products[store]
    match = [x for x in allp if matches_feature(x, "store_food")]
    if not match:
        return ""
    by_cat = Counter(CAT_NAMES.get(x["cat"], x["cat"]) for x in match)
    cats = "、".join(f"{k}{v}品" for k, v in by_cat.most_common())
    return (f'<p class="lead">比べられる{esc(STORES[store])}の商品{len(allp)}品のうち、'
            f'条件に合うのは{len(match)}品でした（{esc(cats)}）。'
            f'ここではたんぱく質が多い順に{len(selected.get(store, []))}品を載せています。</p>')


def cta(feature=None):
    query = (feature or {}).get("cta_query", "")
    note = (feature or {}).get("cta_note", "")
    href = "/" + query if query else "/"
    note_html = f'<p class="small">{esc(note)}</p>' if note else ""
    return f"""<div class="cta">
  <a class="btn" href="{esc(href)}" data-guide-cta="1">{"この条件で" if query else ""}コンビニPFCマッチで探す →</a>
  {note_html}
</div>"""


def related_links(feature, available):
    by_slug = {item["slug"]: item for item in FEATURES}
    links = [f'<li><a href="/guide/{esc(s)}/">{esc(by_slug[s]["h1"])}</a></li>'
             for s in feature.get("related", ()) if s in available]
    if not links:
        return ""
    return '<section class="related"><h2>ほかの特集</h2><ul>' + "".join(links) + "</ul></section>"


def structured_data(title, canonical):
    data = {
        "@context": "https://schema.org", "@type": "WebPage", "name": title, "url": canonical, "inLanguage": "ja",
        "isPartOf": {"@type": "WebSite", "name": SITE_NAME, "url": BASE_URL + "/"},
    }
    value = json.dumps(data, ensure_ascii=False)
    return value.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def build_guide_analytics(measurement_id, slug):
    """特集ページ用の GA4。本番のホスト名だけ・?analytics=off の端末では送らない。page_view は config の1回だけ。"""
    if not re.fullmatch(r"G-[A-Z0-9]+", measurement_id):
        raise ValueError("GA4測定IDの形式が不正です")
    if not re.fullmatch(r"[a-z0-9-]+", slug):
        raise ValueError("slugの形式が不正です")
    safe_id = json.dumps(measurement_id)
    safe_slug = json.dumps(slug)
    return f"""<script>
(() => {{
  if (location.hostname !== 'konbini-pfc.github.io') return;
  const measurementId = {safe_id};
  const guideSlug = {safe_slug};
  try {{
    if (localStorage.getItem('pfcAnalyticsExcluded') === '1') {{ window['ga-disable-' + measurementId] = true; return; }}
  }} catch (error) {{}}
  window.dataLayer = window.dataLayer || [];
  function gtag() {{ window.dataLayer.push(arguments); }}
  window.gtag = gtag;
  gtag('js', new Date());
  gtag('config', measurementId);
  const script = document.createElement('script');
  script.async = true;
  script.src = 'https://www.googletagmanager.com/gtag/js?id=' + encodeURIComponent(measurementId);
  document.head.appendChild(script);
  const trackGuide = (name, params) => {{ try {{ gtag('event', name, params); }} catch (error) {{}} }};
  trackGuide('guide_open', {{ guide_slug: guideSlug }});
  document.addEventListener('click', event => {{
    const link = event.target instanceof Element ? event.target.closest('a') : null;
    if (!link) return;
    if (link.dataset.guideCta === '1') trackGuide('guide_cta_click', {{ guide_slug: guideSlug }});
    if (link.classList.contains('official-link')) trackGuide('guide_product_click', {{ guide_slug: guideSlug }});
  }});
}})();
</script>"""


def render_page(title, description, canonical, content, slug, indexable=True):
    robots = "index,follow" if indexable else "noindex,follow"
    return f"""<!doctype html>
<html lang="ja">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(title)} | {esc(SITE_NAME)}</title>
  <meta name="description" content="{esc(description)}">
  <meta name="robots" content="{robots}">
  <link rel="canonical" href="{esc(canonical)}">
  <meta property="og:type" content="website">
  <meta property="og:locale" content="ja_JP">
  <meta property="og:site_name" content="{esc(SITE_NAME)}">
  <meta property="og:title" content="{esc(title)}">
  <meta property="og:description" content="{esc(description)}">
  <meta property="og:url" content="{esc(canonical)}">
  <meta property="og:image" content="{BASE_URL}/icons/ogp.png">
  <meta name="twitter:card" content="summary_large_image">
  <meta name="twitter:site" content="@konbini_PFC">
  <meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">
  <meta name="theme-color" content="#0e0f11" media="(prefers-color-scheme: dark)">
  <link rel="icon" href="/icons/favicon-32.png" sizes="32x32">
  <link rel="apple-touch-icon" href="/icons/apple-touch-icon.png">
  <link rel="stylesheet" href="/guide/guide.css">
  <script type="application/ld+json">{structured_data(title, canonical)}</script>
  {build_guide_analytics(GA_MEASUREMENT_ID, slug)}
</head>
<body>
  <header class="top">
    <a class="brand" href="/">コンビニPFCマッチ</a>
    <nav aria-label="メインメニュー"><a href="/">商品検索</a><a href="/guide/">特集一覧</a></nav>
  </header>
  <main class="wrap">
{content}
  </main>
  <footer class="foot">
    <nav aria-label="運営情報"><a href="/">トップページ</a><a href="/guide/">特集一覧</a><a href="/pages/about.html">このサイトについて</a><a href="/pages/privacy.html">プライバシーポリシー</a></nav>
    <small>各社とは関係のない非公式の無料サイトです。栄養成分は各社公式サイトの情報をもとにしています。</small>
  </footer>
</body>
</html>
"""


def render_feature(feature, selected, products, updated, available, indexable):
    total = sum(len(items) for items in selected.values())
    article = feature["kind"] == "article"
    meta = "" if article else f'<p class="upd">{updated.year}年{updated.month}月{updated.day}日更新 ・ {total}品</p>'
    notes = ""
    if feature["sections"]:
        if article:
            notes = "\n".join(f"<section class=\"prose\"><h2>{esc(h)}</h2><p>{esc(t)}</p></section>" for h, t in feature["sections"])
        else:
            notes = ('<section class="memo"><h2>メモ</h2><ul>'
                     + "".join(f"<li><b>{esc(h)}</b>{esc(t)}</li>" for h, t in feature["sections"]) + "</ul></section>")
    condition = ""
    if feature["condition"]:
        condition = (f'<p class="small cond">掲載条件：{esc(feature["condition"])}{esc(COMMON_CONDITION)}'
                     '1つのお店につき12品まで。</p>')
    content = f"""<nav class="crumb" aria-label="パンくずリスト"><a href="/">トップ</a> ／ <a href="/guide/">特集</a></nav>
<h1>{esc(feature["h1"])}</h1>
{meta}
<p class="lead">{esc(feature["intro"])}</p>
{store_insight(feature, products, selected)}
{"" if article else picks_section(feature, selected)}
{"" if article else product_section(feature, selected)}
{notes}
{cta(feature)}
{condition}
<p class="small">数字は各社公式サイトの栄養成分表示（週1回自動更新）です。価格・販売地域・栄養成分は変わることがあるので、買うときはパッケージで確認してください。比べるための目安で、健康効果を示すものではありません。</p>
{related_links(feature, available)}"""
    return render_page(feature["title"], feature["description"], page_url(feature["slug"]), content,
                       feature["slug"], indexable)


def render_guide_index(available):
    items = [f"""<li><a href="/guide/{esc(f["slug"])}/">{esc(f["h1"])}</a><span>{esc(f["description"])}</span></li>"""
             for f in FEATURES if f["slug"] in available]
    content = f"""<nav class="crumb" aria-label="パンくずリスト"><a href="/">トップ</a> ／ 特集</nav>
<h1>コンビニ飯の特集</h1>
<p class="lead">セブン・ローソン・ファミマの商品データから、条件ごとに商品を並べたページです。</p>
<ul class="guide-list">
{"".join(items)}
</ul>
{cta()}"""
    return render_page("コンビニ飯の選び方・PFC特集",
                       "セブン・ローソン・ファミマの商品から、栄養成分や価格を比べて食事を探すための特集一覧。",
                       f"{BASE_URL}/guide/", content, "index")


def render_sitemap(indexable_slugs):
    namespace = "http://www.sitemaps.org/schemas/sitemap/0.9"
    ET.register_namespace("", namespace)
    root = ET.Element(f"{{{namespace}}}urlset")
    locations = [f"{BASE_URL}/", f"{BASE_URL}/guide/"]
    order = [f["slug"] for f in FEATURES]
    locations += [page_url(s) for s in order if s in indexable_slugs]
    for location in locations:
        item = ET.SubElement(root, f"{{{namespace}}}url")
        ET.SubElement(item, f"{{{namespace}}}loc").text = location
    ET.indent(root, space="  ")
    return ET.tostring(root, encoding="unicode", xml_declaration=True) + "\n"


def write_if_changed(path, content):
    path = Path(path)
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return True


def build(root=ROOT, data_path=DATA_PATH):
    """書き込みはせず、{パス: 内容} と集計を返す。"""
    root = Path(root)
    updated, products = load_data(data_path)
    selected_by_slug, available = {}, set()
    for feature in FEATURES:
        selected = select_products(products, feature)
        selected_by_slug[feature["slug"]] = selected
        total = sum(len(items) for items in selected.values())
        if feature["kind"] == "article" or total >= MIN_PRODUCTS_PER_PAGE:
            available.add(feature["slug"])
    output = {}
    for feature in FEATURES:
        slug = feature["slug"]
        output[root / "guide" / slug / "index.html"] = render_feature(
            feature, selected_by_slug[slug], products, updated, available, slug in available)
    output[root / "guide" / "index.html"] = render_guide_index(available)
    output[root / "sitemap.xml"] = render_sitemap(available)
    return output, updated, products, selected_by_slug, available


def generate(root=ROOT, data_path=DATA_PATH, check=False):
    output, updated, products, selected_by_slug, available = build(root, data_path)
    changed = 0
    for path, content in output.items():
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                raise RuntimeError(f"生成済みファイルが最新ではありません: {path}")
            continue
        if write_if_changed(path, content):
            changed += 1
    print("商品データ更新日:", updated.isoformat())
    print("掲載対象商品数:", {s: len(v) for s, v in products.items()})
    for feature in FEATURES:
        slug = feature["slug"]
        count = sum(len(items) for items in selected_by_slug[slug].values())
        print(f"  {slug}: {count}件 / {'index' if slug in available else 'noindex'}")
    print("更新ファイル数:", changed)
    return output


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--data", type=Path, default=DATA_PATH)
    args = parser.parse_args()
    generate(data_path=args.data, check=args.check)


if __name__ == "__main__":
    main()
