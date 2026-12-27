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
from html.parser import HTMLParser

BASE_URL = (os.environ.get("SGO_URL") or "https://sgo.e-mordovia.ru").rstrip("/")
COOKIE = (os.environ.get("SGO_COOKIE") or "").strip()
REPORT_URL = (os.environ.get("SGO_REPORT_URL") or "").strip()
REPORT_HTML_FILE = (os.environ.get("SGO_REPORT_HTML_FILE") or "").strip()

CANDIDATE_PATHS = [
    "/webapi/auth/context",
    "/webapi/reports/studenttotal",
    "/webapi/student/diary",
    "/webapi/diary",
    "/webapi/reports/grades",
]


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_td = False
        self.rows = []
        self.current_row = []
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag in ("tr",):
            self.current_row = []
        elif tag in ("td", "th"):
            self.in_td = True
            self.buf = []

    def handle_data(self, data):
        if self.in_td:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.in_td:
            text = re.sub(r"\s+", " ", html.unescape("".join(self.buf))).strip()
            self.current_row.append(text)
            self.in_td = False
        elif tag == "tr" and self.current_row:
            if any(self.current_row):
                self.rows.append(self.current_row)
            self.current_row = []


def http_get(url: str, referer: str | None = None):
    headers = {
        "Accept": "application/json, text/html, */*",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/156.0.0.0 YaBrowser/26.12.0.0 Safari/537.36"
        ),
        "Referer": referer or f"{BASE_URL}/authorize/accounts",
        "X-Requested-With": "XMLHttpRequest",
    }
    if COOKIE:
        headers["Cookie"] = COOKIE

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return resp.status, body
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body
    except Exception as e:
        return 0, str(e)


def detect_trimester(text: str) -> str:
    m = re.search(r"([1-4])\s*(?:триместр|четверть)", text, flags=re.IGNORECASE)
    return m.group(1) if m else "2"


def make_id(trimester: str, subject: str, date_str: str, value) -> str:
    raw = f"{trimester}|{subject}|{date_str}|{value}".encode("utf-8")
    return "sgo-" + hashlib.sha1(raw).hexdigest()[:10]


def parse_report_html(raw_html: str):
    trimester = detect_trimester(raw_html)
    parser = TableParser()
    parser.feed(raw_html)

    grades_by_trimester = {trimester: {}}
    homework_by_subject = {}

    for row in parser.rows:
        if len(row) < 2:
            continue
        subject = row[0].strip()
        if not subject or subject.lower() in ("предмет", "итого", "средний балл"):
            continue

        subj_grades = []
        for idx, cell in enumerate(row[1:], start=1):
            # Ищем одиночные оценки 2..5 (в т.ч. через пробел/запятую)
            tokens = re.findall(r"(?<!\d)([2-5])(?!\d)", cell)
            for t_idx, tok in enumerate(tokens):
                val = int(tok)
                date_label = f"col-{idx}-{t_idx}"
                subj_grades.append({
                    "id": make_id(trimester, subject, date_label, val),
                    "value": val,
                    "date": date_label,
                    "type": "Отчёт",
                })

            # Если в ячейке похоже на текст ДЗ
            if len(cell) >= 8 and not re.fullmatch(r"[\d.,\s-]+", cell):
                homework_by_subject.setdefault(subject, []).append({
                    "id": make_id(trimester, subject, f"hw-{idx}", cell),
                    "date": "",
                    "text": cell,
                })

        if subj_grades:
            grades_by_trimester[trimester][subject] = subj_grades

    return grades_by_trimester, homework_by_subject


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/incoming.json"

    if not COOKIE and not REPORT_HTML_FILE:
        print("ERROR: SGO_COOKIE is empty.", file=sys.stderr)
        sys.exit(4)

    auth_ctx = None
    endpoints = {}

    if COOKIE:
        for path in CANDIDATE_PATHS:
            status, body = http_get(f"{BASE_URL}{path}", f"{BASE_URL}/")
            print(f"GET {path} -> status={status}")
            if status == 200:
                try:
                    parsed = json.loads(body)
                    endpoints[path] = parsed
                    if path == "/webapi/auth/context":
                        auth_ctx = parsed
                except json.JSONDecodeError:
                    endpoints[path] = {"raw_len": len(body)}

    report_html = ""
    if REPORT_HTML_FILE and os.path.exists(REPORT_HTML_FILE):
        with open(REPORT_HTML_FILE, "r", encoding="utf-8", errors="replace") as f:
            report_html = f.read()
        print(f"Loaded report HTML from {REPORT_HTML_FILE} ({len(report_html)} chars)")
    elif REPORT_URL and COOKIE:
        full_url = REPORT_URL if REPORT_URL.startswith("http") else f"{BASE_URL}{REPORT_URL}"
        status, body = http_get(full_url, f"{BASE_URL}/")
        print(f"GET report -> status={status}, len={len(body)}")
        if status == 200:
            report_html = body

    grades_by_trimester = {}
    homework_by_subject = {}

    if report_html:
        grades_by_trimester, homework_by_subject = parse_report_html(report_html)

    total_grades = sum(
        len(items)
        for subj_map in grades_by_trimester.values()
        for items in subj_map.values()
    )
    print(f"Extracted grades={total_grades}, homework_subjects={len(homework_by_subject)}")

    if total_grades == 0 and not homework_by_subject:
        print(
            "WARNING: Report HTML/data not available yet; writing empty probe snapshot "
            "without failing workflow.",
            file=sys.stderr,
        )

    payload = {
        "source": "sgo_report_fetch",
        "updated_at": int(time.time()),
        "auth_context": auth_ctx,
        "endpoints": endpoints,
        "grades_by_trimester": grades_by_trimester,
        "homework_by_subject": homework_by_subject,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
