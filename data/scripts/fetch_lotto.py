import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

DATA_DIR = Path("data")
HISTORY_PATH = DATA_DIR / "lotto.json"
LATEST_PATH = DATA_DIR / "latest.json"

API_URL = "https://www.dhlottery.co.kr/common.do?method=getLottoNumber&drwNo={round_no}"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://www.dhlottery.co.kr/",
    "Accept": "application/json,text/plain,*/*",
}


def estimate_latest_round_kst() -> int:
    first_draw = datetime(2002, 12, 7, 21, 0, tzinfo=timezone(timedelta(hours=9)))
    now_kst = datetime.now(timezone(timedelta(hours=9)))
    weeks = int((now_kst - first_draw).total_seconds() // (7 * 86400))
    return max(1, weeks + 1)


def fetch_round(round_no: int) -> dict | None:
    req = urllib.request.Request(API_URL.format(round_no=round_no), headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            data = json.loads(raw)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None

    if data.get("returnValue") != "success":
        return None

    numbers = sorted(int(data[f"drwtNo{i}"]) for i in range(1, 7))
    bonus = int(data["bnusNo"])
    drw_no = int(data["drwNo"])

    if len(set(numbers)) != 6 or not all(1 <= n <= 45 for n in numbers):
        return None

    return {
        "roundNo": drw_no,
        "round": f"{drw_no}회",
        "drawDate": data.get("drwNoDate", ""),
        "numbers": numbers,
        "bonus": bonus,
    }


def load_existing_history() -> list[dict]:
    if not HISTORY_PATH.exists():
        return []
    try:
        loaded = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            return loaded
    except json.JSONDecodeError:
        pass
    return []


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    history = load_existing_history()
    by_round = {int(item["roundNo"]): item for item in history if "roundNo" in item}

    target_env = (os.environ.get("TARGET_ROUND") or "").strip()
    if target_env:
        target_round = int(target_env)
        fetched = fetch_round(target_round)
        if not fetched:
            raise RuntimeError(f"{target_round}회차 조회 실패 또는 미공개 상태입니다.")
        by_round[fetched["roundNo"]] = fetched
    else:
        start_round = estimate_latest_round_kst()
        latest_found = None

        # 추첨 직후나 공휴일 지연에 대비해 예상 회차부터 최대 3회차 아래까지 탐색
        for r in range(start_round, max(1, start_round - 4), -1):
            item = fetch_round(r)
            if item:
                latest_found = item
                by_round[item["roundNo"]] = item
                break
            time.sleep(0.4)

        if not latest_found:
            raise RuntimeError("최신 회차 데이터를 가져오지 못했습니다.")

        # 기존 기록과 최신 회차 사이에 빈 회차가 있으면 최대 5회차까지 보완
        max_r = max(by_round.keys())
        for r in range(max_r - 1, max(0, max_r - 6), -1):
            if r not in by_round:
                missed = fetch_round(r)
                if missed:
                    by_round[r] = missed
                time.sleep(0.3)

    merged = sorted(by_round.values(), key=lambda x: int(x["roundNo"]), reverse=True)
    HISTORY_PATH.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    LATEST_PATH.write_text(
        json.dumps(merged[0], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Saved {len(merged)} rounds. Latest: {merged[0]['round']}")


if __name__ == "__main__":
    main()
