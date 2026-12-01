#!/usr/bin/env python3
"""한·미 금융·AI 주가 이슈를 모아, 중요한 새 이슈가 있을 때만 웹훅으로 보낸다.

표준 라이브러리만 사용. 키·비밀번호·웹훅 주소는 로그에 출력하지 않는다.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Any
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ETZ = ZoneInfo("America/New_York")
DEFAULT_MODEL = "gemini-3.5-flash-lite"
STATE_FILE = "seen.json"
PRUNE_DAYS = 7
NEWS_WINDOW_MIN = 20
MOVE_PCT = 3.0
UA = (
    "stock-issues-alert/1.0 "
    "(https://github.com/ohnoes-jj/stock-issues-alert)"
)
YAHOO_SPARK = "https://query1.finance.yahoo.com/v7/finance/spark"
GNEWS = "https://news.google.com/rss/search"

# 한국 장: 09:00–15:30 KST / 미국 장: 23:30–06:00 KST (미국 평일 = 이 구간의 월–금 UTC)
KR_OPEN = (9, 0)
KR_CLOSE = (15, 30)
US_OPEN = (23, 30)
US_CLOSE = (6, 0)

WATCHLIST: list[dict[str, Any]] = [
    {"ticker": "105560.KS", "name": "KB금융", "market": "KR",
     "aliases": ["KB금융", "KB Financial", "KB 금융"]},
    {"ticker": "055550.KS", "name": "신한지주", "market": "KR",
     "aliases": ["신한지주", "신한금융", "Shinhan"]},
    {"ticker": "005930.KS", "name": "삼성전자", "market": "KR",
     "aliases": ["삼성전자", "Samsung Electronics", "Samsung Elec"]},
    {"ticker": "000660.KS", "name": "SK하이닉스", "market": "KR",
     "aliases": ["SK하이닉스", "SK Hynix", "하이닉스"]},
    {"ticker": "035420.KS", "name": "NAVER", "market": "KR",
     "aliases": ["NAVER", "네이버"]},
    {"ticker": "NVDA", "name": "NVIDIA", "market": "US",
     "aliases": ["NVIDIA", "엔비디아", "NVDA", "젠슨 황", "Jensen Huang"]},
    {"ticker": "MSFT", "name": "Microsoft", "market": "US",
     "aliases": ["Microsoft", "마이크로소프트", "MSFT"]},
    {"ticker": "GOOGL", "name": "Alphabet", "market": "US",
     "aliases": ["Alphabet", "Google", "구글", "GOOGL", "GOOG"]},
    {"ticker": "META", "name": "Meta", "market": "US",
     "aliases": ["Meta", "메타", "페이스북", "Facebook"]},
    {"ticker": "AMD", "name": "AMD", "market": "US",
     "aliases": ["AMD", "Advanced Micro Devices"]},
    {"ticker": "AVGO", "name": "Broadcom", "market": "US",
     "aliases": ["Broadcom", "브로드컴", "AVGO"]},
    {"ticker": "TSM", "name": "TSMC", "market": "US",
     "aliases": ["TSMC", "대만반도체", "Taiwan Semiconductor"]},
    {"ticker": "PLTR", "name": "Palantir", "market": "US",
     "aliases": ["Palantir", "팔란티어", "PLTR"]},
    {"ticker": "JPM", "name": "JPMorgan", "market": "US",
     "aliases": ["JPMorgan", "JP Morgan", "JP 모건", "제이피모건"]},
    {"ticker": "GS", "name": "Goldman Sachs", "market": "US",
     "aliases": ["Goldman Sachs", "골드만삭스", "골드만 삭스"]},
    {"ticker": "COIN", "name": "Coinbase", "market": "US",
     "aliases": ["Coinbase", "코인베이스", "COIN"]},
    {"ticker": "^KS11", "name": "KOSPI", "market": "KR",
     "aliases": ["코스피", "KOSPI"]},
    {"ticker": "^IXIC", "name": "NASDAQ", "market": "US",
     "aliases": ["나스닥", "Nasdaq Composite", "나스닥지수", "나스닥 지수"]},
    {"ticker": "^GSPC", "name": "S&P 500", "market": "US",
     "aliases": ["S&P 500", "S&P500", "S&P 500 지수"]},
]

NEWS_QUERIES = [
    ("ko", "삼성전자 OR SK하이닉스 OR 네이버 OR KB금융 OR 신한지주 when:1h"),
    ("ko", "엔비디아 OR 나스닥 OR 코스피 OR 반도체 OR 인공지능 when:1h"),
    ("en", 'NVIDIA OR NVDA OR "SK Hynix" OR "Samsung Electronics" when:1h'),
    ("en", "(Microsoft OR Google OR Meta OR AMD OR Broadcom OR TSMC OR Palantir "
           "OR JPMorgan OR Goldman OR Coinbase OR Nasdaq OR \"S&P 500\") "
           "(stock OR shares OR earnings OR semiconductor OR AI) when:1h"),
]

KW_MAJOR = re.compile(
    r"급락|급등|폭락|폭등|하한가|상한가|거래정지|서킷.?브레이커|"
    r"제재|수출\s*통제|수출\s*규제|청문회|기소|수사|고발|파산|부도|"
    r"실적\s*충격|어닝\s*쇼크|적자전환|대규모\s*감원|관세|전쟁|"
    r"plunge[sd]?|soar(?:ed|s)?|tumble[sd]?|crash(?:ed)?|halt(?:ed)?|"
    r"sanction|export control|hearing|earnings miss|bankruptcy|"
    r"circuit breaker|indictment|investigation|tariff|fraud",
    re.I,
)

PROMPT = """너는 한·미 금융·AI 주식 이슈를 걸러 주는 편집자다.
아래 후보 가운데 '지금 바로 알려야 할 중요한 이슈'만 골라라.

포함할 것:
- 관심 종목·지수의 급등락(대략 3%% 이상), 거래정지, 서킷브레이커
- 실적 충격, 제재·수출통제, 대규모 소송·수사·청문회, 경영진 교체, 인수합병
- 반도체·AI·금융 업종에 영향을 줄 정책·지정학 소식

제외할 것:
- 단순 반복 시세 중계, 전망·의견 칼럼, 광고·홍보, 확인되지 않은 루머
- 이미 알려진 일의 재탕, 사소한 인사·제품 소식

규칙:
- 반드시 입력의 id만 사용하고, 제목·링크·수치를 새로 만들지 마라.
- major가 true인 것만 알린다.
- summary는 한국어 1~2문장. 확인된 내용만 쓰고 모르는 사실은 지어내지 마라.
- ticker는 입력에 있는 값을 그대로 둔다.

입력:
%s
"""


# ---------------------------------------------------------------- 장 시간
def now_kst() -> datetime:
    return datetime.now(KST)


def in_kr_hours(now: datetime) -> bool:
    if now.weekday() >= 5:
        return False
    t = (now.hour, now.minute)
    return KR_OPEN <= t <= KR_CLOSE


def in_us_hours(now: datetime) -> bool:
    # 23:30 KST(월–금) ~ 다음날 06:00 KST. 끝나는 시각의 요일은 화–토이지만
    # 구간 자체는 미국 평일에 해당하고, cron 도 월–금 UTC 로 맞춰 두었다.
    if now.weekday() <= 4 and (now.hour, now.minute) >= US_OPEN:
        return True
    if now.weekday() >= 1 and now.weekday() <= 5 and (now.hour, now.minute) <= US_CLOSE:
        return True
    return False


def open_markets(now: datetime) -> set[str]:
    out: set[str] = set()
    if in_kr_hours(now):
        out.add("KR")
    if in_us_hours(now):
        out.add("US")
    return out


# ---------------------------------------------------------------- HTTP
def http_request(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 25,
    retries: int = 3,
) -> tuple[int, bytes]:
    hdrs = {"User-Agent": UA, "Accept": "*/*"}
    if headers:
        hdrs.update(headers)
    last = "unknown"
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code not in (429, 500, 502, 503, 504) or i == retries - 1:
                return e.code, b""
        except urllib.error.URLError:
            last = "URLError"
        except TimeoutError:
            last = "Timeout"
        time.sleep(2 * (i + 1))
    print("HTTP 실패(%s) %s" % (last, urllib.parse.urlparse(url).netloc), file=sys.stderr)
    return 0, b""


# ---------------------------------------------------------------- 시세
def fetch_quotes() -> dict[str, dict[str, Any]]:
    symbols = ",".join(w["ticker"] for w in WATCHLIST)
    qs = urllib.parse.urlencode({"symbols": symbols, "range": "2d", "interval": "1d"})
    code, body = http_request(YAHOO_SPARK + "?" + qs)
    if code != 200:
        print("시세 조회 실패: HTTP %s" % code, file=sys.stderr)
        return {}
    try:
        payload = json.loads(body.decode("utf-8"))
        rows = payload["spark"]["result"]
    except (ValueError, KeyError, TypeError):
        print("시세 응답 파싱 실패", file=sys.stderr)
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sym = row.get("symbol")
        resp = (row.get("response") or [{}])[0]
        meta = resp.get("meta") or {}
        pct = meta.get("regularMarketChangePercent")
        px = meta.get("regularMarketPrice")
        ts = meta.get("regularMarketTime")
        if sym is None or pct is None:
            continue
        try:
            out[sym] = {
                "change_pct": float(pct),
                "price": float(px) if px is not None else None,
                "market_time": int(ts) if ts is not None else None,
            }
        except (TypeError, ValueError):
            continue
    return out


def traded_today(q: dict[str, Any], market: str) -> bool:
    ts = q.get("market_time")
    if not ts:
        return False
    tz = KST if market == "KR" else ETZ
    traded = datetime.fromtimestamp(ts, tz=tz)
    return traded.date() == datetime.now(tz).date()


def price_bucket(pct: float) -> int:
    if pct >= 0:
        return int(pct // MOVE_PCT) * int(MOVE_PCT)
    return -int((-pct) // MOVE_PCT) * int(MOVE_PCT)


# ---------------------------------------------------------------- 뉴스
def parse_rss_items(xml_bytes: bytes) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return []
    items = []
    for el in root.findall(".//item"):
        title = html.unescape((el.findtext("title") or "").strip())
        link = (el.findtext("link") or "").strip()
        pub = (el.findtext("pubDate") or "").strip()
        source_el = el.find("source")
        source = ""
        if source_el is not None:
            source = html.unescape((source_el.text or "").strip())
        if not title or not link:
            continue
        published = parse_pubdate(pub)
        if published is None:
            continue
        items.append({
            "title": title,
            "url": link,
            "source": source or "Google News",
            "published": published,
        })
    return items


def parse_pubdate(s: str) -> datetime | None:
    s = s.strip()
    for fmt in ("%a, %d %b %Y %H:%M:%S %Z", "%a, %d %b %Y %H:%M:%S %z"):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=ZoneInfo("UTC"))
            return dt.astimezone(KST)
        except ValueError:
            continue
    return None


def fetch_news(now: datetime) -> list[dict[str, Any]]:
    cutoff = now - timedelta(minutes=NEWS_WINDOW_MIN)
    seen_urls: set[str] = set()
    out: list[dict[str, Any]] = []
    for lang, query in NEWS_QUERIES:
        if lang == "ko":
            params = {"q": query, "hl": "ko", "gl": "KR", "ceid": "KR:ko"}
        else:
            params = {"q": query, "hl": "en-US", "gl": "US", "ceid": "US:en"}
        url = GNEWS + "?" + urllib.parse.urlencode(params)
        code, body = http_request(url)
        if code != 200:
            print("뉴스 조회 실패(%s): HTTP %s" % (lang, code), file=sys.stderr)
            continue
        for it in parse_rss_items(body):
            if it["published"] < cutoff:
                continue
            if it["url"] in seen_urls:
                continue
            if not is_relevant_news(it["title"]):
                continue
            key = news_dedupe_key(it["title"])
            if key in seen_urls:
                continue
            seen_urls.add(it["url"])
            seen_urls.add(key)
            it["ticker"] = match_ticker(it["title"])
            out.append(it)
    out.sort(key=lambda x: x["published"], reverse=True)
    return out[:25]


def alias_in_title(title: str, alias: str) -> bool:
    if re.search(r"[A-Za-z]", alias) and len(alias) <= 5:
        return re.search(r"(?i)\b" + re.escape(alias) + r"\b", title) is not None
    return alias.lower() in title.lower()


def match_ticker(title: str) -> str:
    for w in WATCHLIST:
        for a in w["aliases"]:
            if alias_in_title(title, a):
                return w["ticker"]
    return ""


def is_relevant_news(title: str) -> bool:
    if match_ticker(title):
        return True
    if KW_MAJOR.search(title) and re.search(r"반도체|인공지능|\bAI\b|증시|주식|금융", title, re.I):
        return True
    return False


def news_dedupe_key(title: str) -> str:
    s = re.sub(r"\s+", " ", title).strip().lower()
    s = re.sub(r"\s+-\s+.*$", "", s)
    return s


# ---------------------------------------------------------------- Gemini
def gemini_judge(cands: list[dict[str, Any]]) -> dict[str, dict[str, Any]] | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        return None
    model = os.environ.get("GEMINI_MODEL", "").strip() or DEFAULT_MODEL
    url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model
    slim = []
    for c in cands:
        slim.append({
            "id": c["id"],
            "kind": c["kind"],
            "title": c.get("title") or c.get("name"),
            "ticker": c.get("ticker") or "",
            "change_pct": c.get("change_pct"),
            "source": c.get("source") or "",
            "published_at": c.get("published_at") or "",
            "snippet": c.get("summary") or "",
        })
    body = {
        "contents": [{"parts": [{"text": PROMPT % json.dumps(slim, ensure_ascii=False)}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "id": {"type": "STRING"},
                        "major": {"type": "BOOLEAN"},
                        "summary": {"type": "STRING"},
                        "ticker": {"type": "STRING"},
                    },
                    "required": ["id", "major", "summary"],
                },
            },
        },
    }
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    for attempt in range(3):
        try:
            code, resp = http_request(
                url, data=raw,
                headers={"Content-Type": "application/json", "x-goog-api-key": key},
                timeout=60, retries=1,
            )
            if code == 200:
                txt = json.loads(resp.decode("utf-8"))["candidates"][0]["content"]["parts"][0]["text"]
                out = json.loads(txt)
                return {str(o["id"]): o for o in out if isinstance(o, dict) and "id" in o}
            print("Gemini 응답 오류: HTTP %s" % code, file=sys.stderr)
            if code not in (429, 500, 503):
                return None
        except Exception as e:  # 키가 담긴 정보는 출력하지 않는다
            print("Gemini 호출 실패: %s" % type(e).__name__, file=sys.stderr)
        time.sleep(5 * (attempt + 1))
    return None


def heuristic_major(c: dict[str, Any]) -> bool:
    if c["kind"] == "price":
        return abs(c.get("change_pct") or 0) >= MOVE_PCT
    text = "%s %s" % (c.get("title") or "", c.get("summary") or "")
    return bool(KW_MAJOR.search(text))


# ---------------------------------------------------------------- 상태/웹훅
def load_state() -> dict[str, Any]:
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    st.setdefault("seen", {})
    return st


def save_state(st: dict[str, Any], now: datetime) -> None:
    cut = now - timedelta(days=PRUNE_DAYS)
    kept = {}
    for k, v in st["seen"].items():
        try:
            if datetime.fromisoformat(v) >= cut:
                kept[k] = v
        except (TypeError, ValueError):
            continue
    st["seen"] = kept
    st["last_run_date"] = now.strftime("%Y-%m-%d")
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def auth_header(secret: str) -> tuple[str, str]:
    tmpl = os.environ.get("WEBHOOK_AUTH_HEADER", "").strip() or "Authorization: Bearer <secret>"
    has_ph = "<secret>" in tmpl or "{secret}" in tmpl
    tmpl = tmpl.replace("<secret>", secret).replace("{secret}", secret)
    if ":" in tmpl:
        name, value = tmpl.split(":", 1)
    else:
        name, value = tmpl, secret
    if not has_ph and ":" in tmpl:
        value = value
    return name.strip(), value.strip()


def post_webhook(payload: dict[str, Any]) -> None:
    url = os.environ.get("WEBHOOK_URL", "").strip()
    secret = os.environ.get("WEBHOOK_SECRET", "").strip()
    if not url:
        raise RuntimeError("WEBHOOK_URL 이 설정되지 않음")
    if not secret:
        raise RuntimeError("WEBHOOK_SECRET 이 설정되지 않음")
    headers = {"Content-Type": "application/json"}
    n, v = auth_header(secret)
    headers[n] = v
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    last = None
    for i, wait in enumerate([0, 2, 5, 10]):
        if wait:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                if resp.status < 300:
                    return
                last = "HTTP %s" % resp.status
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, TimeoutError):
            last = "network"
        print("웹훅 전송 실패(%s), 재시도 %d" % (last, i + 1))
    raise RuntimeError("웹훅 실패: %s" % last)


def news_id(url: str) -> str:
    return "news:" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------- 메인
def build_candidates(now: datetime, markets: set[str], quotes: dict[str, dict[str, Any]],
                     news: list[dict[str, Any]], state: dict[str, Any],
                     ignore_seen: bool) -> list[dict[str, Any]]:
    cands: list[dict[str, Any]] = []
    for w in WATCHLIST:
        if w["market"] not in markets:
            continue
        q = quotes.get(w["ticker"])
        if not q or not traded_today(q, w["market"]):
            continue
        pct = q["change_pct"]
        if abs(pct) < MOVE_PCT:
            continue
        bucket = price_bucket(pct)
        tz = KST if w["market"] == "KR" else ETZ
        day = datetime.now(tz).strftime("%Y-%m-%d")
        sid = "price:%s:%s:%s" % (w["ticker"], day, bucket)
        if not ignore_seen and sid in state["seen"]:
            continue
        title = "%s %s%%" % (w["name"], ("%+.1f" % pct))
        cands.append({
            "id": sid,
            "kind": "price",
            "title": title,
            "ticker": w["ticker"],
            "name": w["name"],
            "change_pct": round(pct, 2),
            "source": "Yahoo Finance",
            "url": "https://finance.yahoo.com/quote/%s" % urllib.parse.quote(w["ticker"]),
            "published_at": now.strftime("%Y-%m-%dT%H:%M:%S+09:00"),
            "summary": "%s 가 장중 %+.2f%% 움직였습니다." % (w["name"], pct),
        })
    for n in news:
        sid = news_id(n["url"])
        if not ignore_seen and sid in state["seen"]:
            continue
        cands.append({
            "id": sid,
            "kind": "news",
            "title": n["title"],
            "ticker": n.get("ticker") or "",
            "change_pct": None,
            "source": n["source"],
            "url": n["url"],
            "published_at": n["published"].strftime("%Y-%m-%dT%H:%M:%S+09:00"),
            "summary": n["title"],
        })
    return cands


def to_item(c: dict[str, Any], summary: str) -> dict[str, Any]:
    item = {
        "title": c["title"],
        "ticker": c.get("ticker") or "",
        "summary": summary,
        "url": c.get("url") or "",
        "source": c.get("source") or "",
        "published_at": c.get("published_at") or "",
        "change_pct": c.get("change_pct"),
    }
    return item


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="웹훅/상태 저장 없이 결과만 출력")
    ap.add_argument("--no-gemini", action="store_true", help="Gemini 호출 안 함")
    ap.add_argument("--force", action="store_true", help="장 시간이 아니어도 검사(한·미 모두)")
    ap.add_argument("--test-webhook", action="store_true",
                    help="빈 items 로 웹훅만 시험(알림 없음, 상태 저장 안 함)")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    now = now_kst()
    if args.test_webhook:
        payload = {"items": []}
        if args.dry_run:
            print("[dry-run] 테스트 웹훅 생략. 보낼 내용: {\"items\":[]}")
            return 0
        post_webhook(payload)
        print("웹훅 테스트 전송 완료 (items 빈 목록)")
        return 0

    markets = open_markets(now)
    scheduled = os.environ.get("GITHUB_EVENT_NAME", "") == "schedule"
    if args.force:
        markets = {"KR", "US"}
        print("강제 실행: 한·미 모두 검사 (%s KST)" % now.strftime("%Y-%m-%d %H:%M"))
    elif not markets:
        if scheduled:
            print("장 시간이 아니라서 건너뜀 (%s KST)" % now.strftime("%Y-%m-%d %H:%M"))
        else:
            print("장 시간이 아님 (%s KST). --force 로 검사할 수 있어요." % now.strftime("%Y-%m-%d %H:%M"))
        return 0
    else:
        print("검사 구간: %s / %s KST" % (",".join(sorted(markets)), now.strftime("%Y-%m-%d %H:%M")))

    state = load_state()
    quotes = fetch_quotes()
    print("시세: %d/%d개" % (len(quotes), len(WATCHLIST)))
    news = fetch_news(now)
    print("최근 %d분 뉴스: %d건" % (NEWS_WINDOW_MIN, len(news)))
    if args.verbose:
        for n in news:
            print("  - %s [%s] %s" % (n["published"].strftime("%H:%M"), n["ticker"] or "-", n["title"][:70]))

    cands = build_candidates(now, markets, quotes, news, state, ignore_seen=False)
    print("새 후보: %d건" % len(cands))
    for c in cands:
        extra = ""
        if c.get("change_pct") is not None:
            extra = " %+0.2f%%" % c["change_pct"]
        print("  후보: %s [%s]%s %s" % (c["kind"], c.get("ticker") or "-", extra, c["title"][:80]))

    items: list[dict[str, Any]] = []
    used = "없음(후보 없음)"
    if cands:
        verdicts = None
        if not args.no_gemini:
            verdicts = gemini_judge(cands)
        used = "Gemini" if verdicts is not None else "규칙만(Gemini 사용 안 함/실패)"
        for c in cands:
            v = verdicts.get(c["id"]) if verdicts is not None else None
            if v is not None:
                major = bool(v.get("major"))
                summ = (v.get("summary") or c["title"])[:300]
                if v.get("ticker"):
                    c["ticker"] = v["ticker"]
            else:
                major = heuristic_major(c)
                summ = c.get("summary") or c["title"]
            if major:
                items.append(to_item(c, summ))
    print("판정 방식: %s / 중요 이슈: %d건" % (used, len(items)))

    payload = {"items": items}
    if args.dry_run:
        print("[dry-run] 웹훅/상태 저장 생략. 보낼 내용:")
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    if items:
        post_webhook(payload)
        print("웹훅 전송 완료")
    for c in cands:
        state["seen"][c["id"]] = now.isoformat()
    save_state(state, now)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("오류: %s" % e, file=sys.stderr)
        sys.exit(1)
