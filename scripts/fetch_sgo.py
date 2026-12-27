import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser

BASE_URL = (os.environ.get("SGO_URL") or "https://sgo.e-mordovia.ru").rstrip("/")
COOKIE = (os.environ.get("SGO_COOKIE") or "").strip()
REPORT_URL = (os.environ.get("SGO_REPORT_URL") or "").strip()
REPORT_METHOD = (os.environ.get("SGO_REPORT_METHOD") or "GET").strip().upper()
REPORT_PAYLOAD = (os.environ.get("SGO_REPORT_PAYLOAD") or "").strip()

PROBE_PATHS = [
    "/webapi/auth/context",
    "/webapi/reports/studenttotal",
    "/webapi/student/diary",
    "/webapi/diary",
    "/webapi/homework",
]


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_cell = False
        self.rows = []
        self.row = []
        self.buf = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th"):
            self.in_cell = True
            self.buf = []

    def handle_data(self, data):
        if self.in_cell:
            self.buf.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.in_cell:
            txt = re.sub(r"\s+", " ", html.unescape("".join(self.buf))).strip()
            self.row.append(txt)
            self.in_cell = False
        elif tag == "tr" and self.row:
            if any(self.row):
                self.rows.append(self.row)
            self.row = []


def request_sgo(url: str, method: str = "GET", body: str | None = None, referer: str | None = None):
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

    data = None
    if body is not None and method != "GET":
        data = body.encode("utf-8")
        try:
            json.loads(body)
            headers["Content-Type"] = "application/json; charset=utf-8"
        except Exception:
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, err_body
    except Exception as e:
        return 0, str(e)


def make_id(prefix: str, *parts) -> str:
    raw = "|".join(str(p) for p in parts).encode("utf-8")
    return f"{prefix}-{hashlib.sha1(raw).hexdigest()[:10]}"


def detect_trimester(text: str) -> str:
    m = re.search(r"([1-4])\s*(?:триместр|четверть)", text, flags=re.IGNORECASE)
    return m.group(1) if m else "2"


def parse_html_report(raw: str):
    trimester = detect_trimester(raw)
    parser = TableParser()
    parser.feed(raw)

    grades_by_trimester = {trimester: {}}
    homework_by_subject = {}

    for row in parser.rows:
        if len(row) < 2:
            continue
        subject = row[0].strip()
        if not subject or subject.lower() in ("предмет", "итого", "средний балл", "итого оценка"):
            continue

        marks = []
        for col_idx, cell in enumerate(row[1:], start=1):
            for m_idx, val in enumerate(re.findall(r"(?<!\d)([2-5])(?!\d)", cell)):
                marks.append({
                    "id": make_id("sgo", trimester, subject, col_idx, m_idx, val),
                    "value": int(val),
                    "date": f"col-{col_idx}",
                    "type": "Отчёт",
                })

            # Отлавливаем текстовые ячейки с ДЗ (если колонка с заданиями есть в отчёте)
            if len(cell) >= 10 and not re.fullmatch(r"[\d.,\s/%-]+", cell) and "триместр" not in cell.lower():
                homework_by_subject.setdefault(subject, []).append({
                    "id": make_id("hw", subject, col_idx, cell),
                    "date": "",
                    "text": cell,
                })

        if marks:
            grades_by_trimester[trimester][subject] = marks

    return grades_by_trimester, homework_by_subject


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/incoming.json"

    if not COOKIE:
        print("ERROR: SGO_COOKIE is empty", file=sys.stderr)
        sys.exit(4)

    probes = {}
    auth_ok = False
    for path in PROBE_PATHS:
        status, body = request_sgo(f"{BASE_URL}{path}", "GET", referer=f"{BASE_URL}/")
        print(f"GET {path} -> status={status}")
        if status == 200:
            if path == "/webapi/auth/context":
                auth_ok = True
            try:
                probes[path] = json.loads(body)
            except Exception:
                probes[path] = {"len": len(body)}

    if not auth_ok:
        print("ERROR: auth/context failed (cookie expired or invalid)", file=sys.stderr)
        sys.exit(4)

    grades_by_trimester = {}
    homework_by_subject = {}
    report_status = None

    if REPORT_URL:
        full_url = REPORT_URL if REPORT_URL.startswith("http") else f"{BASE_URL}{REPORT_URL}"
        report_status, report_body = request_sgo(
            full_url,
            method=REPORT_METHOD,
            body=REPORT_PAYLOAD if REPORT_PAYLOAD else None,
            referer=f"{BASE_URL}/",
        )
        print(f"REPORT {REPORT_METHOD} {full_url} -> status={report_status}, len={len(report_body)}")
        if report_status == 200 and report_body:
            trimmed = report_body.lstrip()
            if trimmed.startswith("{") or trimmed.startswith("["):
                try:
                    data = json.loads(report_body)
                    if isinstance(data, dict):
                        grades_by_trimester = data.get("grades_by_trimester") or {}
                        homework_by_subject = data.get("homework_by_subject") or {}
                except Exception as e:
                    print(f"WARN: JSON parse failed: {e}")
            else:
                grades_by_trimester, homework_by_subject = parse_html_report(report_body)

    grades_count = sum(
        len(items)
        for subj_map in grades_by_trimester.values()
        for items in subj_map.values()
    )
    print(f"Extracted grades={grades_count}, homework_subjects={len(homework_by_subject)}")

    payload = {
        "source": "sgo_live",
        "updated_at": int(time.time()),
        "auth_ok": auth_ok,
        "report_status": report_status,
        "probes": probes,
        "grades_by_trimester": grades_by_trimester,
        "homework_by_subject": homework_by_subject,
    }

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(f"Saved {out_path}")


if __name__ == "__main__":
    main()
