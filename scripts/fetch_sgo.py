import json
import os
import re
import sys
import time
from http.cookiejar import CookieJar
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin
from urllib.request import HTTPCookieProcessor, Request, build_opener


def make_opener():
    cj = CookieJar()
    opener = build_opener(HTTPCookieProcessor(cj))
    opener.addheaders = [
        ("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        ("Accept", "application/json, text/plain, */*;q=0.9"),
        ("Accept-Language", "ru-RU,ru;q=0.9,en-US;q=0.8"),
    ]
    return opener, cj


def req_json_or_text(opener, method: str, url: str, payload: dict | None = None, extra_headers: dict | None = None):
    data = None
    headers = dict(extra_headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    req = Request(url, data=data, headers=headers, method=method)
    try:
        with opener.open(req, timeout=25) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, resp.geturl(), raw
    except HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, e.geturl(), body
    except URLError as e:
        return 0, url, str(e.reason)


def extract_grades_recursive(obj, out_grades: dict, out_hw: dict, default_trimester: str = "2"):
    """Best-effort extractor for NetSchool-like JSON payloads."""
    if isinstance(obj, dict):
        # Homework fields if present
        subj = obj.get("subjectName") or obj.get("subject") or obj.get("name")
        hw = obj.get("homework") or obj.get("assignmentName") or obj.get("task")
        if subj and isinstance(hw, str) and hw.strip():
            out_hw[str(subj).strip()] = hw.strip()

        # Grade entry heuristic
        mark = obj.get("mark") if "mark" in obj else obj.get("grade")
        if isinstance(mark, (int, float)) and 1 <= int(mark) <= 5:
            t = str(obj.get("term") or obj.get("period") or obj.get("trimester") or default_trimester)
            if t not in ("1", "2", "3"):
                t = default_trimester
            subj_key = str(subj or obj.get("discipline") or "Предмет").strip()
            date_val = str(obj.get("date") or obj.get("markDate") or "").strip()
            kind = str(obj.get("duty") or obj.get("type") or obj.get("assignmentType") or "Оценка").strip()
            entry_id = str(obj.get("id") or obj.get("assignmentId") or f"{subj_key}-{date_val}-{kind}-{int(mark)}")
            out_grades.setdefault(t, {}).setdefault(subj_key, []).append({
                "id": entry_id,
                "value": int(mark),
                "date": date_val,
                "type": kind,
            })

        for v in obj.values():
            extract_grades_recursive(v, out_grades, out_hw, default_trimester)
    elif isinstance(obj, list):
        for item in obj:
            extract_grades_recursive(item, out_grades, out_hw, default_trimester)


def main() -> int:
    base_url = (os.environ.get("SGO_URL") or "https://sgo.e-mordovia.ru").rstrip("/")
    login = os.environ.get("SGO_LOGIN", "").strip()
    password = os.environ.get("SGO_PASSWORD", "")
    cookie_header = os.environ.get("SGO_COOKIE", "").strip()
    out_path = sys.argv[1] if len(sys.argv) > 1 else "/tmp/incoming.json"

    opener, _ = make_opener()
    if cookie_header:
        opener.addheaders.append(("Cookie", cookie_header))

    status, final_url, body = req_json_or_text(opener, "GET", base_url + "/")
    print(f"GET / -> status={status}, final_url={final_url}")

    token = None
    auth_headers = {}

    # 1. Login via NetSchool webapi if credentials are provided
    if login and password:
        login_endpoints = [
            "webapi/login",
            "api/login",
            "sgo/webapi/login",
        ]
        for ep in login_endpoints:
            url = urljoin(base_url + "/", ep)
            st, _, raw = req_json_or_text(opener, "POST", url, {"login": login, "password": password})
            print(f"POST {ep} -> status={st}")
            if st == 200:
                try:
                    data = json.loads(raw)
                    token = data.get("at") or data.get("token") or data.get("accessToken")
                    if token:
                        auth_headers["at"] = str(token)
                        auth_headers["Authorization"] = f"Bearer {token}"
                        print("Auth token acquired.")
                        break
                except json.JSONDecodeError:
                    pass

    # 2. Try standard NetSchool data endpoints
    candidate_endpoints = [
        "webapi/student/diary",
        "webapi/diary",
        "webapi/reports/grades",
        "webapi/gradebook",
        "webapi/context",
    ]

    grades_by_trimester = {"1": {}, "2": {}, "3": {}}
    homework_by_subject = {}
    fetched_any = False

    for ep in candidate_endpoints:
        url = urljoin(base_url + "/", ep)
        st, _, raw = req_json_or_text(opener, "GET", url, extra_headers=auth_headers)
        print(f"GET {ep} -> status={st}")
        if st != 200:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        fetched_any = True
        extract_grades_recursive(parsed, grades_by_trimester, homework_by_subject, default_trimester="2")

    total_grades = sum(
        len(items)
        for t in grades_by_trimester.values()
        for items in t.values()
    )
    print(f"Extracted grades={total_grades}, homework_subjects={len(homework_by_subject)}")

    if not fetched_any or total_grades == 0:
        print(
            "ERROR: Could not fetch real grades from SGO endpoints automatically. "
            "Portal likely requires browser cookie/session (SGO_COOKIE) or ESIA auth.",
            file=sys.stderr,
        )
        return 4

    snapshot = {
        "source": "sgo_e_mordovia_live",
        "updated_at": int(time.time()),
        "grades_by_trimester": grades_by_trimester,
        "homework_by_subject": homework_by_subject,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Saved live snapshot to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
