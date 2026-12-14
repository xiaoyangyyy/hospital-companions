"""Re-fetch a sample of source pages and confirm each quote is still on the page."""

from __future__ import annotations

import csv
import random
import re
import ssl
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "data" / "companion_quotes.csv"
OUT = ROOT / "data" / "quote_check.csv"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
CTX = ssl.create_default_context()


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "noscript", "svg"}:
            self._skip += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "noscript", "svg"} and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = data.strip()
        if text:
            self.parts.append(text + " ")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def page_text(url: str) -> str | None:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=20, context=CTX) as resp:
            body = resp.read(1_500_000)
        html = body.decode("utf-8", errors="replace")
    except Exception:
        return None
    parser = TextExtractor()
    try:
        parser.feed(html)
    except Exception:
        return None
    return norm("".join(parser.parts))


def main() -> None:
    rows = list(csv.DictReader(SRC.open(encoding="utf-8-sig")))
    random.seed(11)
    sample = random.sample(rows, min(40, len(rows)))
    results = []
    ok = 0
    checked = 0
    for row in sample:
        text = page_text(row["source_url"])
        if text is None:
            status = "fetch_failed"
        else:
            checked += 1
            status = "found" if norm(row["quote"]) in text else "missing"
            if status == "found":
                ok += 1
        results.append({
            "hospital": row["hospital"],
            "source_url": row["source_url"],
            "status": status,
            "quote": row["quote"],
        })
        print(status, row["hospital"], flush=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["hospital", "source_url", "status", "quote"])
        writer.writeheader()
        writer.writerows(results)
    print(f"found {ok} of {checked} fetched, sample {len(sample)}")


if __name__ == "__main__":
    main()
