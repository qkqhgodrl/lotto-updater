import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATA_DIR = Path("data")
HISTORY_PATH = DATA_DIR / "lotto.json"
LATEST_PATH = DATA_DIR / "latest.json"

API_URL = "https://www.dhlottery.co.kr/common.do?method=getLottoNumber&drwNo={round_no}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.dhlottery.co.kr/gameResult.do?method=byWin",
    "Accept": "application/json, text/plain, */*",
}


def estimate_latest_round_kst() -> int:
    first_draw = datetime(2002, 12, 7, 21, 0, tzinfo=timezone(timedelta(hours=9)))
    now_kst = datetime.now(timezone(timedelta(hours=9)))
    weeks = int((now_kst - first_draw).total_seconds() // (7 * 86400))
    return max(1, weeks + 1)


def fetch_round(round_no: int) -> dict | None:
    req = urllib.request.Request(API_URL.format(round_no=round_no), headers=HEADERS)
    raw = ""
    status = 0
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            status = getattr(resp, "status", 200)
            raw = resp.read().decode("utf-8", errors="replace").strip()
            data = json.loads(raw)
    except urllib.error.HTTPError as e:
        print(f"[round {round_no}] HTTPError {e.code}")
        return None
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"[round {round_no}] NetworkError {e}")
        return None
    except json.JSONDecodeError:
        print(f"[round {round_no}] Non-JSON status={status}: {raw[:80]}")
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


def load_history() -> dict[int, dict]:
    if not HISTORY_PATH.exists():
        return {}
    try:
        items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    if not isinstance(items, list):
        return {}
    out = {}
    for it in items:
        if isinstance(it, dict) and "roundNo" in it and isinstance(it.get("numbers"), list):
            out[int(it["roundNo"])] = it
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
            raise RuntimeError(f"Round {target} fetch failed")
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
        if not found and not by_round:
            raise RuntimeError("No lotto data available")

    merged = sorted(by_round.values(), key=lambda x: int(x["roundNo"]), reverse=True)
    write_json(HISTORY_PATH, merged)
    write_json(LATEST_PATH, merged[0])
    print(f"OK: {len(merged)} rounds, latest={merged[0]['round']}")


if __name__ == "__main__":
    main()
