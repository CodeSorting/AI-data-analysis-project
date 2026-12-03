"""
스팀 어려운 게임 이탈 분석 - 데이터 수집 스크립트

수집 대상
  1) games.csv         : 게임 기본 정보 (이름, 장르, 가격, 출시일)  - Store appdetails
  2) reviews.csv       : 영어 리뷰 + 플레이타임 + 환불 여부          - IUserReviewsService
  3) achievements.csv  : 업적별 전체 달성률 (이탈 곡선용)          - ISteamUserStats

실행:  pip install requests pandas tqdm
       python collect.py                 # 기본: 게임당 리뷰 3000개
       python collect.py --max-reviews 500   # 빠른 테스트
선택:  환경변수 STEAM_API_KEY 를 설정하면 업적의 표시 이름/설명도 함께 받습니다.
       (키 발급: https://steamcommunity.com/dev/apikey)

SteamDB(https://steamdb.info)는 자동 수집을 허용하지 않으므로
게임 선정, 업적 이름 확인 등 '사람이 직접 참고'하는 용도로만 씁니다.
"""

import argparse
import json
import os
import re
import time
from pathlib import Path

import pandas as pd
import requests
from tqdm import tqdm

# --------------------------------------------------------------------------
# 분석 대상 게임
#   hard    : 높은 난이도로 알려진 게임 (실험군)
#   control : 난이도가 낮거나 보통인 인기 게임 (대조군, 가설검정용)
# --------------------------------------------------------------------------
GAMES = {
    # hard
    374320: "hard",   # DARK SOULS III
    814380: "hard",   # Sekiro: Shadows Die Twice
    1245620: "hard",  # ELDEN RING
    1627720: "hard",  # Lies of P
    1325200: "hard",  # Nioh 2
    367520: "hard",   # Hollow Knight
    504230: "hard",   # Celeste
    268910: "hard",   # Cuphead
    588650: "hard",   # Dead Cells
    40800: "hard",    # Super Meat Boy
    240720: "hard",   # Getting Over It with Bennett Foddy
    1061090: "hard",  # Jump King
    # control
    413150: "control",   # Stardew Valley
    620: "control",      # Portal 2
    391540: "control",   # Undertale
    1135690: "control",  # Unpacking
}

OUT_DIR = Path("data")
SESSION = requests.Session()
SESSION.headers["User-Agent"] = "steam-difficulty-study/1.0 (student project)"


SESSION.headers["Accept"] = "application/json"


def get_json(url, params=None, retries=5):
    """GET 요청 후 JSON 반환. 429/5xx 에러는 지수 백오프로 재시도한다.
    JSON이 아닌 응답이 오면 원인 파악을 위해 상태 코드와 본문 앞부분을 출력한다."""
    for attempt in range(retries):
        try:
            r = SESSION.get(url, params=params, timeout=30)
        except requests.RequestException as e:
            print(f"  네트워크 오류 ({e}), 재시도 {attempt + 1}/{retries}")
            time.sleep(2 ** attempt)
            continue
        if r.status_code in (429, 500, 502, 503, 504):
            print(f"  HTTP {r.status_code} (요청 제한/서버 오류), "
                  f"재시도 {attempt + 1}/{retries}")
            time.sleep(2 ** attempt * 5)
            continue
        try:
            return r.json()
        except ValueError:
            print(f"  JSON 아님: HTTP {r.status_code}, 최종 URL={r.url}\n"
                  f"    Content-Type={r.headers.get('Content-Type')}, "
                  f"본문 앞부분={r.text[:200]!r}")
            time.sleep(2 ** attempt)
    return None


def self_test():
    """스팀 서버 연결 확인용: python collect.py --test"""
    for url, params in [
        (REVIEWS_URL, {"input_json": json.dumps({"appid": 367520,
                                                 "num_per_page": 1})}),
        ("https://store.steampowered.com/api/appdetails", {"appids": 367520}),
        ("https://api.steampowered.com/ISteamUserStats/"
         "GetGlobalAchievementPercentagesForApp/v2/", {"gameid": 367520}),
    ]:
        data = get_json(url, params, retries=1)
        print("OK  " if data else "FAIL", url)


# --------------------------------------------------------------------------
# 1) 게임 기본 정보
# --------------------------------------------------------------------------
def fetch_game_info(appid):
    data = get_json("https://store.steampowered.com/api/appdetails",
                    {"appids": appid, "cc": "us", "l": "english"})
    if not data or not data.get(str(appid), {}).get("success"):
        return {"appid": appid}
    d = data[str(appid)]["data"]
    price = d.get("price_overview", {})
    return {
        "appid": appid,
        "name": d.get("name"),
        "genres": "|".join(g["description"] for g in d.get("genres", [])),
        "release_date": d.get("release_date", {}).get("date"),
        "price_usd": price.get("initial", 0) / 100 if price else 0.0,
        "metacritic": d.get("metacritic", {}).get("score"),
        "achievement_count": d.get("achievements", {}).get("total", 0),
    }


# --------------------------------------------------------------------------
# 2) 리뷰 - IUserReviewsService/GetAppReviews (cursor 기반 페이지네이션)
#    API 문서: https://partner.steamgames.com/doc/webapi/IUserReviewsService
#    기존 store.steampowered.com/appreviews 는 2026년 10월에 폐지되어
#    지금은 스팀 메인 페이지로 리다이렉트된다.
#    새 API는 리뷰마다 'refunded'(환불 여부) 필드를 준다.
# --------------------------------------------------------------------------
REVIEWS_URL = "https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
FILTER_RECENT = 1          # EUserReviewsAppReviewsFilter: 0 Helpful, 1 Recent
PURCHASE_STEAM = 0         # EUserReviewsPurchaseType: 0 Steam 구매자, 1 전체


def call_reviews_api(payload):
    """Service 인터페이스라 파라미터를 input_json 하나로 보낸다."""
    data = get_json(REVIEWS_URL, {"input_json": json.dumps(payload)})
    return (data or {}).get("response")


def fetch_reviews(appid, max_reviews, language="english"):
    rows, cursor, seen = [], "*", set()
    pbar = tqdm(total=max_reviews, desc=f"reviews {appid}", leave=False)
    while len(rows) < max_reviews:
        data = call_reviews_api({
            "appid": appid,
            "filter": FILTER_RECENT,      # 최신순 (cursor로 끝까지 페이징 가능)
            "languages": [language],
            "purchase_type": PURCHASE_STEAM,  # 스팀 구매자 = 환불 가능했던 사람들
            "num_per_page": 100,
            "cursor": cursor,
        })
        if not data:
            break
        batch = data.get("reviews", [])
        if not batch:
            break
        for rv in batch:
            if rv["recommendationid"] in seen:
                continue
            seen.add(rv["recommendationid"])
            a = rv.get("author", {})
            rows.append({
                "appid": appid,
                "review_id": rv["recommendationid"],
                "voted_up": rv.get("voted_up"),
                "refunded": rv.get("refunded", False),
                "review": rv.get("review", ""),
                "playtime_at_review_min": a.get("playtime_at_review", 0),
                "playtime_forever_min": a.get("playtime_forever", 0),
                "last_played": a.get("last_played"),
                "num_reviews": a.get("num_reviews"),
                "votes_up": rv.get("votes_up", 0),
                "votes_funny": rv.get("votes_funny", 0),
                "weighted_vote_score": rv.get("weighted_vote_score"),
                "timestamp_created": rv.get("timestamp_created"),
                "received_for_free": rv.get("received_for_free"),
                "early_access": rv.get("written_during_early_access"),
                "steam_deck": rv.get("primarily_steam_deck"),
            })
        pbar.update(len(batch))
        new_cursor = data.get("cursor")
        if not new_cursor or new_cursor == cursor:
            break
        cursor = new_cursor
        time.sleep(1.0)  # 키 없는 호출은 요청 제한이 낮으므로 천천히
    pbar.close()
    return rows[:max_reviews]


def fetch_review_summary(appid):
    """전체 리뷰 수와 긍정 비율 (모든 언어, 모든 구매 경로)."""
    data = call_reviews_api({"appid": appid, "languages": ["all"],
                             "purchase_type": 1, "num_per_page": 1})
    s = (data or {}).get("query_summary", {})
    return {"appid": appid,
            "total_reviews": s.get("total_reviews"),
            "total_positive": s.get("total_positive"),
            "review_score_desc": s.get("review_score_desc")}


# --------------------------------------------------------------------------
# 3) 업적 전체 달성률 (API 키 불필요)
# --------------------------------------------------------------------------
def fetch_achievements(appid, api_key=None):
    data = get_json("https://api.steampowered.com/ISteamUserStats/"
                    "GetGlobalAchievementPercentagesForApp/v2/",
                    {"gameid": appid})
    items = (data or {}).get("achievementpercentages", {}).get("achievements", [])
    df = pd.DataFrame(items)
    if df.empty:
        return df
    df["appid"] = appid
    df["percent"] = df["percent"].astype(float)

    # 키가 있으면 표시 이름/설명을 붙인다 (예: "Defeat the first boss")
    if api_key:
        schema = get_json("https://api.steampowered.com/ISteamUserStats/"
                          "GetSchemaForGame/v2/",
                          {"key": api_key, "appid": appid, "l": "english"})
        ach = ((schema or {}).get("game", {})
               .get("availableGameStats", {}).get("achievements", []))
        if ach:
            meta = pd.DataFrame(ach)[["name", "displayName", "description"]]
            df = df.merge(meta, on="name", how="left")
    return df.sort_values("percent", ascending=False)


# --------------------------------------------------------------------------
# 4) 업적 이름/설명 (숨겨진 업적 포함, API 키 불필요)
#    공개 커뮤니티 페이지 steamcommunity.com/achievements/<appid> 에는
#    페이지 렌더링용 JSON이 들어 있고, 여기에 숨겨진 업적의 이름도 포함돼 있다.
# --------------------------------------------------------------------------
ACH_RE = re.compile(
    r'"api_name":"([^"]+)","name":"((?:[^"\\]|\\.)*)",'
    r'"description":"((?:[^"\\]|\\.)*)","hidden":(true|false)')


def fetch_achievement_names(appid):
    try:
        r = SESSION.get(f"https://steamcommunity.com/achievements/{appid}",
                        params={"l": "english"}, timeout=30)
    except requests.RequestException as e:
        print(f"  업적 이름 요청 실패 ({e})")
        return pd.DataFrame()
    # JSON이 문자열 안에 한 번 더 이스케이프되어 있으므로 한 단계 풀어 준다
    text = r.text.replace('\\\\', '\\').replace('\\"', '"')
    rows, seen = [], set()
    for api_name, name, desc, hidden in ACH_RE.findall(text):
        if api_name in seen:
            continue
        seen.add(api_name)
        rows.append({"appid": appid, "name": api_name,
                     "displayName": name.replace('\\"', '"'),
                     "description": desc.replace('\\"', '"'),
                     "hidden": hidden == "true"})
    return pd.DataFrame(rows)


def collect_achievement_names():
    """python collect.py --achievement-names"""
    OUT_DIR.mkdir(exist_ok=True)
    frames = []
    for appid in tqdm(GAMES, desc="achievement names"):
        frames.append(fetch_achievement_names(appid))
        time.sleep(1.0)
    df = pd.concat(frames, ignore_index=True)
    df.to_csv(OUT_DIR / "achievement_names.csv", index=False)
    print(f"achievement names: {len(df)} rows")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-reviews", type=int, default=3000)
    parser.add_argument("--test", action="store_true",
                        help="스팀 연결만 확인하고 종료")
    parser.add_argument("--achievement-names", action="store_true",
                        help="업적 이름/설명만 받아 achievement_names.csv로 저장")
    args = parser.parse_args()
    if args.test:
        self_test()
        return
    if args.achievement_names:
        collect_achievement_names()
        return
    OUT_DIR.mkdir(exist_ok=True)
    api_key = os.environ.get("STEAM_API_KEY")

    games, summaries, reviews, achievements = [], [], [], []
    for appid, group in tqdm(GAMES.items(), desc="games"):
        info = fetch_game_info(appid)
        info["group"] = group
        games.append(info)
        summaries.append(fetch_review_summary(appid))
        reviews.extend(fetch_reviews(appid, args.max_reviews))
        ach = fetch_achievements(appid, api_key)
        if not ach.empty:
            achievements.append(ach)
        time.sleep(1.5)

    games_df = pd.DataFrame(games).merge(pd.DataFrame(summaries), on="appid")
    games_df.to_csv(OUT_DIR / "games.csv", index=False)
    pd.DataFrame(reviews).to_csv(OUT_DIR / "reviews.csv", index=False)
    if achievements:
        pd.concat(achievements).to_csv(OUT_DIR / "achievements.csv", index=False)

    print(f"games: {len(games_df)}, reviews: {len(reviews)}, "
          f"achievement rows: {sum(len(a) for a in achievements)}")


if __name__ == "__main__":
    main()
