"""Update the Pages snapshot using publicly displayed Taiwanese cinema listings."""
import base64
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import zlib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

from bs4 import BeautifulSoup

SITE = Path(__file__).resolve().parents[1] / "site"
BASE = "https://dandadany.github.io/anime_movie_screening/"
CENTURY = "https://ticket.centuryasia.com.tw/"
XIMEN = "https://ximen.centuryasia.com.tw/"
CHIN = "https://www.ccmovie.com.tw/"
AMBASSADOR = "https://www.ambassador.com.tw/"
AT = "https://www.atmovies.com.tw/showtime/"
TZ = timezone(timedelta(hours=8))
TODAY = datetime.now(TZ).date().isoformat()
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
TIME = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
BRANCHES = {
    "ximen": ("喜樂時代影城西門今日店", "臺北市", "臺北市萬華區峨眉街52號", 25.043803, 121.505399),
    "kaohsiung": ("喜樂時代影城高雄總圖店", "高雄市", "高雄市前鎮區林森四路189號", 22.609271, 120.302090),
}
SHIN_KONG_BRANCHES = {
    "新光影城台北獅子林": 1001, "新光影城台南西門": 1002, "新光影城台中中港": 1003,
    "新光影城桃園青埔": 1004, "新光影城台北天母": 1005,
}
SHIN_KONG_URL = "https://www.skcinemas.com/Sessions/Sessions?cinemaId="
SHIN_KONG_SNAPSHOT_PREFIX = "zlib:"
SHIN_KONG_SNAPSHOT_MAX_BYTES = 1_000_000
# Short editorial summaries. New movies can use the linked cinema's factual credits.
NOTES = {
    "同級生：十週年重映": "草壁在放學後的教室撞見獨自練唱的佐条。一場校園合唱練習，拉近兩個性格相異的高中生。",
    "樂園追放 心之共鳴": "西元 2400 年，許多人將意識移往虛擬世界「迪瓦」。搜查官安吉拉的叛變，讓這個數位社會出現新的裂痕。",
    "名偵探柯南 第30號殺人事件": "一張新版萬圓鈔票，把柯南和服部平次帶進一樁橫跨長野與大阪的偽鈔疑案。",
    "致遙不可及彼方的你": "轉學到離島的和希，在海灣救起一名陌生少女。她的來歷，牽動了島上的神隱傳說。",
    "歡迎來到朵莉之家": "為了挽回人氣，網紅瑪莉亞公主與男友走進製偶師的宅邸。一場探訪，在臺灣手繪動畫的奇幻世界裡逐漸變調。",
    "Jim Queen：肌情四射": "健身網紅 Jim 的世界一夕崩解。他與新夥伴穿梭巴黎夜色，尋找一帖傳說中的解藥。",
    "劇場版 來自深淵：覺醒的神秘": "莉可與雷古一行人深入阿比斯，向深界七層前進。新的同行者和未知的生物，改變了這趟探窟之旅。",
    "庫洛魔法使 劇場版：被封印的卡片": "小櫻和小狼在友枝町重逢，原本準備登台的校園舞台，因為一張神祕卡片而陷入危機。",
    "歡迎光臨魔法秘境": "少女與母親誤闖女巫的世界。面對突然出現的魔法，她們得重新認識彼此。",
    "戴帽子的貓": "戴著紅白高帽的怪貓登上大銀幕，將蘇斯博士筆下的想像力與惡作劇帶進普通孩子的日常。",
    "憤怒鳥玩電影3：全家總動員": "《憤怒鳥玩電影》系列的第三部動畫長片，熟悉的鳥兒與綠豬再度登上大銀幕。",
    "劇場版 藥師少女的獨語 亡妃的秘寶": "藥師貓貓在系列首部原創劇場版中遇上亡妃留下的謎團，從宮廷線索追尋傳聞中的寶物。",
    "神隱少女": "千尋與父母誤闖神明的世界。為了帶父母回家，她在湯屋裡開始工作，也逐漸記起自己的名字。",
}
movies, cinemas, screenings, aliases = {}, {}, {}, {}


def web_url(url):
    return url if url and urlsplit(url).scheme in ("http", "https") else ""


def request(url, *, timeout=25, attempts=3, data=None):
    parts = urlsplit(url)
    uri = urlunsplit(parts._replace(path=quote(parts.path, safe="/%:@+")))
    req = Request(uri, data=data, headers={"User-Agent": "Animovieinfo/1.0 (public cinema listings)"})
    for attempt in range(attempts):
        try:
            with urlopen(req, timeout=timeout) as response:
                return response.read()
        except OSError as exc:
            if attempt == attempts - 1 or (isinstance(exc, HTTPError) and exc.code not in (408, 500, 502, 503, 504)):
                raise
            time.sleep(2 ** attempt)


def soup(url, **options):
    return BeautifulSoup(request(url, **options), "html.parser", from_encoding="utf-8")


def key(title):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", title).casefold()).replace("十週年", "10週年").replace("神祕", "神秘")


def film_kind(genres):
    labels = {label.strip().casefold() for label in genres if label.strip()}
    if any("動畫" in label or label == "animation" for label in labels):
        return "anime"
    if not labels - {"其他", "其他類型", "未分類", "未標示", "other", "-", "--", "無"}:
        return None
    if labels & {"concert", "livestream", "sport", "sports"} or any(
        word in label for label in labels - {"演唱會電影"} for word in ("演唱會", "直播", "賽事")
    ):
        return None
    return "movies"


def movie(title, release, poster, source, genres=None, kind="anime"):
    date.fromisoformat(release)
    slug = aliases.get(key(title), key(title))
    if kind == "movies":
        slug = "movies:" + slug
    mid = hashlib.sha256(slug.encode()).hexdigest()[:12]
    if mid not in movies:
        movies[mid] = dict(id=mid, title=title, releaseDate=release, posterSource=web_url(poster),
                           sourceUrl=web_url(source), genres=genres or ["動畫"], kind=kind, runtime=None,
                           description=NOTES.get(title, ""), poster="")
    return movies[mid]


def session(m, cid, day, time, version, source, room=""):
    date.fromisoformat(day)
    if not TIME.fullmatch(time) or not web_url(source):
        return
    version = version or "版本未標示"
    record = dict(movieId=m["id"], cinemaId=cid, date=day, time=time, version=version, sourceUrl=source, auditorium=room)
    screenings[m["id"], cid, day, time, version, room] = record


def cinema_city(place):
    city = place.get("city") or ("花蓮縣" if (place.get("address") or "").startswith("花蓮市") else "縣市未標示")
    return city.replace("台", "臺")


def reference():
    catalogue = json.loads(request(BASE + "data/movie_discovery.json"))
    schedule = json.loads(request(BASE + "data/locations.geojson"))
    by_title = {}
    for item in catalogue["movies"]:
        title = item["title"]
        for alias in item.get("aliases", []):
            aliases[key(alias)] = key(title)
        if not item["target_date"]:
            continue
        m = movie(title, item["target_date"], urljoin(BASE, item["poster_url"]) if item.get("poster_url") else "",
                  BASE + f'movie-{item["id"]}.html')
        m["posterCreditUrl"] = web_url(item.get("poster_source_url"))
        by_title[title] = m
    for title, days in schedule["movie_features_by_date"].items():
        m = by_title[title]
        for day, features in days.items():
            for feature in features:
                p = feature["properties"]
                if p["show_date"] != day:
                    raise ValueError("Mismatched schedule dates")
                cid = "ref-" + str(p["location_id"])
                lng, lat = feature["geometry"]["coordinates"]
                cinemas[cid] = dict(id=cid, name=p["location_name"], city=cinema_city(p),
                                    brand=p["chain_name"], lat=lat, lng=lng, address=p.get("address", ""),
                                    sourceUrl=web_url(p.get("official_url")) or web_url(p["location_url"]))
                for s in p["showtimes"]:
                    fmt = s.get("format") or ""
                    if key(fmt) in {key(title), key(m["title"])}:
                        fmt = ""
                    session(m, cid, day, s["time"], fmt or s.get("language"),
                            s.get("booking_url") or p.get("crawl_url") or p["location_url"], s.get("auditorium") or "")
    return schedule["updated_at"]


def century_dated_showtimes(base, code, program, day):
    # This is the read-only request made by the public film page's date selector.
    params = urlencode({"ProgramID": program, "Date": day, "Location": "", "CodeControl": ""})
    endpoint = base + "ImportOldMovieWeb/ajax/Program_ShowMovieTime.ashx"
    groups = json.loads(request(endpoint, data=params.encode(), timeout=8, attempts=1))
    if not isinstance(groups, list):
        raise ValueError("Expected a list of showtime groups")
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("mytime"), list):
            continue
        for item in group["mytime"]:
            if not isinstance(item, dict):
                continue
            clock, link = item.get("ShowTime"), item.get("Url")
            if not isinstance(clock, str) or not TIME.fullmatch(clock) or not isinstance(link, str):
                continue
            query = parse_qs(urlsplit(link).query)
            if (query.get("siteid", [""])[0].lower() == code
                    and query.get("date") == [f"{day} {clock}"]):
                yield clock, str(group.get("progsubid") or ""), str(group.get("RoomName") or "")


def ximen_screenings(cid):
    listing = soup(XIMEN + "Movie_Info.aspx", timeout=12, attempts=2)
    links = listing.select("#ContentPlaceHolder1_movie_poster a.mosaic-overlay[href]")
    if not links:
        return False
    # Special screenings can move to the upcoming list before their show date.
    latest = (date.fromisoformat(TODAY) + timedelta(days=14)).isoformat()
    for link in listing.select("#ContentPlaceHolder1_movie_new_poster a.mosaic-overlay[href]"):
        release = link.select_one("p")
        if release and TODAY <= release.get_text(strip=True) <= latest:
            links.append(link)
    films = {}
    for link in links:
        url = urljoin(XIMEN, link["href"])
        if url.startswith(XIMEN + "Movie_Info_detail.aspx?programid="):
            films[url] = link.parent.select_one("img[src]")
    complete = True
    count = 0
    for url, poster in films.items():
        try:
            page = soup(url, timeout=8, attempts=1)
        except OSError as exc:
            print(f"::warning::Ximen film unavailable at {url}: {exc}", file=sys.stderr)
            complete = False
            if isinstance(exc, HTTPError) and exc.code in (401, 403, 429, 451):
                break
            continue

        def field(name):
            element = page.select_one("#ContentPlaceHolder1_" + name)
            return element.get_text(strip=True) if element else ""

        title, release = field("MovieName"), field("ReleaseDate")
        genres = re.split("[,、，/]", field("FilmClass"))
        kind = film_kind(genres)
        if not kind:
            continue
        if not title or not DATE.fullmatch(release):
            complete = False
            continue
        image = urljoin(XIMEN, poster["src"]) if poster else ""
        try:
            m = movie(title, release, image, url, genres, kind)
        except ValueError:
            complete = False
            continue
        m.update(sourceUrl=url, genres=genres, posterCreditUrl=url,
                 originalTitle=field("MovieName2"), director=field("Director"))
        if image:
            m["posterSource"] = image
        duration = re.fullmatch(r"(\d+)時(\d+)分", field("ShowTimes"))
        if duration:
            m["runtime"] = int(duration[1]) * 60 + int(duration[2])
        selected = page.select_one("#UserSelectDate li.tickets_date_ing .tdd_d")
        day = selected.get("value", "").replace("/", "-") if selected else ""
        if not DATE.fullmatch(day) or day < TODAY:
            continue
        try:
            selected_date = date.fromisoformat(day)
        except ValueError:
            complete = False
            continue
        displayed = re.fullmatch(r"(\d{1,2})/(\d{1,2})", selected.get_text(strip=True))
        date_matches = displayed and (int(displayed[1]), int(displayed[2])) == (
            selected_date.month, selected_date.day)
        for group in page.select(".tickets_date_csbox"):
            label = group.select_one(".tickets_date_cs")
            room, _, version = (label.get_text(" ", strip=True) if label else "").rpartition(" ")
            for item in group.select(".tickets_date_cts li"):
                clock = item.get_text(strip=True)
                if not TIME.fullmatch(clock):
                    continue
                if not item.has_attr("onclick"):
                    # The branch page also publishes plain times without a booking link.
                    if room and version and clock >= "06:00" and date_matches:
                        session(m, cid, day, clock, version, url, room)
                        count += 1
                    continue
                # Read the published date and branch from the markup without opening the booking link.
                match = re.search(r"window\.open\('([^']+)'", item["onclick"])
                if not match:
                    continue
                query = parse_qs(urlsplit(match[1]).query)
                if query.get("siteid", [""])[0].lower() == "ximen" and query.get("date") == [f"{day} {clock}"]:
                    session(m, cid, day, clock, version, url, room)
                    count += 1
    print(f"Ximen public programme: {len(films)} films, {count} verified screenings")
    return complete and count > 0


def century():
    unavailable = set()
    tomorrow = (date.fromisoformat(TODAY) + timedelta(days=1)).isoformat()
    for code, (name, city, address, lat, lng) in BRANCHES.items():
        base = XIMEN if code == "ximen" else CENTURY + code + "/"
        cid = "century-" + code
        cinemas[cid] = dict(id=cid, name=name, city=city, address=address, lat=lat, lng=lng,
                            brand="喜樂時代影城", sourceUrl=base)
        try:
            if code == "ximen":
                if not ximen_screenings(cid):
                    print("::warning::Ximen public programme incomplete", file=sys.stderr)
                    unavailable.add(cid)
                continue
            listing = soup(base + "movie_info.aspx", timeout=12, attempts=2)
        except OSError as exc:
            print(f"::warning::Century Asia listing unavailable at {base}: {exc}", file=sys.stderr)
            unavailable.add(cid)
            continue
        rows = listing.select(".mls_left")
        if not rows:
            print(f"::warning::Century Asia has no film list at {base}", file=sys.stderr)
            unavailable.add(cid)
            continue
        seen = set()
        next_day_films = []
        for row in rows:
            label = row.select_one(".mls_left_c_t")
            if not label:
                continue
            genres = re.split("[,、，/]", re.split("[:：]", label.get_text(strip=True), 1)[-1])
            kind = film_kind(genres)
            date_label = row.select_one(".mls_left_c_d")
            release = DATE.search(date_label.get_text()) if date_label else None
            if not kind or not release:
                continue
            url = urljoin(base, row.a["href"])
            if url in seen:
                continue
            seen.add(url)
            title = row.select_one(".mls_left_c_fc").get_text(strip=True)
            poster = urljoin(base, row.select_one(".mls_left_i img")["src"])
            m = movie(title, release[0], poster, url, genres, kind)
            m.update(sourceUrl=url, genres=genres, posterSource=poster, posterCreditUrl=url)
            try:
                page = soup(url, timeout=12, attempts=2)
            except OSError as exc:
                print(f"Century Asia film details unavailable at {url}: {exc}", file=sys.stderr)
                continue
            program = parse_qs(urlsplit(url).query).get("ProgramID", [""])[0]
            if program.isdigit() and page.select_one(f'.movie_timetable li input[value="{tomorrow}"]'):
                next_day_films.append((m, url, program))
            details = page.select_one(".movie_news_cts")
            metadata = details.get_text(" ", strip=True) if details else ""
            duration = re.search(r"片長：\s*([1-9]\d*)\s*分鐘", metadata)
            if duration:
                m["runtime"] = int(duration[1])
            english = page.select_one(".movie_news_fce")
            if english:
                m["originalTitle"] = english.get_text(strip=True)
            director = re.search("導演：(.+?) 演員：", metadata)
            if director:
                m["director"] = director[1].strip()
            for group in page.select(".movie_timetable_select"):
                labels = [el.get_text(strip=True) for el in group.select(".mts_t")]
                for link in group.select("a[href]"):
                    query = parse_qs(urlsplit(link["href"]).query)
                    stamp = query.get("date", [""])[0]
                    if len(labels) >= 3 and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", stamp):
                        if query.get("siteid", [""])[0].lower() != code:
                            continue
                        session(m, cid, *stamp.split(), labels[1], url, labels[2])
        if not any(row["cinemaId"] == cid and row["date"] >= TODAY for row in screenings.values()):
            recovered = 0
            for m, url, program in next_day_films:
                try:
                    for clock, version, room in century_dated_showtimes(base, code, program, tomorrow):
                        session(m, cid, tomorrow, clock, version, url, room)
                        recovered += 1
                except (OSError, ValueError) as exc:
                    print(f"Century Asia next-day showtimes unavailable at {url}: {exc}", file=sys.stderr)
                    if isinstance(exc, HTTPError) and exc.code in (401, 403, 429, 451):
                        break
            if recovered:
                print(f"Century Asia recovered {recovered} next-day showtimes at {base} for {tomorrow}")
                continue
            print(f"::warning::Century Asia has no current public screenings at {base}", file=sys.stderr)
            unavailable.add(cid)
    return unavailable


def chin_chin():
    listing_url = CHIN + "product.php?_path=product_list&lan_id=1&language=zh-TW&page=1&upid=32"
    schedule_url = CHIN + "product.php?_path=product_showtimes&all=1"
    cid = "ref-70"
    cinemas[cid] = dict(id=cid, name="親親影城", city="臺中市", brand="親親影城", address="臺中市北區北屯路14號",
                        lat=24.1603157, lng=120.6921689, sourceUrl=CHIN)
    try:
        items = soup(schedule_url, timeout=12, attempts=2).select(".showtime-item")
        listing = soup(listing_url, timeout=12, attempts=2).select("a.list")
    except OSError as exc:
        print(f"::warning::Chin Chin schedule or listing unavailable: {exc}", file=sys.stderr)
        return {cid}
    if not listing or not items:
        print(f"::warning::Chin Chin programme unavailable: {len(listing)} listing entries, "
              f"{len(items)} schedule entries", file=sys.stderr)
        return {cid}
    links = {urljoin(CHIN, a["href"]): None for a in listing if "product_detail" in a.get("href", "")}
    for row in items:
        poster_link = row.select_one(".poster-img[href]")
        if poster_link:
            links[urljoin(CHIN, poster_link["href"])] = row
    for url, row in links.items():
        try:
            page = soup(url, timeout=12, attempts=2)
        except OSError as exc:
            print(f"Chin Chin film details unavailable at {url}: {exc}", file=sys.stderr)
            continue
        fields = page.select_one(".movie_detail")
        if not fields:
            continue
        genre_field = re.search(r"類型：\s*(.+?)\s*片長：", fields.get_text(" ", strip=True))
        genres = re.split(r"[、,，/]+", genre_field[1].strip()) if genre_field else []
        kind = film_kind(genres)
        if not kind:
            continue
        title = page.select_one(".ch_title").get_text(strip=True)
        release = DATE.search(fields.get_text())
        if not release:
            continue
        poster = urljoin(CHIN, page.select_one(".ipbox_detail_bpic img")["src"])
        m = movie(title, release[0], poster, url, genres, kind)
        m.update(releaseDate=release[0], sourceUrl=url, genres=genres, posterSource=poster, posterCreditUrl=url)
        length = re.search(r"片長：\s*([1-9]\d*)\s*分鐘", fields.get_text(" ", strip=True))
        if length:
            m["runtime"] = int(length[1])
        if row:
            for pane in row.select(".tab-pane"):
                day = pane.select_one(".dateDisplay")
                if not day:
                    continue
                for times in pane.select(".movie_showtimes"):
                    version = times.find_previous_sibling(class_="dateMovie")
                    for el in times.select(".sky_word .info"):
                        t = el.get_text(strip=True)
                        # Early-morning shows may belong to the next calendar day.
                        if TIME.fullmatch(t) and t >= "06:00":
                            session(m, cid, day.get_text(strip=True), t, version.get_text(strip=True) if version else "", schedule_url + "#" + row["id"])
    return set()


def ambassador(master):
    try:
        listing = soup(AMBASSADOR + "home/MovieList")
    except OSError as exc:
        print(f"::warning::Ambassador programme unavailable: {exc}", file=sys.stderr)
        return False
    links = listing.select(".movie-list a[href*='MovieContent']:not(.poster)")
    if not links:
        raise ValueError("Cannot read Ambassador's programme")
    cinema_map = {p["source_location_code"]: p for p in master["locations"]
                  if p["active"] and p.get("latitude") and "國賓" in p["location_name"]}
    until = (date.fromisoformat(TODAY) + timedelta(days=14)).isoformat()
    def fetch(link):
        url = urljoin(AMBASSADOR, link["href"])
        try:
            return soup(url, timeout=12, attempts=2)
        except OSError as exc:
            print(f"Ambassador film details unavailable at {url}: {exc}", file=sys.stderr)
            return None

    jobs = []
    # Two concurrent read-only requests keep the chain-wide scan bounded.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for link, page in zip(links, pool.map(fetch, links)):
            if page is None:
                continue
            fields = page.select("#movie-info .note")
            genres = next((el.get_text(strip=True).partition("：")[2] for el in fields if "影片類型：" in el.get_text()), "")
            genres = re.split(r"[、,，/]+", genres)
            kind = film_kind(genres)
            if not kind:
                continue
            raw_date = next((el.get_text(strip=True).partition("：")[2] for el in fields if "上映日期：" in el.get_text()), "")
            if not DATE.fullmatch(raw_date.replace("/", "-")):
                continue
            url = urljoin(AMBASSADOR, link["href"])
            title = re.sub(r"^[（(][^）)]*(?:特別場|VISION)[）)]", "", link.get_text(strip=True))
            art = link.find_previous("a", class_="poster").img["src"]
            m = movie(title, raw_date.replace("/", "-"), urljoin(AMBASSADOR, art), url, genres, kind)
            english = link.find_parent("h6")
            if english and (subtitle := english.find_next_sibling()):
                if subtitle.name == "p":
                    m.setdefault("originalTitle", subtitle.get_text(strip=True))
            length = next((re.search(r"[1-9]\d*", el.get_text(strip=True)) for el in fields
                           if "片長" in el.get_text() or "片　長" in el.get_text()), None)
            if length:
                m.setdefault("runtime", int(length[0]))
            m.setdefault("posterCreditUrl", url)
            bg = page.select_one(".movie-img[style]")
            if bg:
                match = re.search(r"url\(['\"]?(https://[^)'\"]+)", bg["style"])
                if match:
                    m.update(backdropSource=match[1], backdropCreditUrl=url)
            selections = page.select("#search-bar-page ul.scrollbar a[href*='MovieContent']")
            dates = {urljoin(AMBASSADOR,a["href"]) for a in selections
                     if TODAY <= parse_qs(urlsplit(a["href"]).query).get("DT", [""])[0].replace("/", "-") <= until}
            jobs.extend((m, detail, page if detail == url else None) for detail in sorted(dates | {url}))

    def fetch_date(job):
        m, detail, page = job
        if page is None:
            try:
                page = soup(detail, timeout=10, attempts=1)
            except OSError as exc:
                print(f"Ambassador dated schedule unavailable at {detail}: {exc}", file=sys.stderr)
        return m, detail, page

    with ThreadPoolExecutor(max_workers=2) as pool:
        for m, detail, dated_page in pool.map(fetch_date, jobs):
            if dated_page is None:
                continue
            # Theater links always target today's theater page, even on a future movie schedule.
            chosen = dated_page.select_one("#search-bar-page .has-submenu > a[href*='MovieContent']")
            if not chosen:
                continue
            selected_date = re.search(r"\d{4}/\d{2}/\d{2}", chosen.get_text(strip=True))
            if not selected_date or selected_date[0] != parse_qs(urlsplit(detail).query).get("DT", [""])[0]:
                continue
            day = selected_date[0].replace("/", "-")
            for box in dated_page.select(".theater-list .theater-box"):
                a = box.select_one("h3 a[href*='Showtime']")
                if not a:
                    continue
                source = urljoin(AMBASSADOR, a["href"])
                params = parse_qs(urlsplit(source).query)
                place = cinema_map.get(params["ID"][0])
                if not place:
                    continue
                cid = "ref-" + str(place["id"])
                cinemas[cid] = dict(id=cid,name=a.get_text(strip=True), city=cinema_city(place),
                                    brand="國賓影城", address=place["address"], lat=place["latitude"], lng=place["longitude"],
                                    sourceUrl=source.split("&DT=")[0])
                for group in box.select("ul.seat-list"):
                    version = group.find_previous_sibling(class_="tag-seat")
                    match = re.match(r"[（(]([^）)]+)", version.get_text(strip=True)) if version else None
                    for clock in group.select("h6"):
                        room = clock.find_next_sibling("p")
                        label = room.select_one(".info") if room else None
                        session(m,cid,day,clock.get_text(strip=True),match[1] if match else "",detail,
                                label.get_text(strip=True) if label else "")
    return True


# ShowTimes labels this cinema release and its special screenings as concerts.
SHOWTIMES_CONCERT_FILMS = {
    13225: "五月天 5525 大電影：昨日重現",
    13293: "五月天 5525 大電影：昨日重現 螢光同樂場",
    13263: "五月天 5525 大電影：昨日重現 嗨唱場",
    13257: "五月天 5525 大電影：昨日重現 跨年中控手燈場",
}


def showtimes_genres(program_id, title, genres):
    if SHOWTIMES_CONCERT_FILMS.get(program_id) == title:
        return ["演唱會電影" if label in {"concert", "演唱會"} else label for label in genres]
    return genres


def showtimes_cinemas(master):
    host = "https://www.showtimes.com.tw"
    try:
        raw = request("https://capi.showtimes.com.tw/4/app/bootstrap")
    except OSError as exc:
        print(f"::warning::ShowTimes feed unavailable: {exc}", file=sys.stderr)
        if isinstance(exc, HTTPError) and exc.code in (403, 451):
            return False
        return showtimes_site(master, host)
    feed = json.loads(raw)["payload"]
    programs = {}
    known = {(m["kind"], aliases.get(key(m["title"]), key(m["title"]))): m for m in movies.values()}
    genre_labels = {
        "action": "動作", "adventure": "冒險", "animation": "動畫", "biography": "傳記",
        "comedy": "喜劇", "crime": "犯罪", "documentary": "紀錄片", "domestic": "國片",
        "drama": "劇情", "family": "家庭", "fantasy": "奇幻", "history": "歷史",
        "horror": "恐怖", "music": "音樂", "mystery": "懸疑", "romance": "愛情",
        "science fiction": "科幻", "thriller": "驚悚", "war": "戰爭",
    }
    for item in feed["programs"]:
        # Language and special-event variants carry separate programme IDs.
        title = re.sub(r"\s*(?:[（(](?:國語|日語|英語)版[）)]|粉絲特典場|特別場)$", "", item["name"]).strip()
        canonical = aliases.get(key(title), key(title))
        genres = showtimes_genres(item["id"], title, item.get("genres") or [])
        kind = film_kind(genres)
        if ("anime", canonical) in known:
            kind = "anime"
        if not kind:
            continue
        m = known.get((kind, canonical))
        if not m:
            release = (item.get("availableAt") or "")[:10]
            if not DATE.fullmatch(release):
                continue
            url = f"{host}/programs/{item['id']}/"
            poster = (item.get("coverImagePortrait") or {}).get("url")
            translated = [genre_labels.get(g, g) for g in genres]
            m = movie(title, release, poster, url, translated, kind)
            known[kind, canonical] = m
        m["originalTitle"] = m.get("originalTitle") or item.get("nameAlternative")
        m["runtime"] = m.get("runtime") or (item.get("duration") or 0) // 60
        m["director"] = m.get("director") or "、".join((item.get("meta") or {}).get("directors") or [])
        m["posterCreditUrl"] = m.get("posterCreditUrl") or m["sourceUrl"]
        programs[item["id"]] = m

    locations = {str(p["source_location_code"]): p for p in master["locations"]
                 if p["active"] and "秀泰" in p["location_name"] and p.get("latitude")}
    bundles = feed["eventsForCorporations"]
    if not locations.keys() & bundles.keys() or not programs:
        raise ValueError("Cannot match ShowTimes locations or programmes")
    for code, bundle in bundles.items():
        place = locations.get(code)
        if not place:
            continue
        cid = "ref-" + str(place["id"])
        url = f"{host}/cinemas/{code}/"
        rooms = {v["id"]: str(v.get("room") or "") for v in bundle["venues"]}
        for event in bundle["events"]:
            m = programs.get(event["programId"])
            if not m or event["status"] != "active" or str(event["corporationId"]) != code:
                continue
            start = datetime.fromisoformat(event["startedAt"].replace("Z", "+00:00"))
            if start.tzinfo is None:
                raise ValueError("ShowTimes event has no timezone")
            start = start.astimezone(TZ)
            if start.date().isoformat() < TODAY:
                continue
            cinemas[cid] = dict(id=cid, name=place["location_name"], brand="秀泰影城",
                                city=cinema_city(place), address=place["address"],
                                lat=place["latitude"], lng=place["longitude"], sourceUrl=url)
            session(m, cid, start.date().isoformat(), start.strftime("%H:%M"),
                    (event.get("meta") or {}).get("format"), url, rooms.get(event["venueId"], ""))
    return True


def showtimes_site(master, host):
    locations = {p["source_location_code"]: p for p in master["locations"]
                 if p["active"] and "秀泰" in p["location_name"] and p.get("latitude")
                 and p.get("source_location_code")}
    start = date.fromisoformat(TODAY)
    dates = {f"{d.month}月{d.day}日週{'一二三四五六日'[d.weekday()]}": d.isoformat()
             for d in (start + timedelta(days=offset) for offset in range(15))}
    films = {key(m["title"]): m for m in sorted(movies.values(), key=lambda m: m["kind"] == "anime")}

    def public_page(path):
        url = host + path
        try:
            return soup(url, timeout=8, attempts=1)
        except OSError as exc:
            print(f"::warning::ShowTimes public page unavailable at {url}: {exc}", file=sys.stderr)
            return None

    cinema_paths = {code: f"/cinemas/{code}/" for code in locations}
    showing = []
    checked_branches = set()
    with ThreadPoolExecutor(max_workers=2) as pool:
        for code, page in zip(cinema_paths, pool.map(public_page, cinema_paths.values())):
            if page is None:
                continue
            for grid in page.select("article .seo-showtime-grid"):
                heading = grid.find_previous_sibling("h3")
                label = grid.find_previous_sibling("p")
                title_link = heading.find("a", href=True) if heading else None
                day = dates.get(label.get_text(strip=True)) if label else None
                if not day or not title_link or not re.fullmatch(r"/programs/\d+/", title_link["href"]):
                    continue
                showing.append((code, day, title_link["href"], title_link.get_text(strip=True), grid))

        unknown = {path for _, _, path, title, _ in showing
                   if aliases.get(key(title), key(title)) not in films}
        programs = {}
        for path, page in zip(sorted(unknown), pool.map(public_page, sorted(unknown))):
            if page is None:
                continue
            for block in page.select('script[type="application/ld+json"]'):
                try:
                    info = json.loads(block.get_text())
                except ValueError:
                    continue
                if not isinstance(info, dict) or info.get("@type") != "Movie":
                    continue
                title, release = info.get("name", ""), info.get("datePublished", "")
                genres = info.get("genre") or []
                genres = showtimes_genres(int(path.split("/")[2]), title,
                                          genres if isinstance(genres, list) else [genres])
                kind = film_kind(genres)
                if title and kind and DATE.fullmatch(release):
                    programs[path] = movie(title, release, info.get("image"), host + path, genres, kind)
                break

    for code, day, path, title, grid in showing:
        film = films.get(aliases.get(key(title), key(title))) or programs.get(path)
        if not film:
            continue
        place = locations[code]
        cid = "ref-" + str(place["id"])
        url = host + cinema_paths[code]
        cinemas[cid] = dict(id=cid, name=place["location_name"], brand="秀泰影城",
                            city=cinema_city(place), address=place["address"],
                            lat=place["latitude"], lng=place["longitude"], sourceUrl=url)
        for clock in grid.select("a .t"):
            time_text = clock.get_text(strip=True)
            version = clock.parent.select_one(".f")
            if TIME.fullmatch(time_text) and time_text >= "06:00":
                session(film, cid, day, time_text, version.get_text(strip=True) if version else "", url)
                checked_branches.add(code)
    print(f"ShowTimes public pages: {len(checked_branches)}/{len(locations)} branches with confirmed screenings")
    return bool(checked_branches) and checked_branches == locations.keys()


def chain_branch_key(name):
    # The directory and the location catalogue use different branch names.
    alternate = {"台中老虎城威秀": "MUVIE CINEMAS 台中TIGER CITY",
                 "林口三井OUTLET威秀影城": "林口MITSUI OUTLET PARK威秀影城",
                 "MUVIE CINEMAS台北松仁威秀": "MUVIE CINEMAS 台北松仁",
                 "台北新光影城": "新光影城台北獅子林", "台北天母新光影城": "新光影城台北天母",
                 "桃園新光影城": "新光影城桃園青埔", "台中新光影城": "新光影城台中中港",
                 "台南新光影城": "新光影城台南西門"}
    return key(alternate.get(name, name).removesuffix("影城").replace("臺", "台"))


def atmovies_chains(master, include_showtimes=False, include_chin=False):
    areas = {"02": "02", "033": "03", "035": "35", "037": "37", "038": "38",
             "044": "04", "045": "45", "055": "55", "066": "06", "077": "07", "089": "89"}
    chains = ("威秀", "MUVIE", "新光", "秀泰") if include_showtimes else ("威秀", "MUVIE", "新光")
    if include_chin:
        chains += ("親親影城",)
    century_ids = {"喜樂時代影城西門今日店": "ximen", "喜樂時代影城高雄總圖店": "kaohsiung"}
    branches = {chain_branch_key(p["location_name"]):p for p in master["locations"]
                if p["active"] and p["latitude"] and (p["location_name"] in century_ids
                                                     or any(t in p["location_name"] for t in chains))}
    menu = request(AT).decode("utf-8")
    choices = re.findall(r"""new Option\("([^"]+)"\);\s*NewOpt\[\d+\].value = '(\w+)'""", menu)
    branch_names = {"欣欣秀泰影城": "台北欣欣秀泰影城", "雲林北港秀泰": "北港秀泰影城",
                    "喜樂時代高雄總圖店": "喜樂時代影城高雄總圖店", "親親戲院": "親親影城"}
    # Taiwan release of this revival is independently confirmed in Vieshow's film detail.
    dawn = movie("來自深淵 深沉靈魂的黎明", "2026-11-13",
                 "https://www.unicornpopcorn.com.tw/ForVsWeb/upload/film/film_20261028024.jpg",
                 "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=9074")
    dawn.update(runtime=119, director="小島正幸", description="為了尋找母親，莉可與雷古、娜娜奇來到深界第五層，在那裡遇見黎明卿與他的女兒普魯修卡。", posterCreditUrl=dawn["sourceUrl"])
    tokyo = movie("東京教父", "2025-12-24",
                  "https://www.atmovies.com.tw/photo101/ftjp40388473/pl_ftjp40388473.jpg",
                  "https://www.vscinemas.com.tw/film/detail.aspx?id=4728")
    tokyo.update(runtime=91, director="今敏", originalTitle="Tokyo Godfathers",
                 posterCreditUrl="https://www.atmovies.com.tw/movie/ftjp40388473/")
    ptp = movie("PTP：永遠不滅", "2024-12-20",
                "https://www.atmovies.com.tw/photo101/fsjp72607742/pl_fsjp72607742.jpg",
                "https://www.vscinemas.com.tw/vsweb/film/detail.aspx?id=7639", ["紀錄片"], "movies")
    ptp.update(runtime=145, originalTitle="SUNRISE TO SUNSET", posterCreditUrl=ptp["sourceUrl"])
    below = movie("深淵之上", "2026-12-04",
                  "https://assets.showtimes.com.tw/images/dd67eb259cd82450d63ac2bc505a5454.jpg",
                  "https://www.showtimes.com.tw/programs/13201/", ["動作", "科幻", "驚悚"], "movies")
    below.update(runtime=87, originalTitle="ABOVE THE BELOW", director="伊卓瑞斯艾巴、馬丁歐文",
                 posterCreditUrl=below["sourceUrl"])
    films = {key(m["title"]): m for m in movies.values()}
    # Confirmed animation takes precedence if a source gives a title a conflicting category.
    films.update({key(m["title"]): m for m in movies.values() if m["kind"] == "anime"})
    for alias, canonical in aliases.items():
        if canonical in films:
            films[alias] = films[canonical]
    # A film can leave a catalogue while another cinema still shows it.
    for filename, kind in (("data.json", "anime"), ("movies-data.json", "movies")):
        previous = previous_snapshot(filename)
        if not previous:
            continue
        active = {row["movieId"] for row in previous["sessions"] if row["date"] >= TODAY}
        for m in previous["movies"]:
            if m["id"] in active and m.get("kind") == kind:
                if kind == "movies" and film_kind(m.get("genres", [])) != kind:
                    continue
                slug = key(m["title"])
                films.setdefault(aliases.get(slug, slug), m)
                films.setdefault(slug, m)
    latest = (date.fromisoformat(TODAY) + timedelta(days=14)).isoformat()
    yesterday = (date.fromisoformat(TODAY) - timedelta(days=1)).isoformat()
    jobs = []
    for name, code in choices:
        place = branches.get(chain_branch_key(branch_names.get(name, name)))
        area = next((area for prefix,area in areas.items() if code[1:].startswith(prefix)), None)
        if place and area:
            jobs.append((place, AT + f"{code}/a{area}/"))
    if not jobs:
        raise ValueError("Cannot map Vieshow branches in the AtMovies directory")

    def page_date(page):
        heading = next((h.get_text(strip=True) for h in page.select("h3")
                        if re.match(r"^\d{4}/\d{2}/\d{2}", h.get_text(strip=True))), "")
        return heading[:10].replace("/", "-")

    def fetch_branch(job):
        place, base = job
        try:
            current = soup(base, timeout=12, attempts=2)
        except OSError as exc:
            print(f"AtMovies cinema schedule unavailable at {base}: {exc}", file=sys.stderr)
            return place, [], []
        # The calendar can use another area code for the same theatre.
        theatre_path = urlsplit(base).path.rsplit("/", 2)[0]
        dates = {}
        for link in current.select("a[href]"):
            match = re.fullmatch(re.escape(theatre_path) + r"/a\d{2}/(\d{4})(\d\d)(\d\d)/", link["href"])
            if match:
                day = "-".join(match.groups())
                if TODAY <= day <= latest:
                    dates[day] = urljoin(base, link["href"])
        pages = [(None, base, current)]
        deferred = []
        for day, url in sorted(dates.items()):
            try:
                page = soup(url, timeout=12, attempts=2)
            except OSError as exc:
                if isinstance(exc, TimeoutError) or (isinstance(exc, HTTPError) and exc.code == 502):
                    print(f"AtMovies dated schedule failed at {url}: {exc}; deferring retry", file=sys.stderr)
                    deferred.append((place, day, url, time.monotonic() + 15))
                    continue
                print(f"AtMovies dated schedule unavailable at {url}: {exc}", file=sys.stderr)
                continue
            pages.append((day, url, page))
        empty_today = any(day == TODAY and (page_date(page) != TODAY or not page.select_one("ul#theaterShowtimeTable"))
                          for day, _, page in pages)
        if page_date(current) == yesterday and (TODAY not in dates or empty_today):
            print(f"AtMovies previous-day listing at {base}; deferring today's check")
            deferred.append((place, TODAY, base, time.monotonic() + 15))
        return place, pages, deferred

    missing_dates = set()

    def branch_pages(pool):
        pending = []
        for place, pages, deferred in pool.map(fetch_branch, jobs):
            pending.extend(deferred)
            if code := century_ids.get(place["location_name"]):
                missing_dates.update((f"century-{code}", day) for _, day, _, _ in deferred)
            yield place, pages
        # Let the upstream recover while the other theatres are being processed.
        for place, day, url, retry_at in sorted(pending, key=lambda item: item[3])[:4]:
            time.sleep(max(0, retry_at - time.monotonic()))
            try:
                page = soup(url, timeout=12, attempts=1)
            except OSError as exc:
                print(f"AtMovies deferred schedule unavailable at {url}: {exc}", file=sys.stderr)
                continue
            if page_date(page) != day or not page.select_one("ul#theaterShowtimeTable"):
                print(f"::warning::AtMovies has no confirmed schedule for {day} at {url}", file=sys.stderr)
                continue
            print(f"AtMovies dated schedule request recovered at {url}")
            yield place, [(day, url, page)]
        if len(pending) > 4:
            print(f"::warning::AtMovies deferred retry limit reached for {len(pending) - 4} additional pages",
                  file=sys.stderr)

    checked = set()
    known_slots = {slot[:4] for slot in screenings}
    # AtMovies groups Ximen's holiday screenings under the regular title.
    ximen_editions = {
        "復仇者聯盟：末日崛起 彩蛋版": "復仇者聯盟：末日崛起",
        "復仇者聯盟：末日崛起 特別場": "復仇者聯盟：末日崛起",
        "燕尾蝶 2027新年 特別場": "燕尾蝶 4K全新修復版",
    }
    for mid, cid, day, clock, _, _ in screenings:
        if cid != "century-ximen":
            continue
        title = movies[mid]["title"]
        base_title = ximen_editions.get(title) or re.sub(r"^[（(][^）)]*特別場[）)]\s*", "", title)
        if base_title != title and (base := films.get(key(base_title))):
            known_slots.add((base["id"], cid, day, clock))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for place, pages in branch_pages(pool):
            cid = "ref-" + str(place["id"])
            brand = "新光影城" if "新光" in place["location_name"] else "威秀影城"
            official = "https://www.skcinemas.com/sessions" if brand == "新光影城" else "https://www.vscinemas.com.tw/ShowTimes/"
            if "秀泰" in place["location_name"]:
                brand = "秀泰影城"
                official = f"https://www.showtimes.com.tw/cinemas/{place['source_location_code']}/"
            if place["location_name"] == "親親影城":
                brand, official = "親親影城", CHIN
            if code := century_ids.get(place["location_name"]):
                cid, brand = f"century-{code}", "喜樂時代影城"
                official = XIMEN if code == "ximen" else CENTURY + code + "/"
            cinema = dict(id=cid, name=place["location_name"], city=cinema_city(place),
                          brand=brand, address=place["address"], lat=place["latitude"], lng=place["longitude"],
                          sourceUrl=official)
            cinemas.setdefault(cid, cinema)
            for expected_date, source, page in pages:
                day = page_date(page)
                valid_dates = (TODAY, yesterday) if expected_date is None else (expected_date,)
                if day not in valid_dates:
                    continue
                if page.select_one("ul#theaterShowtimeTable"):
                    missing_dates.discard((cid, day))
                if day >= TODAY:
                    checked.add(brand)
                for table in page.select("ul#theaterShowtimeTable"):
                    title = table.select_one(".filmTitle a")
                    m = films.get(key(title.get_text(strip=True))) if title else None
                    # The default and dated pages use different names for this AtMovies ID.
                    if not m and title and title.get("href") == "/movie/faen21357150/":
                        m = films.get(key("復仇者聯盟：末日崛起"))
                    if not m and title and title.get("href") == "/movie/fhjp30476486/":
                        m = films.get(key("劇場版 排球少年!! 垃圾場的決戰"))
                    if not m and title and title.get("href") == "/movie/faen32557122/":
                        m = films.get(key("憤怒鳥玩電影3：全家總動員"))
                    if not m and title and title.get("href") == "/movie/fUatm0853020/":
                        edition = table.select_one(".filmVersion")
                        if edition and edition.get_text(strip=True) == "4K全新修復版":
                            m = films.get(key("燕尾蝶 4K全新修復版"))
                    if not m:
                        continue
                    cinemas[cid] = cinema
                    for times in table.select("li > ul"):
                        film = m
                        version = ""
                        for item in times.find_all("li", recursive=False):
                            text = item.get_text(strip=True).replace("：",":")
                            if "filmVersion" in item.get("class",[]):
                                # AtMovies lists the edition before the format. Match the
                                # confirmed ShowTimes programme before comparing prior slots.
                                if brand == "秀泰影城" and text == "彩蛋版":
                                    film = films.get(key(m["title"] + text), m)
                                if brand == "秀泰影城" and version.endswith("場") and text:
                                    version = f"{version} {text}"
                                else:
                                    version = text
                            elif (TIME.fullmatch(text) and text >= "06:00"
                                  and (brand not in {"秀泰影城", "喜樂時代影城", "親親影城"}
                                       or (film["id"], cid, day, text) not in known_slots)):
                                movies.setdefault(film["id"], film)
                                session(film, cid, day, text, version, source)
    if missing := {"新光影城", "威秀影城"} - checked:
        print(f"AtMovies has no current dated schedules for {sorted(missing)}", file=sys.stderr)
    return missing_dates


@lru_cache(maxsize=2)
def previous_snapshot(name):
    try:
        return json.loads(request("https://tachibakakeru.github.io/Animovieinfo-site/" + name,
                                  timeout=10, attempts=1))
    except (OSError, ValueError):
        return None


def previous_official_sessions(url):
    for name in ("data.json", "movies-data.json"):
        candidates = [previous_snapshot(name)]
        try:
            candidates.append(json.loads((SITE / name).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        for previous in sorted(filter(None, candidates), key=lambda data: data["updatedAt"], reverse=True):
            titles = {m["id"]: m["title"] for m in previous["movies"]}
            rows = [row for row in previous["sessions"] if row["sourceUrl"] == url
                    and row["date"] >= TODAY and row["cinemaId"] in cinemas]
            if rows:
                for row in rows:
                    yield titles[row["movieId"]], row["cinemaId"], row["date"], row["time"], row["version"], url
                break



def restore_chain_coverage(now, brands, unavailable_cinemas, unavailable_shin_kong, missing_dates=()):
    cutoff = now - timedelta(hours=24)
    missing_branches = {cid for cid, _ in missing_dates}
    covered = {(row["cinemaId"], row["date"], movies[row["movieId"]]["kind"])
               for row in screenings.values()}
    live_slots = {slot[:4] for slot in screenings}
    # A refreshed AtMovies listing supersedes earlier times for the same film.
    refreshed_showtimes = {
        (row["cinemaId"], row["date"], row["movieId"], row["sourceUrl"])
        for row in screenings.values()
        if cinemas[row["cinemaId"]]["brand"] == "秀泰影城" and row["sourceUrl"].startswith(AT)
    }
    # Older AtMovies snapshots stored the edition as a format under the base title.
    showtimes_editions = {(key(movies[mid]["title"]), cid, day, clock)
                          for mid, cid, day, clock in live_slots
                          if cinemas[cid]["brand"] == "秀泰影城" and movies[mid]["title"].endswith("彩蛋版")}
    # A special screening can be named in the earlier film title and in today's format.
    special_slots = {(key(movies[mid]["title"] + version.split()[0]), cid, day, clock)
                     for mid, cid, day, clock, version, _ in screenings
                     if cinemas[cid]["brand"] == "秀泰影城" and version.strip() and version.split()[0].endswith("場")}

    for kind, name in (("anime", "data.json"), ("movies", "movies-data.json")):
        previous = previous_snapshot(name)
        if not previous:
            print(f"::warning::Previous {name} unavailable for cinema coverage recovery", file=sys.stderr)
            continue
        prior_movies = {m["id"]: m for m in previous["movies"]}
        prior_cinemas = {c["id"]: c for c in previous["cinemas"]
                         if c["brand"] in brands or c["id"] in unavailable_cinemas or c["id"] in missing_branches}
        confirmed_anime = {aliases.get(key(m["title"]), key(m["title"]))
                           for m in movies.values() if m["kind"] == "anime"}
        restored = set()
        unavailable = set()
        for row in previous["sessions"]:
            cid, day, clock = row["cinemaId"], row["date"], row["time"]
            group = (cid, day, kind)
            if cid not in prior_cinemas or day < TODAY:
                continue
            if cid in missing_branches and cid not in unavailable_cinemas:
                if (cid, day) not in missing_dates or not row["sourceUrl"].startswith(AT):
                    continue
            mid = row["movieId"]
            official_shin_kong = (
                cid in unavailable_shin_kong and urlsplit(row["sourceUrl"]).hostname == "www.skcinemas.com"
            )
            if (prior_cinemas[cid]["brand"] in {"秀泰影城", "國賓影城"}
                    or cid in unavailable_cinemas or official_shin_kong):
                if (mid, cid, day, clock) in live_slots:
                    continue
                if (cid, day, mid, row["sourceUrl"]) in refreshed_showtimes:
                    continue
                if (key(prior_movies[mid]["title"]), cid, day, clock) in special_slots:
                    continue
                if (prior_cinemas[cid]["brand"] == "秀泰影城" and row["sourceUrl"].startswith(AT)
                        and (key(prior_movies[mid]["title"] + "彩蛋版"), cid, day, clock) in showtimes_editions):
                    continue
            elif group in covered:
                continue
            if datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=TZ) <= now:
                continue
            verified = row.get("lastVerifiedAt", previous["updatedAt"])
            if not cutoff <= datetime.fromisoformat(verified) <= now:
                unavailable.add(group)
                continue
            film = movies.get(mid, prior_movies[mid])
            if kind == "movies" and aliases.get(key(film["title"]), key(film["title"])) in confirmed_anime:
                continue
            cinemas.setdefault(cid, prior_cinemas[cid])
            movies.setdefault(mid, film)
            slot = (mid, cid, day, clock, row["version"], row["auditorium"])
            screenings[slot] = dict(row, lastVerifiedAt=verified)
            restored.add(group)

        for groups, message in ((restored, "using previously verified showtimes"),
                                (unavailable - restored, "previous showtimes expired")):
            if groups:
                print(f"::warning::{name}: {len(groups)} cinema branch/date groups {message}",
                      file=sys.stderr)


def magichour_sessions():
    base = "https://showtimes.magichour.tw/"
    api = base + "api/v1/showtimes/"
    try:
        index = json.loads(request(api + "index", timeout=12, attempts=1))["data"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"MAGIC HOUR index unavailable: {exc}", file=sys.stderr)
        return
    branches = {chain_branch_key(c["name"]): cid for cid, c in cinemas.items()
                if c["brand"] in ("威秀影城", "新光影城")}
    places = {c["id"]: branches.get(chain_branch_key(c["name"])) for c in index["cinemas"]
              if c["brand"] in ("威秀", "新光")}
    films = {key(m["title"]): m for m in movies.values()}
    films.update({key(m["title"]): m for m in movies.values() if m["kind"] == "anime"})
    by_id = {m["id"]: films.get(aliases.get(key(m["title"]), key(m["title"]))) for m in index["movies"]}
    covered = {(s["cinemaId"], s["date"], movies[s["movieId"]]["kind"]) for s in screenings.values()}
    latest = (date.fromisoformat(TODAY) + timedelta(days=14)).isoformat()
    count = 0
    for day in (item["date"] for item in index["dates"] if TODAY <= item["date"] <= latest):
        if all((cid, day, kind) in covered for cid in filter(None, places.values()) for kind in ("anime", "movies")):
            continue
        try:
            data = json.loads(request(api + "day?date=" + day, timeout=12, attempts=1))["data"]
            if data["date"] != day:
                continue
            for place, film, minute, label, _ in data["sessions"]:
                cid, m = places.get(place), by_id.get(film)
                if not cid or not m or not 360 <= minute < 1440 or (cid, day, m["kind"]) in covered:
                    continue
                clock = f"{minute // 60:02d}:{minute % 60:02d}"
                session(m, cid, day, clock, data["labels"][label][0], base + "cinema/" + place)
                count += 1
        except (OSError, ValueError, KeyError, IndexError) as exc:
            print(f"MAGIC HOUR {day} unavailable: {exc}", file=sys.stderr)
    print(f"MAGIC HOUR added {count} dated sessions")


def shin_kong_sessions(cinema_names, unavailable_cinemas, timed_out_cinemas=None):
    start = date.fromisoformat(TODAY)
    days = {d.strftime("%m-%d"): d.isoformat()
            for d in (start + timedelta(days=offset) for offset in range(15))}
    for cid, name in cinema_names.items():
        code = SHIN_KONG_BRANCHES.get(name)
        if not code:
            continue
        url = SHIN_KONG_URL + str(code)
        try:
            page = BeautifulSoup(request(url, timeout=10, attempts=1), "html.parser", from_encoding="utf-8")
        except OSError as exc:
            unavailable_cinemas.add(cid)
            if timed_out_cinemas is not None and isinstance(getattr(exc, "reason", exc), TimeoutError):
                timed_out_cinemas.add(cid)
            print(f"Shin Kong schedule unavailable at {url}: {exc}", file=sys.stderr)
            continue
        for film in page.select(".pt-5.pb-3:has(button[data-sessionid])"):
            title = film.select_one("h3")
            if not title:
                continue
            for badge in film.select("h5 + .badge"):
                label = badge.get_text(" ", strip=True)
                day = days.get(badge.find_previous_sibling("h5").get_text(strip=True)[:5])
                times = badge.parent.find_next_sibling("div")
                if day and label and times:
                    for button in times.select("button[data-sessionid]"):
                        clock = button.get_text(strip=True)
                        if TIME.fullmatch(clock) and clock >= "06:00":
                            yield title.get_text(strip=True).replace("_", " "), cid, day, clock, label, url


def encode_shin_kong_snapshot(snapshot):
    raw = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > SHIN_KONG_SNAPSHOT_MAX_BYTES:
        raise ValueError("Shin Kong snapshot exceeded its decoded size limit")
    return SHIN_KONG_SNAPSHOT_PREFIX + base64.b64encode(zlib.compress(raw)).decode("ascii")


def decode_shin_kong_snapshot(payload):
    if not payload.startswith(SHIN_KONG_SNAPSHOT_PREFIX):
        return json.loads(payload)
    compressed = base64.b64decode(payload.removeprefix(SHIN_KONG_SNAPSHOT_PREFIX), validate=True)
    stream = zlib.decompressobj()
    decoded = stream.decompress(compressed, SHIN_KONG_SNAPSHOT_MAX_BYTES + 1)
    if len(decoded) > SHIN_KONG_SNAPSHOT_MAX_BYTES or not stream.eof or stream.unused_data:
        raise ValueError("invalid or oversized compressed Shin Kong snapshot")
    return json.loads(decoded)


def submitted_shin_kong_sessions(payload, timed_out_cinemas, unavailable_cinemas):
    if not payload or not timed_out_cinemas:
        return
    now = datetime.now(TZ)
    try:
        data = decode_shin_kong_snapshot(payload)
        checked = datetime.fromisoformat(data["checkedAt"])
        branches = data["branches"]
        if checked.tzinfo is None or not timedelta(0) <= now - checked <= timedelta(minutes=30):
            raise ValueError("snapshot must be from the last 30 minutes")
        if not isinstance(branches, dict):
            raise ValueError("expected schedules by branch")
    except (KeyError, TypeError, ValueError, zlib.error) as exc:
        print(f"::warning::Ignored submitted Shin Kong schedules: {exc}", file=sys.stderr)
        return

    start = date.fromisoformat(TODAY)
    days = {(start + timedelta(days=offset)).isoformat() for offset in range(15)}
    for cid in sorted(timed_out_cinemas):
        name = cinemas[cid]["name"]
        entries = branches.get(name)
        if not isinstance(entries, list):
            continue
        url = SHIN_KONG_URL + str(SHIN_KONG_BRANCHES[name])
        count = 0
        for entry in entries:
            if not isinstance(entry, list) or len(entry) != 4 or not all(isinstance(v, str) for v in entry):
                continue
            title, day, clock, label = entry
            if title and label and day in days and TIME.fullmatch(clock) and clock >= "06:00":
                yield title, cid, day, clock, label, url
                count += 1
        if count:
            unavailable_cinemas.remove(cid)
            print(f"Shin Kong used {count} public showtimes from the Windows check for branch {SHIN_KONG_BRANCHES[name]}")


def miranew_sessions():
    url = "https://www.miranewcinemas.com/Booking/Timetable"
    try:
        page = request(url, timeout=10, attempts=1).decode("utf-8")
        raw = re.search(r"var CinemaList = '(.*)';", page)
        if not raw:
            return
        groups = json.loads(raw[1].replace(r'\"', '"').replace(r"\'", "'"))["Data"]["CinemaGroup"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"Miranew schedule unavailable: {exc}", file=sys.stderr)
        yield from previous_official_sessions(url)
        return
    branches = {key(c["name"]): cid for cid, c in cinemas.items() if c["brand"] == "美麗新影城"}
    for cinema in groups:
        cid = branches.get(key(cinema["CinemaCName"]))
        if not cid:
            continue
        for film in cinema["MovieInfo"]:
            title = re.sub(r"\((?:普|護|輔(?:12|15)級|限)\)$", "", film["MovieCName"]).strip()
            for day in film["ShowDateList"]:
                stamp = date.fromisoformat(day["ShowDateISO"][:10])
                for group in day["ShowTimeList"]:
                    label = group["MovieHallCht"]
                    for show in group["SessionList"]:
                        clock = show["ShowTime"]
                        if label and TIME.fullmatch(clock):
                            actual = stamp + timedelta(days=clock < "06:00")
                            yield title, cid, actual.isoformat(), clock, label, url


def vieshow_labels():
    # The reviewed listings only cover these dates and branches with one advertised version.
    confirmed = {
        "名偵探柯南 第30號殺人事件": (9075, "日語版", {1, 3, 20, 21, 22, 23, 24, 25, 26, 27, 28, 30,
                                                     31, 32, 34, 35, 36, 37, 38, 40, 41}),
        "致遙不可及彼方的你": (9033, "日語版", {20, 21, 22, 23, 24, 25, 27, 28, 31, 32, 36, 38, 41}),
        "歡迎來到朵莉之家": (9038, "國語版", {3, 21, 25, 26, 27, 31, 38, 41}),
        "來自深淵 深沉靈魂的黎明": (9074, "日語版", {21, 24, 25, 26, 30, 31, 32, 38, 41}),
    }
    for row in screenings.values():
        title = movies[row["movieId"]]["title"]
        reviewed = confirmed.get(title)
        if not reviewed or row["date"] not in ("2026-11-18", "2026-11-19"):
            continue
        code, language, branches = reviewed
        cid = row["cinemaId"]
        if cinemas[cid]["brand"] == "威秀影城" and int(cid.removeprefix("ref-")) in branches:
            url = f"https://www.vscinemas.com.tw/film/detail.aspx?id={code}"
            yield title, cid, row["date"], row["time"], f"數位 {language}", url
    # Manually checked public listings for Nov 20–24, tied to each branch's booking code.
    # shortcut: replace the dated excerpt when Vieshow offers an authorized schedule feed.
    title = "名偵探柯南 第30號殺人事件"
    url = "https://www.vscinemas.com.tw/VsWeb/film/detail.aspx?id=9075"
    conan = {
        "ref-3": (
            "10:50 14:50 17:25 19:20", "10:00 11:50 13:40 19:20",
            "10:50 14:50 17:25 19:20", "12:30 16:55 19:05 21:40", "12:30 16:55 19:05 21:40",
        ),
        "ref-24": (
            "09:35 12:05 14:45 16:35 18:40", "09:35 12:05 14:45 16:35 18:45",
            "09:35 12:05 15:40 17:30 20:25 22:25", "09:35 11:25 13:15 15:05 17:00 19:00",
            "09:35 13:15 15:05 17:00 19:00",
        ),
        "ref-25": ("10:30 12:20 14:10 16:00 17:50 19:40 21:30 23:20",) * 5,
    }
    for cid, programme in conan.items():
        if cid not in cinemas:
            continue
        for index, clocks in enumerate(programme, 20):
            day = f"2026-11-{index}"
            if day >= TODAY:
                for clock in clocks.split():
                    yield title, cid, day, clock, "數位 日語版", url


def enrich_screenings():
    film_ids = {key(m["title"]): mid for mid, m in movies.items()}
    film_ids.update({key(m["title"]): mid for mid, m in movies.items() if m["kind"] == "anime"})
    labels = {}
    unavailable_shin_kong = set()
    timed_out_shin_kong = set()
    cinema_names = {cid: cinema["name"] for cid, cinema in cinemas.items()}
    sources = (
        shin_kong_sessions(cinema_names, unavailable_shin_kong, timed_out_shin_kong),
        submitted_shin_kong_sessions(os.environ.get("LOCAL_SHIN_KONG"), timed_out_shin_kong, unavailable_shin_kong),
        miranew_sessions(),
        vieshow_labels(),
    )
    for source in sources:
        for title, cid, day, clock, label, url in source:
            slug = key(title)
            mid = film_ids.get(aliases.get(slug, slug))
            # The Shin Kong anniversary listing is the November 27 general rerelease.
            if not mid and url.startswith(SHIN_KONG_URL) and slug == key("神隱少女 25週年數位紀念版"):
                mid = film_ids.get(key("神隱少女"))
            if mid:
                labels.setdefault((mid, cid, day, clock), set()).add((label, url))

    enriched = added = 0
    current_slots = Counter(slot[:4] for slot in screenings)
    for (mid, cid, day, clock), matches in labels.items():
        if (mid, cid, day, clock) not in current_slots:
            for label, url in sorted(matches):
                session(movies[mid], cid, day, clock, label, url)
                added += 1
    for slot, row in list(screenings.items()):
        matches = labels.get(slot[:4], ())
        if row["version"] != "版本未標示" or not matches:
            continue
        # A generic AtMovies time can group multiple official Shin Kong screenings.
        if len(matches) > 1 and (
            current_slots[slot[:4]] != 1
            or row["auditorium"]
            or not row["sourceUrl"].startswith(AT)
            or not all(url.startswith(SHIN_KONG_URL) for _, url in matches)
        ):
            continue
        del screenings[slot]
        for label, url in sorted(matches):
            session(movies[row["movieId"]], row["cinemaId"], row["date"], row["time"],
                    label, url, row["auditorium"])
            enriched += 1
    print(f"{added} new public sessions and {enriched} verified schedule labels")
    return unavailable_shin_kong


def deduplicate_shin_kong_encore():
    # Check after recovery so recently verified official formats also cover the base title.
    base = key("復仇者聯盟：末日崛起")
    encore = key("復仇者聯盟：末日崛起 彩蛋版")
    confirmed = {
        slot[1:4] for slot, row in screenings.items()
        if row["sourceUrl"].startswith(SHIN_KONG_URL)
        and row["version"] != "版本未標示"
        and key(movies[row["movieId"]]["title"]) == encore
    }
    for slot, row in list(screenings.items()):
        if (slot[1:4] in confirmed and row["version"] == "版本未標示"
                and not row["auditorium"] and row["sourceUrl"].startswith(AT)
                and cinemas[row["cinemaId"]]["brand"] == "新光影城"
                and key(movies[row["movieId"]]["title"]) == base):
            del screenings[slot]


def main():
    print("Reading public animation catalogue")
    upstream_time = reference()
    print("Reading Century Asia and Chin Chin programmes")
    unavailable_century = century()
    unavailable_chin = chin_chin()
    print("Reading Ambassador and ShowTimes programmes")
    master_url = "https://raw.githubusercontent.com/DandaDany/anime_movie_screening/main/data/control/cinema_master.json"
    master = json.loads(request(master_url))
    ambassador_available = ambassador(master)
    showtimes_available = showtimes_cinemas(master)
    print("Reading AtMovies dated schedules")
    missing_dates = atmovies_chains(master, include_showtimes=not showtimes_available,
                                    include_chin=bool(unavailable_chin))
    print("Verifying official screening formats")
    unavailable_shin_kong = enrich_screenings()
    magichour_sessions()
    now = datetime.now(TZ)
    recovery_brands = {"威秀影城", "新光影城"}
    if not showtimes_available:
        recovery_brands.add("秀泰影城")
    if not ambassador_available:
        recovery_brands.add("國賓影城")
    restore_chain_coverage(now, recovery_brands, unavailable_century | unavailable_chin,
                           unavailable_shin_kong, missing_dates)
    deduplicate_shin_kong_encore()
    unavailable_sources = [name for name, affected in (
        ("喜樂時代官方" if len(unavailable_century) == len(BRANCHES)
         else "喜樂時代部分分店官方", unavailable_century),
        ("親親影城", unavailable_chin),
        ("國賓官方", not ambassador_available),
        ("秀泰官方", not showtimes_available),
        (f"新光官方（{len(unavailable_shin_kong)} 家分店）", unavailable_shin_kong),
    ) if affected]
    source_status = {"unavailableSources": unavailable_sources} if unavailable_sources else {}
    updated = now.isoformat(timespec="seconds")
    animation_keys = {
        aliases.get(key(m["title"]), key(m["title"]))
        for m in movies.values() if m["kind"] == "anime"
    }
    anime = {mid for mid, m in movies.items() if m["kind"] == "anime"}
    general = {
        mid for mid, m in movies.items() if m["kind"] == "movies"
        and aliases.get(key(m["title"]), key(m["title"])) not in animation_keys
    }
    sources = "國賓影城、喜樂時代影城、親親影城、秀泰影城、新光影城、美麗新影城、開眼電影網（新光、威秀、MUVIE 等）、MAGIC HOUR（補充時刻表）"
    snapshots = (
        ("data.json", snapshot(anime, updated, sources + "、威秀影城、動畫電影上映地圖", BASE,
                               referenceUpdatedAt=upstream_time, **source_status)),
        ("movies-data.json", snapshot(general, updated, sources, AT, **source_status)),
    )
    for filename, data in snapshots:
        dest = SITE / filename
        temp = dest.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(dest)
        print(f'{filename}: {len(data["movies"])} movies, {len(data["cinemas"])} cinemas, {len(data["sessions"])} sessions')


def snapshot(ids, updated, source_name, source_url, **extra):
    sessions = sorted((s for s in screenings.values() if s["movieId"] in ids),
                      key=lambda s: (s["date"], s["time"], s["cinemaId"], s["movieId"]))
    active = {s["movieId"] for s in sessions if s["date"] >= TODAY}
    recent = {s["movieId"] for s in sessions}
    selected = [m for mid, m in movies.items() if mid in ids
                and (m["releaseDate"] >= TODAY or mid in recent)]
    for m in selected:
        m["status"] = "upcoming" if m["releaseDate"] > TODAY else ("now" if m["id"] in active or m["releaseDate"] == TODAY else "past")
        if not m["description"]:
            m["description"] = f'《{m["title"]}》的臺灣上映日期是 {m["releaseDate"]}。'
        m["poster"] = m["posterSource"]
        if m.get("backdropSource"):
            m["backdrop"] = m["backdropSource"]
    selected.sort(key=lambda m: (m["status"] != "now", m["releaseDate"], m["title"]))
    used = {s["cinemaId"] for s in sessions}
    assert selected and sessions and used <= cinemas.keys()
    assert recent <= {m["id"] for m in selected}
    assert all(m["sourceUrl"] and m["releaseDate"] for m in selected)
    return dict(updatedAt=updated, sourceName=source_name, sourceUrl=source_url, **extra,
                movies=selected, cinemas=[c for cid, c in cinemas.items() if cid in used], sessions=sessions)


if __name__ == "__main__":
    main()
