"""Local Magic tournaments in Japan for warujie.jp's 大会 calendar (events.json).

The owner's decision (2026-10-24): the calendar shows the shops' own event lists,
read once a night, with every event linking back to the shop's page. We read only
pages the shops' robots.txt allows, one page at a time, PAGE_GAP seconds apart,
with a User-Agent naming warujie.jp and our contact address, and stop at once if a
shop asks. Wizards' Store & Event Locator (robots.txt disallows its /api/) and
Facebook (no automated collection without written permission) are never read.

Sources:
  Hareruya       each store's month calendar, /ja/events/?shop=<n>&date=<YYYYMM>, this
                 month and next; every event has its own page and format icons
  Amenity Dream  every store's MTG list, /matches/?type=2, then one page per day it offers
                 (about a month; its server sends an out-of-date certificate chain, so the
                 missing intermediate is fetched from the certificate's own AIA link)
  Yellow Submarine  each store's schedule, /tmt_list/<store>/ (Shift_JIS), only the
                 rows whose game is マジック; the format is in the notes column
  Tonamel        the MTG events in Japan that stores and players list on tonamel.com
                 (KAYAC's tournament site; the owner's request of 2026-10-25): its event-search
                 page opened in a headless browser (Playwright), keeping the lists the page
                 itself loads; offline events only
  Google Calendars  the public calendars two shops show on their own sites (ABSOLUTE ZERO,
                 東京MTG; the owner's yes of 2026-12-25), through Google's Calendar API (secret
                 GOOGLE_API_KEY; calendar.google.com's robots.txt disallows its pages and feeds)
  Pictures       shops' event calendars posted as pictures, read by hand (the owner's choice,
                 2026-10-25: by hand first, automatic later) and kept in manual_events.json:
                 shops' posts on X, from a picture the owner hands over (x.com itself is never
                 read: its robots.txt forbids it), and MINT's monthly schedule pages
                 (mint-web.jp, the owner's request); each event links to its post or page

    python3 build_events.py --out site/events.json [--days 35]
    python3 build_events.py --out site/events.json --manual-only published.json

Writes { "updated", "sources": {shop: events}, "events": [{ "d", "t", "p", "c",
"shop", "store", "name", "url", "f" }] } (docs/README.md), or exits non-zero
without writing if every shop's source failed, so yesterday's file stays published.
--manual-only puts manual_events.json's events into an already published file without
reading any shop (a change to manual_events.json goes out without a second crawl).
"""
import argparse
import html as htmllib
import json
import os
import re
import ssl
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

CONTACT = "warujie.mtg" + "@" + "gmail.com"
USER_AGENT = f"WarujieEvents/1.0 (+https://warujie.jp; {CONTACT})"
PAGE_GAP = 4.0
JST = timezone(timedelta(hours=9))

# Hareruya: [calendar shop number, store, prefecture (JIS), city]; the Tournament Center Tokyo and
# TCG BAR 飲める屋 are in 高田馬場, 新宿区 (not Akihabara)
HARERUYA = [
    (1, "トーナメントセンター東京", 13, "新宿区"), (8, "秋葉原店", 13, "千代田区"), (27, "渋谷店", 13, "渋谷区"),
    (17, "吉祥寺店", 13, "武蔵野市"), (30, "町田店", 13, "町田市"), (12, "TCG BAR 飲める屋", 13, "新宿区"),
    (10, "横浜店", 14, "横浜市"), (21, "川崎店", 14, "川崎市"), (26, "千葉店", 12, "千葉市"), (2, "成田店", 12, "成田市"),
    (13, "大宮店", 11, "さいたま市"), (14, "宇都宮店", 9, "宇都宮市"), (22, "水戸店", 8, "水戸市"), (28, "高崎店", 10, "高崎市"),
    (4, "札幌店", 1, "札幌市"), (9, "仙台店", 4, "仙台市"), (16, "郡山店", 7, "郡山市"), (24, "新潟店", 15, "新潟市"),
    (25, "金沢店", 17, "金沢市"), (20, "甲府店", 19, "甲府市"), (31, "長野店", 20, "長野市"), (7, "静岡店", 22, "静岡市"),
    (6, "名古屋店", 23, "名古屋市"), (18, "大須店", 23, "名古屋市"), (33, "四日市店", 24, "四日市市"), (29, "京都店", 26, "京都市"),
    (5, "トーナメントセンター大阪", 27, "大阪市"), (23, "日本橋店", 27, "大阪市"), (19, "三宮店", 28, "神戸市"),
    (32, "岡山店", 33, "岡山市"), (15, "広島店", 34, "広島市"), (11, "高松店", 37, "高松市"), (3, "福岡店", 40, "福岡市"),
]
# Hareruya's format icons -> the site's formats (Dr draft, Se sealed; Ms middle school, ML
# Magic League and SP have no filter of their own)
HARERUYA_ICONS = {"St": "standard", "Pi": "pioneer", "Mo": "modern", "Le": "legacy", "Vi": "vintage",
                  "Pa": "pauper", "Co": "commander", "Pm": "premodern", "Dr": "limited", "Se": "limited"}
# Amenity Dream: store name on its list -> [its shop number, prefecture, city]
AMENITY = {
    "立川店": (19, 13, "立川市"), "札幌店": (4, 1, "札幌市"), "吉祥寺店": (1, 13, "武蔵野市"), "池袋パワー9店": (8, 13, "豊島区"),
    "中野店": (16, 13, "中野区"), "新宿店": (10, 13, "新宿区"), "秋葉原店": (7, 13, "千代田区"), "蒲田店": (18, 13, "大田区"),
    "町田店": (12, 13, "町田市"), "大宮店": (6, 11, "さいたま市"), "横浜店": (9, 14, "横浜市"), "大須店": (13, 23, "名古屋市"),
    "京都店": (14, 26, "京都市"), "なんば2号店": (3, 27, "大阪市"),
}
AMENITY_MAX_PAGES = 5   # pages read per day at most, should a day's list ever run over several
# Yellow Submarine: [schedule page, prefecture, city]; the store's name comes from the page
YELLOWSUB = [
    ("akihabara_mnt", 13, "千代田区"), ("akihabara_rpg", 13, "千代田区"), ("shinjuku", 13, "新宿区"), ("ikebukuro_gs", 13, "豊島区"),
    ("machida", 13, "町田市"), ("tachikawa", 13, "立川市"), ("yokohama", 14, "横浜市"), ("yokohama_m", 14, "横浜市"),
    ("mizo", 14, "川崎市"), ("kawasaki", 14, "川崎市"), ("kashiwa_m", 12, "柏市"), ("chiba_gs", 12, "千葉市"),
    ("omiya_ps", 11, "さいたま市"), ("kawagoe_cs", 11, "川越市"), ("utsunomiya", 9, "宇都宮市"), ("sapporo_gs", 1, "札幌市"),
    ("nagoya_gs", 23, "名古屋市"), ("nanba_s", 27, "大阪市"), ("nanba_3", 27, "大阪市"), ("kyoto", 26, "京都市"),
    ("sannomiya", 28, "神戸市"), ("himeji", 28, "姫路市"), ("hiroshima", 34, "広島市"), ("fukuoka_mc", 40, "福岡市"),
]
# each store's neighbourhood (the station players know it by), shown beside its city in the 大会 tab's
# city menu (新宿区: 高田馬場・新宿; the owner's pick of 2026-11-02) and found by its keyword box. A
# store named after its place gives it by its name (秋葉原店 → 秋葉原, store_area()); these are the rest.
STORE_AREA = {
    ("hareruya", "トーナメントセンター東京"): "高田馬場", ("hareruya", "TCG BAR 飲める屋"): "高田馬場",
    ("hareruya", "トーナメントセンター大阪"): "梅田", ("amenity", "池袋パワー9店"): "池袋", ("amenity", "なんば2号店"): "なんば",
    ("mint", "GAMES 池袋店"): "池袋", ("mint", "横浜店"): "横浜", ("x", "東京MTG"): "岩本町", ("gcal", "東京MTG"): "岩本町",
    ("x", "ゲームショップとど"): "高田馬場",
}
YELLOWSUB_AREA = {
    "akihabara_mnt": "秋葉原", "akihabara_rpg": "秋葉原", "shinjuku": "新宿", "ikebukuro_gs": "池袋", "machida": "町田",
    "tachikawa": "立川", "yokohama": "横浜", "yokohama_m": "横浜", "mizo": "溝の口", "kawasaki": "川崎", "kashiwa_m": "柏",
    "chiba_gs": "千葉", "omiya_ps": "大宮", "kawagoe_cs": "川越", "utsunomiya": "宇都宮", "sapporo_gs": "札幌",
    "nagoya_gs": "名古屋", "nanba_s": "なんば", "nanba_3": "なんば", "kyoto": "京都", "sannomiya": "三宮", "himeji": "姫路",
    "hiroshima": "広島", "fukuoka_mc": "天神",
}
# a Tonamel venue's town (from its address) → the station area players call it by. A town in neither
# table shows no neighbourhood (never a bare street name like 江木町; the owner's word, 2026-11-03) and is
# named in the run's log, to be added here.
TOWN_AREA = {
    "外神田": "秋葉原", "神田佐久間町": "秋葉原", "神田花岡町": "秋葉原", "神田練塀町": "秋葉原", "神田松永町": "秋葉原", "神田須田町": "秋葉原",
    "西新宿": "新宿", "歌舞伎町": "新宿", "南池袋": "池袋", "東池袋": "池袋", "西池袋": "池袋", "道玄坂": "渋谷", "宇田川町": "渋谷",
    "神南": "渋谷", "江東橋": "錦糸町", "錦糸": "錦糸町", "梅田": "梅田", "角田町": "梅田", "芝田": "梅田", "難波": "なんば",
    "難波中": "なんば", "日本橋": "日本橋", "日本橋馬喰町": "東日本橋", "高田馬場": "高田馬場",
}
# towns whose name is only a street in one city → the nearest station, as players say it. Looked up on
# 2026-11-03 from each venue's address (GSI's address search, then the nearest stations); "" for a venue
# with no station worth naming (沖縄's 中城村).
CITY_TOWN_AREA = {
    ("伊勢崎市", "宮子町"): "伊勢崎", ("高崎市", "江木町"): "高崎", ("小山市", "城山町"): "小山", ("松戸市", "本町"): "松戸",
    ("厚木市", "中町"): "本厚木", ("塩尻市", "広丘"): "広丘", ("浜松市", "常盤町"): "浜松", ("浜松市", "貴布祢"): "浜北",
    ("半田市", "一本木町"): "亀崎", ("名古屋市", "栄"): "栄", ("名古屋市", "椿町"): "名古屋", ("名古屋市", "港町"): "築地口",
    ("弥富市", "鯏浦町"): "弥富", ("江南市", "東野町"): "江南", ("稲沢市", "小池"): "稲沢", ("草津市", "西草津"): "草津",
    ("堺市", "三国ヶ丘"): "堺東", ("岡山市", "大供"): "岡山", ("福岡市", "大名"): "天神", ("長崎市", "大橋町"): "大橋",
    ("出水市", "上鯖淵"): "出水", ("鹿児島市", "上之園町"): "鹿児島中央", ("中城村", "南上原"): "",
}
UNKNOWN_TOWNS = set()   # towns seen this run that neither table names (logged by read_tonamel())


def store_area(shop, store):
    """A store's neighbourhood: STORE_AREA, else the place its name gives (秋葉原店, 秋葉原駅前店 → 秋葉原)."""
    if (shop, store) in STORE_AREA:
        return STORE_AREA[(shop, store)]
    if shop in ("hareruya", "amenity", "cardwings"):
        m = re.fullmatch(r"([^\x00-\x7f\d]{1,6}?)(?:駅前)?店", store)
        return m.group(1) if m else ""
    return ""


def town_area(address, city):
    """The neighbourhood in a free-text address: the station area of the town after the city or ward
    (新宿区高田馬場3-12-2 → 高田馬場, 高崎市江木町333-1 → 高崎), as CITY_TOWN_AREA or TOWN_AREA names it;
    "" when neither does (the town is kept in UNKNOWN_TOWNS)."""
    a = unicodedata.normalize("NFKC", address or "").replace(" ", "")
    k = a.find(city) if city else -1
    if k < 0:
        return ""
    rest = a[k + len(city):]
    if city.endswith("市"):   # a big city's ward comes first (大阪市中央区難波…)
        rest = re.sub(r"^[^\d\x00-\x7f]{1,4}?区", "", rest)
    m = re.match(r"(?:大字|字)?([^\d\x00-\x7f丁番号ー－-]{1,8}?)(?:[一二三四五六七八九十]+丁目|\d|丁目|$)", rest)
    town = m.group(1) if m else ""
    if not town or re.search(r"[ビル階館F]|^[町村]$", town):
        return ""
    local = max((k for c, k in CITY_TOWN_AREA if c == city and town.startswith(k)), key=len, default="")
    if local:
        return CITY_TOWN_AREA[(city, local)]
    known = max((k for k in TOWN_AREA if town.startswith(k)), key=len, default="")
    if known:
        return TOWN_AREA[known]
    UNKNOWN_TOWNS.add(city + town)
    return ""


# the formats an event's name or notes name: スタン is スタンダード, プレモダン isn't モダン, and a
# モダンホライゾン draft is limited, not modern
FORMAT_WORDS = [
    ("premodern", r"プレモダン|premodern"), ("pauper", r"パウパー|pauper"), ("commander", r"統率者|EDH|コマンダー|commander"),
    ("standard", r"スタン(?!プ)|standard"), ("pioneer", r"パイオニア|pioneer"),
    ("modern", r"(?<!プレ)モダン(?!ホライゾン)|(?<!pre)modern(?! horizons)"),
    ("legacy", r"レガシー|legacy"), ("vintage", r"ヴィンテージ|vintage"),
    ("limited", r"ドラフト|シールド|リミテッド|プレリリース|draft|sealed|limited|prerelease"),
]
FORMAT_JA = {"standard": "スタンダード", "pioneer": "パイオニア", "modern": "モダン", "legacy": "レガシー", "vintage": "ヴィンテージ",
             "pauper": "パウパー", "commander": "統率者戦", "premodern": "プレモダン", "limited": "リミテッド"}


def formats_in(text):
    text = unicodedata.normalize("NFKC", text)
    return [f for f, pat in FORMAT_WORDS if re.search(pat, text, re.I)]


# an entry fee in yen: ¥1,000 / 1000円 / 無料 (a pack to buy instead, 1パック購入 or 200円以上購入, is no fee)
YEN_RE = re.compile(r"[¥￥]\s*(\d{1,3}(?:,\d{3})+|\d{1,6})(?!\d)|(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{1,6})\s*円(?!\s*(?:分|以上|の?購入|相当))")


def yen_of(text):
    """The first entry fee in yen a piece of text gives, as a whole number (0 when it says free),
    or None."""
    text = unicodedata.normalize("NFKC", text or "").replace("¥", "¥")
    m = YEN_RE.search(text.replace("￥", "¥"))
    if m and not re.search(r"購入", text[m.end():m.end() + 6]):
        return int((m.group(1) or m.group(2)).replace(",", ""))
    if re.search(r"無料|free", text, re.I) and not re.search(r"\d", text):
        return 0
    return None


def tonamel_fee(description):
    """The fee on a Tonamel description's 参加費 line (【参加費】1,000円, 参加費：無料…)."""
    m = re.search(r"参加費[】\]）)]*[：:\s　]*([^\n<]{1,40})", description or "")
    return yen_of(m.group(1)) if m else None


def clean(s):
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


_last = [0.0]


def fetch(url, encoding=None, context=None, data=None):
    """One page (or, with data, one JSON POST), at least PAGE_GAP seconds after the last."""
    wait = _last[0] + PAGE_GAP - time.time()
    if wait > 0:
        time.sleep(wait)
    headers = {"User-Agent": USER_AGENT, "Accept-Language": "ja"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60, context=context) as r:
            body = r.read()
            charset = encoding or r.headers.get_content_charset() or "utf-8"
            return body.decode(charset, "replace")
    finally:
        _last[0] = time.time()


def year_for(month, today):
    """A month/day list without a year: this year, or next year when the month is long past."""
    return today.year + 1 if month < today.month - 6 else today.year - 1 if month > today.month + 6 else today.year


# ---- Hareruya
DAY_RE = re.compile(r'<li id="(\d\d)" class="eventCalendar__calendarList__data">(.*?)(?=<li id="\d\d" class="eventCalendar__calendarList__data">|</ul>)', re.S)
EVENT_RE = re.compile(r'<a href="(https://www\.hareruyamtg\.com/ja/events/\d+/detail)">(.*?)</a>', re.S)


def parse_hareruya(html, year, month):
    out = []
    for day, block in DAY_RE.findall(html):
        for url, inner in EVENT_RE.findall(block):
            names = [clean(x) for x in re.findall(r'class="eventCalendar__calendarList__data__name">(.*?)</span>', inner, re.S)]
            if len(names) < 2:
                continue
            t, name = (names[0], " ".join(names[1:])) if re.fullmatch(r"\d{1,2}:\d{2}", names[0]) else ("", " ".join(names))
            icons = re.findall(r"format-icon-(\w+)", inner)
            fs = list(dict.fromkeys(HARERUYA_ICONS[i] for i in icons if i in HARERUYA_ICONS)) or formats_in(name)
            out.append({"d": f"{year:04d}-{month:02d}-{int(day):02d}", "t": t, "name": name, "url": url, "f": fs})
    return out


def read_hareruya(today, log):
    events = []
    months = [(today.year, today.month), (today.year + (today.month == 12), today.month % 12 + 1)]
    for shop, store, pref, city in HARERUYA:
        for y, m in months:
            url = f"https://www.hareruyamtg.com/ja/events/?shop={shop}&date={y:04d}{m:02d}"
            try:
                got = parse_hareruya(fetch(url), y, m)
            except Exception as e:
                log(f"  hareruya {store} {y}-{m:02d}: {e!r}"[:200])
                continue
            for e in got:
                e.update(p=pref, c=city, shop="hareruya", store=store)
            events += got
    return events


# Hareruya's calendar gives no fee; each event's own page does (■参加費 1,000円). A store's
# recurring event (the same name) costs the same each time, so one page is read per store and
# name, its fee kept in a small cache (hareruya_fees.json, beside events.json in R2) and re-read
# after HARERUYA_FEE_DAYS; at most HARERUYA_FEE_PAGES pages a night, the soonest events first.
HARERUYA_FEE_PAGES = 750          # about 50 minutes at PAGE_GAP (the first nights; later nights need far fewer)
HARERUYA_FEE_DAYS = 30
HARERUYA_FEE_RE = re.compile(r'参加費</div>\s*<div class="event_detail_table_text">(.*?)</div>', re.S)


def hareruya_fee(html):
    """The fee on a Hareruya event page: its 参加費 row; None when the page gives none."""
    m = HARERUYA_FEE_RE.search(html)
    if m:
        return yen_of(clean(m.group(1)))
    m = re.search(r"■\s*参加費\s*([^■]{1,40})", clean(html))
    return yen_of(m.group(1)) if m else None


def hareruya_fees(events, cache, today, log, deadline):
    """Puts the cached fee on each Hareruya event, after reading the pages of the store-and-name
    pairs not in the cache yet (then the stalest), soonest event first, within the night's budget."""
    key = lambda e: f"{e['store']}|{e['name']}"
    first = {}
    for e in sorted((e for e in events if e.get("shop") == "hareruya"), key=lambda e: (e["d"], e["t"] or "99:99")):
        first.setdefault(key(e), e)
    stale = (today - timedelta(days=HARERUYA_FEE_DAYS)).isoformat()
    todo = [k for k in first if k not in cache] + sorted((k for k in first if k in cache and cache[k].get("read", "") < stale),
                                                          key=lambda k: cache[k].get("read", ""))
    read = 0
    for k in todo[:HARERUYA_FEE_PAGES]:
        if time.time() > deadline:
            log("  hareruya fees: out of time for tonight")
            break
        try:
            fee = hareruya_fee(fetch(first[k]["url"]))
        except Exception as e:
            log(f"  hareruya fee {first[k]['url']}: {e!r}"[:200])
            continue
        cache[k] = {"fee": fee, "read": today.isoformat(), "url": first[k]["url"]}
        read += 1
    for e in events:
        if e.get("shop") == "hareruya" and cache.get(key(e), {}).get("fee") is not None:
            e["fee"] = cache[key(e)]["fee"]
    known = sum(1 for k in first if k in cache)
    log(f"  hareruya fees: {read} pages read; {known} of {len(first)} store-and-name pairs known, {len(todo) - read} still to read")
    return cache


# ---- Amenity Dream
def amenity_context(host="amenitydream.co.jp"):
    """A normal, verifying TLS context that also knows the intermediate certificate the
    server leaves out, fetched from the AIA link in the server's own certificate."""
    ctx = ssl.create_default_context()
    try:
        urllib.request.urlopen(f"https://{host}/robots.txt", timeout=30, context=ctx).read()
        return ctx
    except Exception:
        pass
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import Encoding
    leaf = x509.load_pem_x509_certificate(ssl.get_server_certificate((host, 443)).encode())
    pems, cert = [], leaf
    for _ in range(3):
        try:
            aia = cert.extensions.get_extension_for_class(x509.AuthorityInformationAccess).value
        except x509.ExtensionNotFound:
            break
        urls = [a.access_location.value for a in aia if a.access_method == x509.oid.AuthorityInformationAccessOID.CA_ISSUERS]
        if not urls:
            break
        der = urllib.request.urlopen(urls[0], timeout=30).read()
        cert = x509.load_der_x509_certificate(der)
        pems.append(cert.public_bytes(Encoding.PEM).decode())
        if cert.issuer == cert.subject:
            break
    ctx.load_verify_locations(cadata="".join(pems))
    return ctx


def parse_amenity(html, today):
    out = []
    for row in re.findall(r"<tr>\s*(.*?)</tr>", html, re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(tds) < 5:
            continue
        m = re.match(r"(\d{1,2})/(\d{1,2})\D*?(\d{1,2}:\d{2})?$", tds[0])
        if not m or tds[1] not in AMENITY:
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        shop, pref, city = AMENITY[tds[1]]
        name, style = tds[3], tds[4]
        fs = formats_in(name) or formats_in(style)
        # a fee column, should the table have one: a later cell that is only a sum (1,000円, ¥500, 無料)
        fee = next((yen_of(x) for x in tds[5:] if re.fullmatch(r"(参加費[：:]?\s*)?([¥￥]\s*[\d,]+|[\d,]+\s*円|無料)", x)), None)
        out.append({"d": f"{year_for(mo, today):04d}-{mo:02d}-{da:02d}", "t": m.group(3) or "", "p": pref, "c": city,
                    "shop": "amenity", "store": tds[1], "name": name,
                    "url": f"https://amenitydream.co.jp/matches/?type=2&shop={shop}&date={year_for(mo, today):04d}-{mo:02d}-{da:02d}", "f": fs,
                    "fee": fee})
    return out


def amenity_pages(html):
    """The further pages of a list, from its page links (<p class="pagination">), if it has any."""
    m = re.search(r'<p class="pagination">(.*?)</p>', html, re.S)
    links = re.findall(r'href="([^"]+)"', m.group(1)) if m else []
    urls = [urllib.parse.urljoin("https://amenitydream.co.jp/matches/", htmllib.unescape(u)) for u in links]
    return [u for u in dict.fromkeys(urls) if u.startswith("https://amenitydream.co.jp/matches/")]


def amenity_dates(html):
    """The days the list's 開催日 drop-down offers (about a month ahead)."""
    m = re.search(r'<select name="date">(.*?)</select>', html, re.S)
    return re.findall(r'value="(\d{4}-\d{2}-\d{2})"', m.group(1)) if m else []


def read_amenity(today, log):
    """Every store's MTG events, one day at a time (?type=2&shop=&date=<day>) for each day the
    page's date drop-down offers: the list without a day shows only the coming week."""
    try:
        ctx = amenity_context()
        first = fetch("https://amenitydream.co.jp/matches/?type=2&shop=&date=", context=ctx)
    except Exception as e:
        log(f"  amenity: {e!r}"[:300])
        return []
    events = parse_amenity(first, today)
    for day in amenity_dates(first):
        todo, done = [f"https://amenitydream.co.jp/matches/?type=2&shop=&date={day}"], set()
        while todo and len(done) < AMENITY_MAX_PAGES:
            url = todo.pop(0)
            done.add(url)
            try:
                html = fetch(url, context=ctx)
            except Exception as e:
                log(f"  amenity {day}: {e!r}"[:200])
                break
            events += parse_amenity(html, today)
            todo += [u for u in amenity_pages(html) if u not in done and u not in todo]
    return events


# ---- Tonamel (tonamel.com, KAYAC): stores and players list their events there
TONAMEL_LIST = "https://tonamel.com/competitions?game=mtg&region=JP"
TONAMEL_API = "https://tonamel.com/graphql/competition_management"
TONAMEL_MAX_PAGES = 30   # lists of 32 events
# shops read from their own pages: their Tonamel listings would only repeat them
TONAMEL_SKIP = re.compile(r"晴れる屋|イエローサブマリン|イエサブ|アメニティ")
# MINT's stores that list on Tonamel (MINTGAMESMTG店) join MINT's own entry, as 'GAMES MTG店'
TONAMEL_MINT = re.compile(r"^(?:MINT|ミント)\s*(GAMES\s*\S.*?|[^\x00-\x7f].*?)\s*(?:[(（].*)?$", re.I)
# Tonamel listings that aren't events: a store's play room for hire (【ルーム予約】貸切プレイルーム)
TONAMEL_NOT_EVENT = re.compile(r"ルーム予約|貸切")
PREF_NAMES = ["北海道", "青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県", "茨城県", "栃木県", "群馬県", "埼玉県",
              "千葉県", "東京都", "神奈川県", "新潟県", "富山県", "石川県", "福井県", "山梨県", "長野県", "岐阜県", "静岡県",
              "愛知県", "三重県", "滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県", "鳥取県", "島根県", "岡山県",
              "広島県", "山口県", "徳島県", "香川県", "愛媛県", "高知県", "福岡県", "佐賀県", "長崎県", "熊本県", "大分県",
              "宮崎県", "鹿児島県", "沖縄県"]
# the prefecture from a postal code's first two digits (〒100-0001 → 東京都)
POSTAL_PREF = {}
for _pref, _ranges in {13: "10-20", 14: "21-25", 12: "26-29", 8: "30-31", 9: "32", 11: "33-36", 10: "37", 20: "38-39",
                       19: "40", 22: "41-43", 23: "44-49", 21: "50", 24: "51", 25: "52", 27: "53-59", 26: "60-62", 29: "63",
                       30: "64", 28: "65-67", 31: "68", 32: "69", 33: "70-71", 34: "72-73", 35: "74-75", 37: "76", 36: "77",
                       39: "78", 38: "79", 40: "80-83", 41: "84", 42: "85", 43: "86", 44: "87", 45: "88", 46: "89", 47: "90",
                       18: "91", 17: "92", 16: "93", 15: "94-95", 7: "96-97", 4: "98", 6: "99", 5: "01", 3: "02", 2: "03",
                       1: "04-09"}.items():
    _a, _b = (_ranges.split("-") + [_ranges])[:2]
    for _n in range(int(_a), int(_b) + 1):
        POSTAL_PREF[f"{_n:02d}"] = _pref
# big cities often written without their prefecture
CITY_PREF = {"札幌市": 1, "仙台市": 4, "さいたま市": 11, "千葉市": 12, "横浜市": 14, "川崎市": 14, "相模原市": 14, "新潟市": 15,
             "静岡市": 22, "浜松市": 22, "名古屋市": 23, "京都市": 26, "大阪市": 27, "堺市": 27, "神戸市": 28, "岡山市": 33,
             "広島市": 34, "北九州市": 40, "福岡市": 40, "熊本市": 43, "那覇市": 47}


def place_of(address):
    """(prefecture number, city or ward) from a free-text Japanese address, or (0, "")."""
    a = unicodedata.normalize("NFKC", address or "").replace(" ", "")
    pref, rest = 0, a
    for i, name in enumerate(PREF_NAMES, 1):
        k = a.find(name)
        if k >= 0:
            pref, rest = i, a[k + len(name):]
            break
    if not pref:
        m = re.search(r"〒?(\d{3})-?\d{4}", a)
        if m:
            pref = POSTAL_PREF.get(m.group(1)[:2], 0)
    rest = re.sub(r"^〒?\d{3}-?\d{4}", "", rest)
    if pref == 13:
        m = re.match(r"(.+?区|.+?市(?!市)|.+?郡.+?[町村])", rest)
    else:
        m = re.match(r"(.+?郡.+?[町村]|.+?市(?!市)|.+?[町村])", rest)
    city = m.group(1) if m and len(m.group(1)) <= 10 else ""
    if not pref:
        pref = CITY_PREF.get(city, 0)
    return pref, city


def tonamel_time(v):
    """displayStartAt (Unix seconds, as a number or text, or an ISO time) as a date and HH:MM in Japan."""
    try:
        t = datetime.fromtimestamp(int(float(v)), timezone.utc)
    except (TypeError, ValueError):
        try:
            t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
        except ValueError:
            return "", ""
    t = t.astimezone(JST)
    return t.date().isoformat(), t.strftime("%H:%M")


def parse_tonamel(nodes):
    out = []
    for n in nodes:
        org = clean((n.get("organization") or {}).get("name") or "")
        if TONAMEL_SKIP.search(org) or str(n.get("status", "")).upper() in ("CANCELED", "CANCELLED"):
            continue
        for tm in (n.get("tournaments") or [])[:1]:
            if tm.get("isOnline"):
                continue
            loc = tm.get("location") or {}
            address = ((loc.get("address") or {}).get("input") or "") + " " + (loc.get("venueName") or "")
            pref, city = place_of(address)
            d, t = tonamel_time(tm.get("displayStartAt"))
            if not pref or not d:
                continue
            title = clean(n.get("title") or "")
            if TONAMEL_NOT_EVENT.search(title):
                continue
            shop, store = "tonamel", org or clean(loc.get("venueName") or "")
            m = TONAMEL_MINT.match(unicodedata.normalize("NFKC", org))
            if m:
                shop, store = "mint", re.sub(r"^GAMES(?=\S)", "GAMES ", m.group(1), flags=re.I)
            # the format: from the title, else the description's 【フォーマット】 line
            m = re.search(r"フォーマット[】\]：:\s　]*([^<\n]{1,40})", n.get("description") or "")
            fs = formats_in(title) or (formats_in(clean(m.group(1))) if m else [])
            out.append({"d": d, "t": t, "p": pref, "c": city, "shop": shop, "store": store, "name": title,
                        "url": f"https://tonamel.com/competition/{n['id']}", "f": fs, "fee": tonamel_fee(n.get("description")),
                        "a": town_area(address, city)})
    return out


def read_tonamel(today, log):
    """Tonamel's event-search page for MTG in Japan, opened in a headless browser as a visitor
    would (its API answers only its own page), keeping the event lists the page itself fetches
    (getPublicCompetitions, 32 at a time) and scrolling for more, PAGE_GAP seconds apart. Ads,
    trackers and pictures are not loaded."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        log("  tonamel: playwright is not installed")
        return []
    pages, horizon = [], (today + timedelta(days=40)).isoformat()

    def on_response(r):
        if r.url.startswith(TONAMEL_API) and "getPublicCompetitions" in (r.request.post_data_buffer or b"").decode("utf-8", "replace"):
            try:
                pages.append(r.json()["data"]["publicCompetitions"])
            except Exception as e:
                log(f"  tonamel: {e!r}"[:200])

    def allowed(route):
        u = urllib.parse.urlparse(route.request.url)
        if route.request.resource_type in ("image", "media", "font") or not (
                u.hostname == "tonamel.com" or (u.hostname or "").endswith((".googleapis.com", ".gstatic.com"))):
            return route.abort()
        return route.continue_()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page(user_agent=USER_AGENT, locale="ja-JP", timezone_id="Asia/Tokyo")
            page.route("**/*", allowed)
            page.on("response", on_response)
            page.goto(TONAMEL_LIST, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(PAGE_GAP * 2000)
            stop = "no list came"
            while pages:
                last = max((tonamel_time(tm.get("displayStartAt"))[0] for e in pages[-1].get("edges") or []
                            for tm in (e["node"].get("tournaments") or [])[:1]), default="")
                if not (pages[-1].get("pageInfo") or {}).get("hasNextPage"):
                    stop = "the end of the list"
                elif last > horizon:
                    stop = f"past {horizon}"
                elif len(pages) >= TONAMEL_MAX_PAGES:
                    stop = f"{TONAMEL_MAX_PAGES} lists"
                else:
                    n = len(pages)
                    for _ in range(3):   # scroll to the bottom, where the page asks for the next 32
                        page.mouse.wheel(0, 20000)
                        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                        page.wait_for_timeout(PAGE_GAP * 1000)
                        if len(pages) > n:
                            break
                    if len(pages) > n:
                        continue
                    stop = "no more came on scrolling"
                break
            log(f"  tonamel: stopped at {stop} (last date {last if pages else '-'})")
            browser.close()
    except Exception as e:
        log(f"  tonamel: {e!r}"[:300])
    events = parse_tonamel([e["node"] for c in pages for e in c.get("edges") or []])
    log(f"  tonamel: {len(events)} offline events from {len(pages)} lists")
    if UNKNOWN_TOWNS:
        log(f"  tonamel: towns with no station yet (add them to CITY_TOWN_AREA): {'、'.join(sorted(UNKNOWN_TOWNS))}")
    return events


# ---- Yellow Submarine
def parse_yellowsub(html, slug, pref, city, today):
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    store = clean(title.group(1)).split("|")[0].replace("イベント開催予定表", "").strip() if title else slug
    url = f"https://yellowsubmarine.co.jp/tmt_list/{slug}/"
    out = []
    for row in re.findall(r"<tr>(.*?)</tr>", html, re.S):
        tds = [clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if len(tds) < 7 or "マジック" not in tds[1]:
            continue
        m = re.match(r"(\d{1,2})/(\d{1,2})", tds[0])
        if not m:
            continue
        mo, da = int(m.group(1)), int(m.group(2))
        name, notes = tds[2], tds[6]
        fs = formats_in(name) or formats_in(notes.split("、")[0])
        if fs and not formats_in(name):
            name = f"{name}（{'・'.join(FORMAT_JA[f] for f in fs)}）"
        t = tds[3] if re.fullmatch(r"\d{1,2}:\d{2}", tds[3]) else ""
        out.append({"d": f"{year_for(mo, today):04d}-{mo:02d}-{da:02d}", "t": t, "p": pref, "c": city,
                    "shop": "yellowsub", "store": store, "name": name, "url": url, "f": fs, "fee": yen_of(tds[4]),
                    "a": YELLOWSUB_AREA.get(slug, "")})
    return out


def read_yellowsub(today, log):
    events = []
    for slug, pref, city in YELLOWSUB:
        try:
            events += parse_yellowsub(fetch(f"https://yellowsubmarine.co.jp/tmt_list/{slug}/", encoding="cp932"), slug, pref, city, today)
        except Exception as e:
            log(f"  yellowsub {slug}: {e!r}"[:200])
    return events


# ---- CARDWINGS (the owner's request, 2026-10-26, in place of reading its X posts): the tournament
# list's own search for Magic (game 156), both stores; robots.txt allows it. Newest entries first,
# so the first pages hold every coming event.
CARDWINGS_LIST = ("https://card-wings.com/{page}?search_element_1=156&search_element_2=&search_element_3=&search_element_4="
                  "&csp=search_add&feadvns_max_line_0=5&fe_form_no=0")
CARDWINGS_STORES = {"秋葉原駅前店": (13, "千代田区"), "八王子駅前店": (13, "八王子市")}
CARDWINGS_MAX_PAGES = 3   # 12 events a page


def parse_cardwings(html, today):
    out = []
    for url, row in re.findall(r'<tr data-href="(https://card-wings\.com/tournament/[\w-]+/)">(.*?)</tr>', html, re.S):
        tds = [clean(x) for x in re.findall(r"<td>(.*?)</td>", row, re.S)]
        m = re.match(r"(\d{4})\.(\d{2})\.(\d{2})(?:\D*(\d{1,2}:\d{2}))?", tds[0]) if len(tds) >= 7 else None
        store = tds[3].replace("カードウイングス", "").strip() if m else ""
        if not m or "magic.png" not in row or store not in CARDWINGS_STORES:
            continue
        pref, city = CARDWINGS_STORES[store]
        name = re.sub(r"\s+", " ", re.sub(r"【(?:秋葉原|八王子)】", "", tds[2])).strip()
        out.append({"d": f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "t": f"{int(m.group(4).split(':')[0]):02d}:{m.group(4).split(':')[1]}" if m.group(4) else "",
                    "p": pref, "c": city, "shop": "cardwings", "store": store, "name": name, "url": url,
                    "f": formats_in(name) or formats_in(tds[5]), "fee": yen_of(tds[6])})
    return out


def read_cardwings(today, log):
    events = []
    for n in range(1, CARDWINGS_MAX_PAGES + 1):
        try:
            got = parse_cardwings(fetch(CARDWINGS_LIST.format(page=f"page/{n}/" if n > 1 else "")), today)
        except Exception as e:
            log(f"  cardwings page {n}: {e!r}"[:200])
            break
        events += got
        if not any(e["d"] >= today.isoformat() for e in got):   # the rest are past events
            break
    return events


# ---- shops' own Google Calendars (the owner's yes, 2026-12-25): the public calendars the shops show on
# their own sites, read through Google's Calendar API with the GOOGLE_API_KEY secret (calendar.google.com's
# robots.txt disallows its pages and feeds, so only the API is used); each event links to the shop's page
GCAL_SHOPS = [
    {"id": "islandwalker4thedition@gmail.com", "store": "ABSOLUTE ZERO", "p": 47, "c": "中城村",
     "page": "https://islandwalker.akazunoma.com/index.htm"},
    {"id": "tokyomtg.com_8esg1cqmsbbffc74nn57gldc18@group.calendar.google.com", "store": "東京MTG", "p": 13, "c": "千代田区",
     "page": "https://tokyomtg.com/content.html?p=eventcalendar"},
]
GCAL_API = "https://www.googleapis.com/calendar/v3/calendars/{id}/events"
# entries that aren't Magic events: other games, days off, the shops' streams
GCAL_NOT_MAGIC = re.compile(r"flesh\s*(?:and|&)\s*blood|\bfab\b|silver\s*age|armory|ポケモン|ポケカ|ワンピース|遊戯王|デュエマ|"
                            r"デュエル・?マスターズ|ヴァンガード|ロルカナ|lorcana|ガンダム|ユニオンアリーナ|定休|休業|休み|holiday|closed|"
                            r"配信|youtube|生放送|誕生日|の日$", re.I)
GCAL_MAGIC = re.compile(r"プレリリース|ドラフト|シールド|統率者|コマンダー|PWS|FNM|フライデーナイト|プレインズウォーカー|ショーダウン|"
                        r"magic|mtg|マジック|杯|大会|トーナメント|予選|commander|draft|sealed|prerelease|showdown|league|リーグ", re.I)


def gcal_text(html):
    """A Google Calendar description as plain lines (it may be HTML or plain text)."""
    t = re.sub(r"<br\s*/?>|</p>|</div>", "\n", html or "", flags=re.I)
    t = htmllib.unescape(re.sub(r"<[^>]+>", "", t))
    return unicodedata.normalize("NFKC", t)


def gcal_name(summary):
    """'コマンダー交流会甘口/Commander Social Gathering' -> 'コマンダー交流会甘口': the Japanese half of a two-language
    title (a shop's note after the English half, 【遅割適用イベント】, goes with it)."""
    s = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", summary or "")).strip()
    m = re.fullmatch(r"(.*[^\x00-\x7f].*?)\s*/\s*[\x00-\x7f]+(?:【[^】]*】)?", s)
    return m.group(1).strip() if m else s


def gcal_fee(text):
    """The fee on a description's 参加費 / Entry fee line: (fee, fee_to), fee_to when it gives two
    (4000円もしくは5000円, the pack language deciding)."""
    m = re.search(r"(?:参加費|entry\s*fee)\s*[:：]?\s*([^\n]{1,60})", text, re.I)
    if not m:
        return None, None
    line = m.group(1)
    fees = sorted({int((a or b).replace(",", "")) for a, b in YEN_RE.findall(line.replace("￥", "¥"))})
    if not fees:
        return yen_of(line), None
    return fees[0], (fees[-1] if len(fees) > 1 else None)


def parse_gcal(items, shop, today):
    out = []
    for it in items:
        start = (it.get("start") or {}).get("dateTime") or ""
        if it.get("status") == "cancelled" or not start:   # all-day entries are days off and notices
            continue
        summary, text = it.get("summary") or "", gcal_text(it.get("description"))
        if GCAL_NOT_MAGIC.search(summary) or not (GCAL_MAGIC.search(summary) or formats_in(summary) or re.search(r"フォーマット|format", text, re.I)):
            continue
        when = datetime.fromisoformat(start.replace("Z", "+00:00")).astimezone(JST)
        if when.date() < today:
            continue
        fm = re.search(r"(?:フォーマット|format)\s*[:：]\s*([^\n]{1,40})", text, re.I)
        fee, fee_to = gcal_fee(text)
        if fee is None:   # 1000円カオスドラフト: the title says it
            fee = yen_of(unicodedata.normalize("NFKC", summary))
        out.append({"d": when.date().isoformat(), "t": when.strftime("%H:%M"), "p": shop["p"], "c": shop["c"], "shop": "gcal",
                    "store": shop["store"], "name": gcal_name(summary), "url": shop["page"],
                    "f": formats_in(summary) or (formats_in(fm.group(1)) if fm else []), "fee": fee, "fee_to": fee_to})
    return out


def read_gcal(today, log, days=40):
    key = os.environ.get("GOOGLE_API_KEY", "")
    if not key:
        log("  gcal: no GOOGLE_API_KEY secret: the shops' Google Calendars are not read")
        return []
    events = []
    t0 = datetime.combine(today, datetime.min.time(), JST)
    for shop in GCAL_SHOPS:
        q = {"key": key, "singleEvents": "true", "orderBy": "startTime", "maxResults": "250", "timeZone": "Asia/Tokyo",
             "timeMin": t0.isoformat(), "timeMax": (t0 + timedelta(days=days)).isoformat()}
        try:
            data = json.loads(fetch(GCAL_API.format(id=urllib.parse.quote(shop["id"])) + "?" + urllib.parse.urlencode(q)))
        except Exception as e:   # never print the address: it carries the key
            log(f"  gcal {shop['store']}: {type(e).__name__} {getattr(e, 'code', '')}")
            continue
        got = parse_gcal(data.get("items", []), shop, today)
        log(f"  gcal {shop['store']}: {len(got)} Magic events of {len(data.get('items', []))} entries")
        events += got
    return events


# ---- calendar pictures (by hand): shops' X posts and MINT's schedule pages
MANUAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "manual_events.json")
# the events x_reader.py read automatically from the chosen accounts' pictures on X (kept in R2)
X_EVENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "x_events.json")
# what each hand-kept event may link to: for X, the post, or the shop's X account (where its
# calendars are) when the post's own link isn't known; for MINT, the store's schedule page
MANUAL_LINKS = {
    "x": re.compile(r"https://(?:x|twitter)\.com/[A-Za-z0-9_]{1,15}(?:/status/\d{1,20})?"),
    "mint": re.compile(r"https://mint-web\.jp/\?pid=\d{1,12}"),
    # CANTRIP's monthly schedule picture on its store page, read by x_reader.py (the owner's request, 2026-10-26)
    "cantrip": re.compile(r"https://cantripmtg\.com/pages/hachiojistore"),
    # the big conventions and premier events in Japan (MagicCon, BIG MAGIC's Players Convention, マジック大戦祭,
    # Magic Spotlight; the owner's request, 2026-12-12), kept by hand from their organisers' announcements and
    # linking to the event's own page: Wizards' (mtgfestivals.com, magic.wizards.com, mtg-jp.com), BIG MAGIC's,
    # or the organiser's page for マジック大戦祭 (cardbox.nextone-iga.co.jp)
    "con": re.compile(r"https://(?:[a-z0-9-]+\.mtgfestivals\.com|magic\.wizards\.com|mtg-jp\.com|ssl\.bigmagic\.net"
                      r"|mtg\.bigweb\.co\.jp|cardbox\.nextone-iga\.co\.jp)/[A-Za-z0-9_./?=&%-]{0,200}"),
}
# conventions are announced months ahead: they stay in the published file this many days ahead (shops' events: --days)
CON_DAYS = 400
# a convention's ticket shop: its link in "info" may go there as well as to MANUAL_LINKS["con"]
CON_BUY_LINK = re.compile(r"https://(?:checkout\.conventions\.leapevent\.tech|[a-z0-9-]+\.mtgfestivals\.com|ssl\.bigmagic\.net|livepocket\.jp|t\.livepocket\.jp)/[A-Za-z0-9_./?=&%-]{0,200}")
# a ticket's or a convention's sale status: on sale, few left, partly sold out, sold out, not on sale yet, sales over
CON_STATUS = ("ok", "few", "part", "out", "soon", "end")


def con_info(info):
    """A convention's details (shop "con", the owner's request of 2026-12-12: tap it for the prices and whether it is
    sold out), kept by hand in manual_events.json and checked here: the address, what is on, the tickets with their
    prices and sale status, the overall status, the ticket shop's link and the day it was all checked. Anything
    else is dropped; None when nothing is left."""
    if not isinstance(info, dict):
        return None
    txt = lambda v, n=200: v.strip()[:n] if isinstance(v, str) and v.strip() else None
    yen = lambda v: v if isinstance(v, int) and 0 <= v <= 1_000_000 else None
    out = {"addr": txt(info.get("addr"), 120), "s": info.get("s") if info.get("s") in CON_STATUS else None, "s_note": txt(info.get("s_note"), 120),
           "about": [x for x in (txt(a) for a in (info.get("about") or [])[:8] if isinstance(info.get("about"), list)) if x] or None,
           "note": txt(info.get("note"), 300), "checked": info.get("checked") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(info.get("checked") or "")) else None}
    buy = str(info.get("buy") or "")
    out["buy"] = buy if CON_BUY_LINK.fullmatch(buy) or MANUAL_LINKS["con"].fullmatch(buy) else None
    tickets = []
    for t in (info.get("tickets") or [])[:12] if isinstance(info.get("tickets"), list) else []:
        if not isinstance(t, dict) or not txt(t.get("n")):
            continue
        tk = {"n": txt(t["n"], 80), "fee": yen(t.get("fee")), "early": yen(t.get("early")),
              "early_to": t.get("early_to") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(t.get("early_to") or "")) else None,
              "s": t.get("s") if t.get("s") in CON_STATUS else None, "note": txt(t.get("note"), 120)}
        tickets.append({k: v for k, v in tk.items() if v is not None})
    out["tickets"] = tickets or None
    out = {k: v for k, v in out.items() if v is not None}
    return out or None


def read_manual(today, log):
    """The events read by hand from shops' calendar pictures (manual_events.json): posts on X
    (shop "x") and MINT's monthly schedule pages (shop "mint"), and those x_reader.py read
    automatically from the chosen accounts' pictures on X (x_events.json). An entry that doesn't
    hold together (a date, a time, a prefecture, a link of its kind) is left out."""
    rows = []
    for path in (MANUAL, X_EVENTS):
        try:
            with open(path, encoding="utf-8") as f:
                rows += [dict(r, auto=path == X_EVENTS) for r in json.load(f).get("events", [])]
        except (FileNotFoundError, ValueError):
            pass
    out = []
    for r in rows:
        shop = r.get("shop") or "x"
        url = str(r.get("url") or "").replace("https://twitter.com/", "https://x.com/")
        url = url if shop in ("mint", "con") else url.split("?")[0]
        ok = (shop in MANUAL_LINKS and MANUAL_LINKS[shop].fullmatch(url)
              and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(r.get("d") or "")) and re.fullmatch(r"(\d{1,2}:\d{2})?", str(r.get("t") or ""))
              and isinstance(r.get("p"), int) and 1 <= r["p"] <= 47 and r.get("store") and r.get("name"))
        if not ok:
            log(f"  manual: left out {json.dumps(r, ensure_ascii=False)[:160]}")
            continue
        fs = [f for f in (r.get("f") or []) if f in FORMAT_JA] or formats_in(r["name"])
        fee = r.get("fee") if isinstance(r.get("fee"), int) and r["fee"] >= 0 else None
        fee_to = r.get("fee_to") if fee is not None and isinstance(r.get("fee_to"), int) and r["fee_to"] > fee else None
        e = {"d": r["d"], "t": r.get("t") or "", "p": r["p"], "c": r.get("c") or "", "shop": shop,
             "store": r["store"], "name": r["name"], "url": url, "f": fs, "fee": fee, "fee_to": fee_to,
             "a": str(r.get("a") or "")[:12]}
        if shop == "con":   # a convention: when its day ends, and its details (con_info())
            e["t_to"] = r.get("t_to") if re.fullmatch(r"\d{1,2}:\d{2}", str(r.get("t_to") or "")) else ""
            e["info"] = con_info(r.get("info"))
        # an event read automatically (x_events.json) gives way to the same event checked by hand
        if r["auto"] and any(same_event(e, m) for m in out if not m.get("auto")):
            continue
        out.append(dict(e, auto=True) if r["auto"] else e)
    return out


def hand_kept(e):
    return any(link.fullmatch(e.get("url", "")) for link in MANUAL_LINKS.values())


def store_key(name):
    """A store's name for matching across sources: 'MINTGAMESMTG店' and 'GAMES MTG店' alike."""
    k = re.sub(r"\s+", "", unicodedata.normalize("NFKC", name)).lower()
    return re.sub(r"店$", "", re.sub(r"^(mint|ミント)", "", k))


def minutes(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def same_event(a, b):
    """The same store's event on the same day: the same start, or starts within 30 minutes and a
    format in common (a shop's picture may give the start where Tonamel gives the doors)."""
    if a["d"] != b["d"] or store_key(a["store"]) != store_key(b["store"]):
        return False
    if a["t"] == b["t"]:
        return True
    return bool(a["t"] and b["t"] and abs(minutes(a["t"]) - minutes(b["t"])) <= 30 and set(a.get("f") or []) & set(b.get("f") or []))


def twin_of(e, others):
    """The entry among others that is this same event, one with a format in common first. A shop's own
    calendar lists several events at the same hour (a draft and Legacy at 19:00), so with one of its
    entries, two that name different formats are two events."""
    f = set(e.get("f") or [])
    same = [o for o in others if same_event(e, o)
            and not ("gcal" in (e["shop"], o["shop"]) and f and o.get("f") and not f & set(o["f"]))]
    return next((o for o in same if f & set(o.get("f") or [])), same[0] if same else None)


def tidy(events):
    """One entry per event, sorted by day and start time. An event read by hand from a picture
    that a shop also lists on Tonamel (or another read source, its own Google Calendar too) keeps
    that entry instead: its own page, with the details (the owner's request, 2026-10-25); an event
    from a shop's Google Calendar that Tonamel also lists keeps Tonamel's."""
    read = {}
    for e in events:
        if not hand_kept(e):
            read.setdefault((e["d"], store_key(e["store"])), []).append(e)
    seen, unique = set(), []
    for e in sorted(events, key=lambda e: (e["d"], e["t"] or "99:99", e["p"], e["store"], e["name"])):
        k = (e["d"], e["t"], e["shop"], e["store"], e["name"])
        others = read.get((e["d"], store_key(e["store"])), [])
        twin = twin_of(e, others) if hand_kept(e) else None
        # a shop's own calendar gives way to the same event on Tonamel (its own page, with the details)
        if e["shop"] == "gcal":
            twin = twin_of(e, [o for o in others if o["shop"] != "gcal"])
        if twin and e.get("fee") is not None and (twin.get("fee") is None or twin["shop"] == "gcal" and hand_kept(e)):
            # the picture's fee, where Tonamel gives none, and over a shop calendar's (a repeating entry's
            # notes can be older than the month's picture)
            twin["fee"], twin["fee_to"] = e["fee"], e.get("fee_to")
        if k in seen or twin:
            continue
        seen.add(k)
        unique.append(e)
    for e in unique:   # no empty fields in the file
        e.pop("auto", None)
        e["a"] = e.get("a") or store_area(e["shop"], e["store"])
        for x in ("f", "fee", "fee_to", "a", "t_to", "info"):
            if e.get(x) is None or e.get(x) == [] or e.get(x) == "":
                e.pop(x, None)
    return unique


def write(path, data, log):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    log(f"Wrote {len(data['events'])} events to {path} ({os.path.getsize(path) // 1024} KB)")


def keep(e, first, last):
    if e.get("shop") == "con":         # a convention: kept from its announcement, up to CON_DAYS ahead
        last = max(last, (datetime.fromisoformat(first) + timedelta(days=CON_DAYS)).date().isoformat())
    if not (first <= e["d"] <= last) or not e["name"]:
        return False
    if "[毎日開催]" in e["name"]:      # Hareruya's standing daily league, on every day of every store
        return False
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--days", type=int, default=35)
    ap.add_argument("--only", default="", help="comma-separated shops (for testing)")
    ap.add_argument("--manual-only", metavar="PUBLISHED", help="put manual_events.json into this published file; no shop is read")
    ap.add_argument("--fees", metavar="CACHE", help="Hareruya's fees: read and update this cache (hareruya_fees.json)")
    ap.add_argument("--fee-minutes", type=float, default=65, help="stop reading Hareruya's event pages this long after the start")
    ap.add_argument("--x-events", metavar="FILE", help="the events x_reader.py read from pictures on X (x_events.json)")
    args = ap.parse_args()
    if args.x_events:
        global X_EVENTS
        X_EVENTS = args.x_events
    log = lambda s: print(s, flush=True)
    started = time.time()
    today = datetime.now(JST).date()
    first, last = today.isoformat(), (today + timedelta(days=args.days)).isoformat()
    if args.manual_only:
        with open(args.manual_only, encoding="utf-8") as f:
            data = json.load(f)
        shops = [e for e in data.get("events", []) if not hand_kept(e) and keep(e, first, last)]
        if not shops:
            log("The published file has no shop events: nothing written.")
            sys.exit(1)
        got = [e for e in read_manual(today, log) if keep(e, first, last)]
        log(f"manual: {len(got)} events")
        write(args.out, {"updated": data.get("updated", ""), "sources": {**data.get("sources", {}), "manual": len(got)},
                         "events": tidy(shops + got)}, log)
        return
    readers = {"hareruya": read_hareruya, "amenity": read_amenity, "yellowsub": read_yellowsub, "tonamel": read_tonamel, "cardwings": read_cardwings,
               "gcal": read_gcal, "manual": read_manual}
    only = [s for s in args.only.split(",") if s]
    events, sources = [], {}
    for shop, reader in readers.items():
        if only and shop not in only:
            continue
        t0 = time.time()
        got = [e for e in reader(today, log) if keep(e, first, last)]
        sources[shop] = len(got)
        log(f"{shop}: {len(got)} events ({time.time() - t0:.0f} s)")
        events += got
    # the hand-kept events alone would replace every shop's: only with --only manual (testing)
    if not events or not any(n for shop, n in sources.items() if shop != "manual") and only != ["manual"]:
        log("No events from any shop's source: nothing written, so the published file stays.")
        sys.exit(1)
    if args.fees and sources.get("hareruya"):
        try:
            with open(args.fees, encoding="utf-8") as f:
                cache = json.load(f).get("fees", {})
        except (FileNotFoundError, ValueError):
            cache = {}
        cache = hareruya_fees(events, cache, today, log, started + args.fee_minutes * 60)
        with open(args.fees, "w", encoding="utf-8") as f:
            json.dump({"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fees": cache}, f, ensure_ascii=False, separators=(",", ":"))
    write(args.out, {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "sources": sources,
                     "events": tidy(events)}, log)


if __name__ == "__main__":
    main()
