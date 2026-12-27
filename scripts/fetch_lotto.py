import html as html_lib
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path("data")
HISTORY_PATH = DATA_DIR / "lotto.json"
LATEST_PATH = DATA_DIR / "latest.json"

API_URL = "https://www.dhlottery.co.kr/common.do?method=getLottoNumber&drwNo={round_no}"
WIN_PAGE_URL = "https://www.dhlottery.co.kr/gameResult.do?method=byWin&drwNo={round_no}"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.dhlottery.co.kr/gameResult.do?method=byWin",
    "Accept": "application/json, text/html, text/plain, */*",
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}


def estimate_latest_round_kst() -> int:
    first_draw = datetime(2002, 12, 7, 21, 0, tzinfo=timezone(timedelta(hours=9)))
    now_kst = datetime.now(timezone(timedelta(hours=9)))
    weeks = int((now_kst - first_draw).total_seconds() // (7 * 86400))
    return max(1, weeks + 1)


def parse_round_no(item: dict) -> int | None:
    if "roundNo" in item:
        try:
            return int(item["roundNo"])
        except (TypeError, ValueError):
            pass
    m = re.search(r"(\d+)", str(item.get("round", "")))
    return int(m.group(1)) if m else None


def _fetch_round_json(round_no: int) -> dict | None:
    req = urllib.request.Request(API_URL.format(round_no=round_no), headers=HEADERS)
    raw = ""
    status = 0
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace").strip()
            data = json.loads(raw)
    except urllib.error.HTTPError as e:
        print(f"[round {round_no} json] HTTPError {e.code}")
        return None
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"[round {round_no} json] NetworkError {e}")
        return None
    except json.JSONDecodeError:
        print(f"[round {round_no} json] Non-JSON status={status}: {raw[:80]}")
        return None

    if data.get("returnValue") != "success":
        return None

    nums = sorted(int(data[f"drwtNo{i}"]) for i in range(1, 7))
    if len(set(nums)) != 6:
        return None

    return {
        "roundNo": int(data["drwNo"]),
        "round": f"{int(data['drwNo'])}회",
        "drawDate": str(data.get("drwNoDate", "")),
        "numbers": nums,
        "bonus": int(data["bnusNo"]),
    }


def fetch_round_from_html(round_no: int) -> dict | None:
    req = urllib.request.Request(WIN_PAGE_URL.format(round_no=round_no), headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        print(f"[round {round_no} html] HTTPError {e.code}")
        return None
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"[round {round_no} html] NetworkError {e}")
        return None

    page = body.decode("euc-kr", errors="replace")
    if "당첨결과" not in page:
        page = body.decode("utf-8", errors="replace")

    m_round = re.search(r"<strong>(\d+)회</strong>\s*당첨결과", page)
    m_date = re.search(r"(\d{4}년\s*\d{2}월\s*\d{2}일\s*추첨)", page)
    win_block = re.search(r'class="num win"[\s\S]*?<p[^>]*>([\s\S]*?)</p>', page)
    bonus_block = re.search(r'class="num bonus"[\s\S]*?<p[^>]*>([\s\S]*?)</p>', page)
    if not win_block or not bonus_block:
        print(f"[round {round_no} html] ParseError: winning block not found")
        return None

    nums = sorted(int(x) for x in re.findall(r">(\d{1,2})<", win_block.group(1)))
    bonus_nums = [int(x) for x in re.findall(r">(\d{1,2})<", bonus_block.group(1))]
    if len(set(nums)) != 6 or not bonus_nums:
        print(f"[round {round_no} html] ParseError: invalid numbers {nums} / {bonus_nums}")
        return None

    r_no = int(m_round.group(1)) if m_round else round_no
    draw_date = html_lib.unescape(m_date.group(1)).strip() if m_date else ""
    return {
        "roundNo": r_no,
        "round": f"{r_no}회",
        "drawDate": draw_date,
        "numbers": nums,
        "bonus": bonus_nums[0],
    }


def fetch_round(round_no: int) -> dict | None:
    item = _fetch_round_json(round_no)
    if item:
        return item
    return fetch_round_from_html(round_no)


def load_history() -> dict[int, dict]:
    if not HISTORY_PATH.exists():
        return {}
    try:
        items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(items, list):
        return {}

    out: dict[int, dict] = {}
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("numbers"), list):
            continue
        r_no = parse_round_no(it)
        if not r_no:
            continue
        normalized = dict(it)
        normalized["roundNo"] = r_no
        normalized["round"] = f"{r_no}회"
        out[r_no] = normalized
    return out


def write_json(path: Path, payload: object) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    by_round = load_history()
    target = (os.environ.get("TARGET_ROUND") or "").strip()

    if target:
        item = fetch_round(int(target))
        if not item:
            raise RuntimeError(f"Round {target} fetch failed (json & html)")
        by_round[item["roundNo"]] = item
    else:
        est = estimate_latest_round_kst()
        found = None
        for r in range(est, max(1, est - 5), -1):
            item = fetch_round(r)
            if item:
                found = item
                by_round[item["roundNo"]] = item
                break
            time.sleep(0.4)
        if not found:
            raise RuntimeError("No new lotto data fetched (json & html failed)")

    merged = sorted(by_round.values(), key=lambda x: int(x["roundNo"]), reverse=True)
    write_json(HISTORY_PATH, merged)
    write_json(LATEST_PATH, merged[0])
    print(f"OK: {len(merged)} rounds, latest={merged[0]['round']}")


if __name__ == "__main__":
    main()
