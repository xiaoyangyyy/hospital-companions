"""Turn crawled companion sentences into a checkable table.

Keeps a sentence when it states who may stay, how many people, an age,
or an overnight rule. Drops navigation leftovers. Each quote must still
appear in the crawl record that produced it.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HITS = ROOT / "data" / "crawl" / "hits.jsonl"
OUT_CSV = ROOT / "data" / "companion_quotes.csv"
OUT_JSONL = ROOT / "data" / "companion_quotes.jsonl"

KEEP = re.compile(
    r"overnight|may stay|can stay|stay overnight|support person|care partner|"
    r"companion|visitor|visiting hours|visiting time|"
    r"übernacht|besucher|besuchszeit|angehörige|"
    r"accompagnant|visiteur|horaires? de visite|"
    r"visitator|orari di visita|orario di visita|"
    r"acompañante|visitante|horario de visita|"
    r"acompanhante|horário de visita|"
    r"过夜|留宿|陪护|陪護|陪床|探视|探望|面会|付き添|"
    r"면회|보호자|"
    r"посещен|"
    r"refakat|ziyaret|"
    r"penunggu|"
    r"người nhà|"
    r"مرافق|"
    r"návštěv|navstev|"
    r"odwiedzin|"
    r"látogat|"
    r"bezoek|"
    r"besökstid|besøkstid",
    re.I,
)

DROP = re.compile(
    r"cookie|javascript|subscribe|newsletter|privacy policy|terms of use|"
    r"all rights reserved|skip to content|you reached this page|"
    r"validate\.perfdrive|botmanager|sie sind hier:|"
    r"herzlich ein|einzahlen|leisure time|directions, overnight|"
    r"rapporti di analisi|sessioni e campagne|2031 visitatori|"
    r"bezoekadres|route naar",
    re.I,
)

COMPANION = re.compile(
    r"visitor|visitors|carer|caregiver|companion|partner|parent|family|"
    r"relative|support person|care partner|loved one|"
    r"besucher|angeh[oö]rige|begleitperson|bezugsperson|"
    r"accompagnant|proche|visiteur|"
    r"acompa[nñ]ante|familiar|visitante|"
    r"acompanhante|"
    r"陪|家属|家属|亲属|访客|訪客|面会|付き添|"
    r"보호자|면회",
    re.I,
)


def number_after(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.I)
    if not m:
        return ""
    return m.group(1)


WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "a": "1", "an": "1",
    "eine": "1", "einen": "1", "zwei": "2", "drei": "3",
    "un": "1", "une": "1", "deux": "2", "trois": "3",
    "uno": "1", "una": "1", "dos": "2", "tres": "3",
    "um": "1", "uma": "1", "dois": "2", "duas": "2",
    "一": "1", "两": "2", "二": "2", "三": "3", "四": "4",
}


def count_in(text: str) -> str:
    m = re.search(
        r"\b(one|two|three|four|a|an|\d+)\s+(?:adult\s+)?(?:visitor|visitors|person|people|companion|companions|care partners?|support persons?|parents?|guardians?)\b",
        text,
        re.I,
    )
    if m:
        raw = m.group(1).lower()
        return WORDS.get(raw, raw)
    m = re.search(r"(\d+)\s*(?:名|人|位)", text)
    if m:
        return m.group(1)
    m = re.search(r"([一两二三])\s*(?:名|人|位)", text)
    if m:
        return WORDS.get(m.group(1), "")
    m = re.search(
        r"\b(eine[nr]?|zwei|drei|un|une|deux|uno|una|dos|maximal|maximum)\s+(\d+|eine[nr]?|zwei|drei)?\s*(?:weitere[nr]?\s*)?(?:besucher|accompagn|visiteur|visitante)",
        text,
        re.I,
    )
    if m:
        raw = (m.group(2) or m.group(1) or "").lower()
        if raw.isdigit():
            return raw
        return WORDS.get(raw, "")
    m = re.search(r"(?:maximal|maximum|max\.?)\s*(\d+)", text, re.I)
    if m and re.search(r"besucher|visitor|visit", text, re.I):
        return m.group(1)
    return ""


def min_age(text: str) -> str:
    m = re.search(
        r"(?:at least|aged?|age of|must be|over|older than|minimum age(?: of)?)\s*(\d{1,2})",
        text,
        re.I,
    )
    if m:
        return m.group(1)
    m = re.search(r"(\d{1,2})\s*(?:years?(?: of age)?|岁|歲|ans|Jahre|años|anos)", text, re.I)
    if m and re.search(r"overnight|stay|陪|面会|visit|accompagn|besuch|noche|nuit", text, re.I):
        return m.group(1)
    m = re.search(r"(?:under|younger than|below)\s*(\d{1,2})", text, re.I)
    if m:
        return ""
    return ""


def overnight(text: str) -> str:
    if not re.search(r"overnight|stay the night|remain overnight|过夜|留宿|陪床|nuit|übernacht|pernoct|pernoite|övernatt", text, re.I):
        return ""
    if not COMPANION.search(text):
        return ""
    if re.search(r"not (?:permitted|allowed|able)|cannot|may not|no overnight|禁止|不得|不可|nicht", text, re.I):
        return "no"
    return "yes"


def kinship(text: str) -> str:
    if re.search(
        r"need not be related|not (?:need to be|required to be) related|regardless of (?:relationship|relation)|"
        r"regardless of whether the visitors are legally related|"
        r"does not have to be (?:a )?family|不必.*亲属|无需亲属|不限亲属",
        text,
        re.I,
    ):
        return "no"
    if re.search(
        r"must be (?:a )?(?:family|relative|related)|immediate family only|family members only|"
        r"limited to immediate family|restricted to family|only members of the immediate family|"
        r"only visit immediate family|visitors limited to immediate family|"
        r"亲属|家属陪|直系|"
        r"only (?:parents|family)",
        text,
        re.I,
    ):
        return "yes"
    return "unstated"


def unit(text: str) -> str:
    if re.search(r"pediatric|paediatric|children'?s ward|child patient|儿科|小児|pédiatri|kinder", text, re.I):
        return "pediatric"
    if re.search(r"maternity|labour|labor|obstetric|birth|分娩|产科|産科|maternit", text, re.I):
        return "maternity"
    if re.search(r"\bICU\b|intensive care|重症|intensiv", text, re.I):
        return "icu"
    if re.search(r"emergency|急诊|救急|urgenc", text, re.I):
        return "emergency"
    return "unspecified"


def main() -> None:
    if not HITS.exists():
        print("no hits yet")
        return
    rows = []
    seen = set()
    for line in HITS.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        quote = rec["quote"].strip()
        if len(quote) < 28 or DROP.search(quote) or not KEEP.search(quote):
            continue
        if quote.lower().startswith("plan your overnight"):
            continue
        if re.search(r"overnight stay", quote, re.I) and not COMPANION.search(quote):
            continue
        if "übernachten" in quote.lower() and not COMPANION.search(quote):
            continue
        key = (rec["id"], quote.casefold())
        if key in seen:
            continue
        seen.add(key)
        pages = rec.get("pages") or []
        rows.append({
            "hospital_id": rec["id"],
            "hospital": rec["name"],
            "country": rec.get("country", ""),
            "website": rec.get("website", ""),
            "source_url": rec.get("source_url") or (pages[-1] if pages else rec.get("website", "")),
            "unit": unit(quote),
            "overnight": overnight(quote),
            "people_count": count_in(quote),
            "min_age": min_age(quote),
            "must_be_related": kinship(quote),
            "quote": quote,
        })
    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "hospital_id", "hospital", "country", "website", "source_url", "unit",
        "overnight", "people_count", "min_age", "must_be_related", "quote",
    ]
    with OUT_CSV.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with OUT_JSONL.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    hospitals = {r["hospital_id"] for r in rows}
    countries = {r["country"] for r in rows if r["country"]}
    print(f"quotes {len(rows)} hospitals {len(hospitals)} countries {len(countries)}")


if __name__ == "__main__":
    main()
