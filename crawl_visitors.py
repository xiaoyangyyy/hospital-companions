"""Open hospital homepages and visitor-policy pages, and keep companion sentences.

A sentence is kept when it talks about visiting or staying with a patient
and states a count, an age, an overnight rule, or who may stay.
Quotes are copied from the page text. Missing numbers stay empty later.
"""

from __future__ import annotations

import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / "data" / "directory.jsonl"
HITS = ROOT / "data" / "crawl" / "hits.jsonl"
SEEN = ROOT / "data" / "crawl" / "seen.txt"
LOG = ROOT / "data" / "crawl" / "crawl_log.txt"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
TIMEOUT_S = 18
MAX_BYTES = 1_500_000
PAUSE_S = 0.4
WORKERS = 8

LINK_HINTS = re.compile(
    r"visitor|visiting|visitation|visiting-hours|visiting_hours|overnight|"
    r"care-partner|care_partner|patients-and-visitors|patients-visitors|"
    r"for-visitors|visitor-policy|visitor-guidelines|"
    r"besuch|besucher|besuchszeit|besuchsregel|"
    r"horaires?-de-visite|visiteurs|"
    r"horario.?de.?visita|visitantes|"
    r"visita[cç][aã]o|"
    r"面会|付き添|探望|探视|陪护|陪護|"
    r"면회|"
    r"посещен|"
    r"ziyaret|refakat|"
    r"penunggu|"
    r"giờ thăm|"
    r"เยี่ยม|"
    r"مرافق|"
    r"מבקרים|"
    r"επισκεπτ|"
    r"odwiedzin|"
    r"návštěv|"
    r"látogat|"
    r"bezoektijd|bezoekers|"
    r"besökstid|"
    r"besøkstid|"
    r"vierailu",
    re.I,
)

SKIP_LINK = re.compile(
    r"home-visit|home_visit|first-visit|travel|parking|career|job|news|"
    r"donation|shop|login|cookie",
    re.I,
)

TOPIC = re.compile(
    r"visit|visitor|visiting|overnight|companion|support person|care partner|"
    r"caregiver|carer|stay with|bedside|"
    r"besuch|angeh[oö]rige|übernacht|"
    r"visite|accompagnant|nuit|"
    r"visita|acompa[nñ]ante|pernoct|"
    r"acompanhante|pernoite|"
    r"面会|付き添|付き添い|探望|探视|陪护|陪護|陪床|留宿|"
    r"면회|보호자|상주|"
    r"посещ|уход|"
    r"ziyaret|refakat|"
    r"penunggu|menunggu|"
    r"người nhà|ở lại|"
    r"ผู้ดูแล|เฝ้า|"
    r"مرافق|مبيت|"
    r"מלווה|"
    r"επισκεπ|"
    r"odwiedzin|"
    r"návštěv|"
    r"látogat|"
    r"bezoek|"
    r"övernatt|"
    r"overnatt",
    re.I,
)

RULE = re.compile(
    r"\d|one |two |three |four |overnight|may stay|can stay|allowed|"
    r"related|family|parent|spouse|adult|age|years|"
    r"eine|zwei|drei|nacht|"
    r"un |deux |trois |nuit|"
    r"uno |dos |noche|"
    r"um |dois |noite|"
    r"一人|两人|二人|一名|两名|过夜|留宿|亲属|家属|"
    r"한 명|두 명|"
    r"один|два|"
    r"satu|dua",
    re.I,
)

CTX = ssl.create_default_context()


class PageParser(HTMLParser):
    def __init__(self, base: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base = base
        self._skip = 0
        self.parts: list[str] = []
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._label: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip += 1
        if tag in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "br", "table", "section"}:
            self.parts.append("\n")
        if tag == "a":
            href = dict(attrs).get("href")
            if href:
                self._href = href
                self._label = []

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self._skip:
            self._skip -= 1
        if tag in {"p", "li", "tr", "h1", "h2", "h3", "table"}:
            self.parts.append("\n")
        if tag == "a" and self._href:
            label = " ".join(self._label)
            self.links.append((urllib.parse.urljoin(self.base, self._href), label))
            self._href = None
            self._label = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._label.append(data.strip())
        if self._skip:
            return
        text = data.strip()
        if text:
            self.parts.append(text + " ")


def decode(body: bytes, charset: str | None) -> str:
    for enc in [charset, "utf-8", "utf-8-sig", "gb18030", "shift_jis", "euc-kr", "latin-1"]:
        if not enc:
            continue
        try:
            return body.decode(enc)
        except Exception:
            continue
    return body.decode("utf-8", errors="replace")


def fetch(url: str) -> tuple[str, str] | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S, context=CTX) as resp:
            ctype = resp.headers.get("Content-Type", "")
            if "html" not in ctype and "text" not in ctype and ctype:
                return None
            raw = resp.read(MAX_BYTES)
            charset = None
            if "charset=" in ctype:
                charset = ctype.split("charset=", 1)[1].split(";")[0].strip().strip("\"'")
            final = resp.geturl()
            return final, decode(raw, charset)
    except Exception:
        return None


def same_site(a: str, b: str) -> bool:
    ha = urllib.parse.urlparse(a).hostname or ""
    hb = urllib.parse.urlparse(b).hostname or ""
    ha = ha.lower().removeprefix("www.")
    hb = hb.lower().removeprefix("www.")
    return bool(ha) and (ha == hb or ha.endswith("." + hb) or hb.endswith("." + ha))


def sentences(text: str) -> list[str]:
    text = re.sub(r"[ \t]+", " ", text)
    chunks: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = re.split(r"(?<=[。．.!?？])\s+", line)
        for part in parts:
            part = part.strip()
            if 24 <= len(part) <= 500:
                chunks.append(part)
    return chunks


POLICY = re.compile(
    r"overnight|may stay|can stay|remain overnight|stay with|bedside|"
    r"visiting hours|visitor|visitors|support person|care partner|"
    r"one adult|two visitors|visitors? (?:are|may|must)|"
    r"besuchszeit|besucher|angeh[oö]rige|übernacht|"
    r"horaires? de visite|accompagnant|visiteurs?|"
    r"horario de visita|acompa[nñ]ante|visitantes?|"
    r"hor[aá]rio de visita|acompanhante|"
    r"面会|付き添|探望|探视|陪护|陪護|陪床|留宿|"
    r"면회|보호자|"
    r"посещен|навещен|"
    r"ziyaret|refakat|"
    r"penunggu|"
    r"người nhà|"
    r"مرافق|"
    r"מבקרים|"
    r"επισκεπτ|"
    r"odwiedzin|"
    r"návštěv|"
    r" látogat|"
    r"bezoek|"
    r"besök",
    re.I,
)

NOISE = re.compile(
    r"home visit|first visit|clinic visit|office visit|during a visit|"
    r"cookie|newsletter|press release|announced the",
    re.I,
)


def extract(text: str) -> list[str]:
    kept = []
    for sent in sentences(text):
        if NOISE.search(sent):
            continue
        if POLICY.search(sent) and RULE.search(sent):
            kept.append(sent)
    # Prefer sentences that look like rules, cap per page.
    scored = []
    for sent in kept:
        score = 0
        if re.search(r"overnight|night|过夜|留宿|nuit|nacht|noche|noite|övernatt", sent, re.I):
            score += 3
        if re.search(r"\d", sent):
            score += 1
        if re.search(r"related|family|parent|spouse|亲属|家属|accompagn", sent, re.I):
            score += 2
        scored.append((score, sent))
    scored.sort(key=lambda x: -x[0])
    out = []
    seen = set()
    for score, sent in scored:
        if score < 1:
            continue
        key = sent.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(sent)
        if len(out) >= 12:
            break
    return out


def pick_links(home: str, links: list[tuple[str, str]]) -> list[str]:
    chosen = []
    seen = set()
    for href, label in links:
        href = href.split("#", 1)[0]
        if not href.startswith("http"):
            continue
        if not same_site(home, href):
            continue
        blob = href + " " + label
        if SKIP_LINK.search(blob) or not LINK_HINTS.search(blob):
            continue
        if href in seen:
            continue
        seen.add(href)
        chosen.append(href)
        if len(chosen) >= 4:
            break
    return chosen


def load_seen() -> set[str]:
    if not SEEN.exists():
        return set()
    return {line.strip() for line in SEEN.read_text(encoding="utf-8").splitlines() if line.strip()}


def crawl_one(row: dict) -> dict:
    site = row["website"]
    result = {"id": row["id"], "name": row["name"], "country": row.get("country", ""), "website": site, "pages": [], "quotes": [], "quote_pages": [], "status": "ok"}
    home = fetch(site)
    time.sleep(PAUSE_S)
    if not home:
        result["status"] = "home_failed"
        return result
    final, html = home
    parser = PageParser(final)
    try:
        parser.feed(html)
    except Exception:
        result["status"] = "parse_failed"
        return result
    text = "".join(parser.parts)
    quotes = [(final, sent) for sent in extract(text)]
    pages = [final]
    for link in pick_links(final, parser.links):
        got = fetch(link)
        time.sleep(PAUSE_S)
        if not got:
            continue
        url, body = got
        pages.append(url)
        p2 = PageParser(url)
        try:
            p2.feed(body)
        except Exception:
            continue
        for sent in extract("".join(p2.parts)):
            quotes.append((url, sent))
        # one more hop if the visitor page itself links a unit-specific policy
        if len(pages) < 6:
            for href, label in p2.links:
                blob = href + " " + label
                if LINK_HINTS.search(blob) and same_site(final, href) and href not in pages:
                    if re.search(r"overnight|pediatric|maternity|icu|陪|面会|visit", blob, re.I):
                        got2 = fetch(href.split("#", 1)[0])
                        time.sleep(PAUSE_S)
                        if not got2:
                            continue
                        u2, b2 = got2
                        pages.append(u2)
                        p3 = PageParser(u2)
                        try:
                            p3.feed(b2)
                        except Exception:
                            continue
                        for sent in extract("".join(p3.parts)):
                            quotes.append((u2, sent))
                        break
    # dedupe quotes, keep page association as the last fetched visitor page when present
    uniq = []
    seen_q = set()
    for page, q in quotes:
        k = q.casefold()
        if k in seen_q:
            continue
        seen_q.add(k)
        uniq.append((page, q))
    result["pages"] = pages
    result["quotes"] = [q for _, q in uniq[:20]]
    result["quote_pages"] = [page for page, _ in uniq[:20]]
    if not uniq:
        result["status"] = "no_quote"
    return result


def main() -> None:
    HITS.parent.mkdir(parents=True, exist_ok=True)
    if not DIRECTORY.exists():
        print("directory missing")
        return
    rows = []
    for line in DIRECTORY.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    seen = load_seen()
    todo = [r for r in rows if r["id"] not in seen]
    print(f"todo {len(todo)} of {len(rows)}", flush=True)
    done = 0
    with HITS.open("a", encoding="utf-8") as hits, SEEN.open("a", encoding="utf-8") as seen_fh, LOG.open("a", encoding="utf-8") as log:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {pool.submit(crawl_one, row): row for row in todo}
            for fut in as_completed(futures):
                row = futures[fut]
                try:
                    result = fut.result()
                except Exception as exc:
                    result = {"id": row["id"], "name": row["name"], "country": row.get("country", ""), "website": row["website"], "pages": [], "quotes": [], "status": type(exc).__name__}
                if result["quotes"]:
                    pages_for = result.get("quote_pages") or []
                    for i, quote in enumerate(result["quotes"]):
                        hits.write(json.dumps({
                            "id": result["id"],
                            "name": result["name"],
                            "country": result["country"],
                            "website": result["website"],
                            "pages": result["pages"],
                            "source_url": pages_for[i] if i < len(pages_for) else (result["pages"][-1] if result["pages"] else result["website"]),
                            "quote": quote,
                        }, ensure_ascii=False) + "\n")
                    hits.flush()
                seen_fh.write(result["id"] + "\n")
                seen_fh.flush()
                done += 1
                if done % 25 == 0 or result["quotes"]:
                    line = f"{done}/{len(todo)}\t{result['status']}\t{result['country']}\t{result['name']}\t{len(result['quotes'])}"
                    log.write(line + "\n")
                    log.flush()
                    print(line, flush=True)


if __name__ == "__main__":
    main()
