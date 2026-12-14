"""Second pass for hospitals that still have no companion quote.

Guesses common visitor-policy paths, follows more languages of
patient/visitor links, and retries http/https. Appends to hits.jsonl.
"""

from __future__ import annotations

import csv
import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from crawl_visitors import (
    DIRECTORY,
    HITS,
    NOISE,
    PageParser,
    RULE,
    fetch,
    same_site,
    sentences,
)

ROOT = Path(__file__).resolve().parent
QUOTES = ROOT / "data" / "companion_quotes.csv"
SEEN2 = ROOT / "data" / "crawl" / "seen_gaps.txt"
LOG2 = ROOT / "data" / "crawl" / "crawl_gaps_log.txt"
WORKERS = 10
PAUSE_S = 0.15

PRIORITY = {
    "Italy",
    "Spain",
    "France",
    "People's Republic of China",
    "South Korea",
    "Brazil",
    "India",
    "Indonesia",
    "Russia",
    "Nigeria",
    "Mexico",
    "Poland",
    "Portugal",
    "Argentina",
    "Belgium",
    "Sweden",
    "Norway",
    "Denmark",
    "Finland",
    "Czech Republic",
    "Greece",
    "Turkey",
    "Taiwan",
    "Thailand",
    "Vietnam",
    "Malaysia",
    "Philippines",
    "Egypt",
    "South Africa",
    "Chile",
    "Colombia",
    "Peru",
    "Ukraine",
    "Romania",
    "Hungary",
    "Ireland",
    "Netherlands",
    "Switzerland",
    "Austria",
}

PATHS_BY_COUNTRY = {
    "Italy": ("/orari-visita", "/orari-delle-visite", "/visite", "/informazioni-per-i-visitatori"),
    "Spain": ("/horarios-de-visita", "/visitas", "/informacion-para-visitantes", "/pacientes-y-visitantes"),
    "France": ("/visites", "/horaires-de-visite", "/patients-et-visiteurs", "/infos-pratiques/visites"),
    "People's Republic of China": ("/探视", "/探视须知", "/住院须知", "/患者服务"),
    "South Korea": ("/면회", "/면회안내", "/입원안내", "/guide/visit"),
    "Brazil": ("/horario-de-visitas", "/visitas", "/informacoes-para-visitantes"),
    "Portugal": ("/horario-de-visitas", "/visitas", "/informacoes-para-visitantes"),
    "Japan": ("/面会", "/面会について", "/入院案内", "/guide/inpatient"),
    "Germany": ("/besuchszeiten", "/besuchsregelungen", "/patienten-und-besucher"),
    "Austria": ("/besuchszeiten", "/besucher", "/patienten-und-besucher"),
    "Turkey": ("/ziyaret", "/ziyaret-saatleri", "/refakat"),
    "Poland": ("/odwiedziny", "/dla-odwiedzajacych"),
    "Netherlands": ("/bezoektijden", "/bezoek", "/bezoekers"),
    "Russia": ("/posetitelyam", "/poseshchenie", "/patsientam"),
    "India": ("/visiting-hours", "/patients-and-visitors", "/visitor-guidelines"),
    "Indonesia": ("/jam-besuk", "/visiting-hours", "/informasi-pengunjung"),
}
DEFAULT_PATHS = (
    "/visiting-hours",
    "/patients-and-visitors",
    "/visitor-guidelines",
    "/visiting-times",
)

LINK_HINTS = re.compile(
    r"visitor|visiting|visitation|visiting-hours|overnight|"
    r"patients-and-visitors|patients-visitors|for-visitors|"
    r"besuch|besucher|besuchszeit|besuchsregel|angeh|"
    r"horaire.?de.?visite|visiteurs|accompagnant|"
    r"orari.?visit|visitatori|orari-delle-visite|"
    r"horario.?de.?visita|visitantes|acompa|"
    r"visita[cç][aã]o|acompanhante|hor[aá]rio.?de.?visita|"
    r"面会|付き添|探望|探视|陪护|陪護|住院|入院|"
    r"면회|보호자|입원|"
    r"посещ|посетител|"
    r"ziyaret|refakat|"
    r"odwiedzin|"
    r"návštěv|navstev|"
    r"látogat|"
    r"bezoek|"
    r"besök|besøk|besøg|"
    r"vierail|"
    r"επισκεπ|"
    r"مرافق|زيارة|"
    r"inpatient|住院须知|患者指南|患者さま",
    re.I,
)

SKIP_LINK = re.compile(
    r"home-visit|home_visit|first-visit|travel|parking|career|job|news|"
    r"donation|shop|login|cookie|facebook|twitter|instagram",
    re.I,
)

POLICY = re.compile(
    r"overnight|may stay|can stay|remain overnight|stay with|bedside|"
    r"visiting hours|visiting times|visitor|visitors|support person|"
    r"care partner|one adult|two visitors|"
    r"besuchszeit|besucher|angeh[oö]rige|übernacht|"
    r"horaires? de visite|accompagnant|visiteurs?|"
    r"orari di visita|visitatori|un visiteur|due visitatori|"
    r"orario di visita|consentit[oa]|ammess[oa]|"
    r"horario de visita|acompa[nñ]ante|visitantes?|"
    r"hor[aá]rio de visita|acompanhante|"
    r"面会|付き添|探望|探视|陪护|陪護|陪床|留宿|"
    r"면회|보호자|"
    r"посещен|навещен|посетител|"
    r"ziyaret|refakat|"
    r"penunggu|"
    r"người nhà|"
    r"مرافق|"
    r"odwiedzin|"
    r"návštěv|"
    r"látogat|"
    r"bezoek|"
    r"besök|besøk",
    re.I,
)


def extract(text: str) -> list[str]:
    kept = []
    for sent in sentences(text):
        if NOISE.search(sent):
            continue
        if POLICY.search(sent) and RULE.search(sent):
            kept.append(sent)
    scored = []
    for sent in kept:
        score = 0
        if re_search_overnight(sent):
            score += 3
        if any(ch.isdigit() for ch in sent):
            score += 1
        if POLICY.search(sent):
            score += 1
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


def re_search_overnight(sent: str) -> bool:
    import re
    return bool(
        re.search(
            r"overnight|night|过夜|留宿|nuit|nacht|noche|noite|övernatt|pernott",
            sent,
            re.I,
        )
    )


def origin(url: str) -> str:
    p = urllib.parse.urlparse(url)
    if not p.scheme:
        return ""
    return f"{p.scheme}://{p.netloc}"


def guess_urls(home: str, country: str) -> list[str]:
    base = origin(home).rstrip("/")
    if not base:
        return []
    paths = PATHS_BY_COUNTRY.get(country, DEFAULT_PATHS)
    return [base + path for path in paths]


def pick_links(home: str, links: list[tuple[str, str]], limit: int = 8) -> list[str]:
    chosen = []
    seen = set()
    for href, label in links:
        href = href.split("#", 1)[0]
        if not href.startswith("http") or not same_site(home, href):
            continue
        blob = href + " " + label
        if SKIP_LINK.search(blob) or not LINK_HINTS.search(blob):
            continue
        if href in seen:
            continue
        seen.add(href)
        chosen.append(href)
        if len(chosen) >= limit:
            break
    return chosen


def fetch_any(urls: list[str]) -> tuple[str, str] | None:
    for url in urls:
        got = fetch(url)
        time.sleep(PAUSE_S)
        if got:
            return got
    return None


def crawl_one(row: dict) -> dict:
    site = row["website"]
    result = {
        "id": row["id"],
        "name": row["name"],
        "country": row.get("country", ""),
        "website": site,
        "pages": [],
        "quotes": [],
        "quote_pages": [],
        "status": "ok",
    }
    candidates = [site]
    if site.startswith("http://"):
        candidates.append("https://" + site[len("http://") :])
    elif site.startswith("https://"):
        candidates.append("http://" + site[len("https://") :])
    home = fetch_any(candidates)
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
    quotes = [(final, sent) for sent in extract("".join(parser.parts))]
    pages = [final]
    to_fetch = pick_links(final, parser.links, limit=6)
    for guessed in guess_urls(final, row.get("country", "")):
        if guessed not in to_fetch and guessed not in pages:
            to_fetch.append(guessed)
    to_fetch = to_fetch[:8]
    for link in to_fetch:
        got = fetch(link)
        time.sleep(PAUSE_S)
        if not got:
            continue
        url, body = got
        if url in pages:
            continue
        pages.append(url)
        p2 = PageParser(url)
        try:
            p2.feed(body)
        except Exception:
            continue
        for sent in extract("".join(p2.parts)):
            quotes.append((url, sent))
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


def quoted_ids() -> set[str]:
    ids: set[str] = set()
    if QUOTES.exists():
        for row in csv.DictReader(QUOTES.open(encoding="utf-8-sig")):
            ids.add(row["hospital_id"])
    return ids


def load_gap_seen() -> set[str]:
    if not SEEN2.exists():
        return set()
    return {line.strip() for line in SEEN2.read_text(encoding="utf-8").splitlines() if line.strip()}


def main() -> None:
    have = quoted_ids()
    gap_seen = load_gap_seen()
    rows = []
    seen_id = set()
    for line in DIRECTORY.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if row["id"] in have or row["id"] in gap_seen or row["id"] in seen_id:
            continue
        seen_id.add(row["id"])
        rows.append(row)
    rows.sort(key=lambda r: (0 if r.get("country") in PRIORITY else 1, r.get("country") or "", r.get("name") or ""))
    print(f"todo {len(rows)} without quotes", flush=True)
    done = 0
    HITS.parent.mkdir(parents=True, exist_ok=True)
    with HITS.open("a", encoding="utf-8") as hits, SEEN2.open("a", encoding="utf-8") as seen_fh, LOG2.open("a", encoding="utf-8") as log:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            futures = {pool.submit(crawl_one, row): row for row in rows}
            for fut in as_completed(futures):
                row = futures[fut]
                try:
                    result = fut.result()
                except Exception as exc:
                    result = {
                        "id": row["id"],
                        "name": row["name"],
                        "country": row.get("country", ""),
                        "website": row["website"],
                        "pages": [],
                        "quotes": [],
                        "status": type(exc).__name__,
                    }
                if result.get("quotes"):
                    pages_for = result.get("quote_pages") or []
                    for i, quote in enumerate(result["quotes"]):
                        hits.write(
                            json.dumps(
                                {
                                    "id": result["id"],
                                    "name": result["name"],
                                    "country": result["country"],
                                    "website": result["website"],
                                    "pages": result["pages"],
                                    "source_url": pages_for[i]
                                    if i < len(pages_for)
                                    else (result["pages"][-1] if result["pages"] else result["website"]),
                                    "quote": quote,
                                },
                                ensure_ascii=False,
                            )
                            + "\n"
                        )
                    hits.flush()
                seen_fh.write(result["id"] + "\n")
                seen_fh.flush()
                done += 1
                if done % 25 == 0 or result.get("quotes"):
                    line = f"{done}/{len(rows)}\t{result.get('status')}\t{result.get('country')}\t{result.get('name')}\t{len(result.get('quotes') or [])}"
                    log.write(line + "\n")
                    log.flush()
                    print(line, flush=True)


if __name__ == "__main__":
    main()
