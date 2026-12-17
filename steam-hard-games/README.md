# 어려운 스팀 게임, 플레이어는 어디서 그만두는가?

*AI and Data Analysis Practice (21501755)* 기말 튜토리얼입니다.

**튜토리얼 보기:** https://codesorting.github.io/AI-data-analysis-project/steam-hard-games/

**제출 파일:** [`steam_hard_games.ipynb`](steam_hard_games.ipynb) (Jupyter 노트북), [`steam_hard_games.html`](steam_hard_games.html) (HTML 내보내기)

노트북만 받으면 실행에 필요한 `data/` 폴더가 빠집니다. 직접 실행하려면 [데이터가 포함된 전체 프로젝트 ZIP](https://github.com/CodeSorting/AI-data-analysis-project/archive/refs/heads/main.zip)을 내려받아 압축을 풀고, `steam-hard-games` 폴더에서 노트북을 여세요.

## 파일 구성

| 파일 | 내용 |
|---|---|
| `steam_hard_games.html` | 실행된 노트북의 HTML 내보내기 (튜토리얼 본문, 코드와 결과 포함) |
| `index.html` | GitHub Pages 게시본 (`steam_hard_games.html`과 같은 파일) |
| `steam_hard_games.ipynb` | Jupyter 노트북 (설명 + 코드 + 출력) |
| `collect.py` | 스팀 Web API 데이터 수집 스크립트 |
| `data/` | 튜토리얼에 쓴 CSV 파일 (2026년 12월 수집) |
| `requirements.txt` | 노트북 재실행에 필요한 파이썬 패키지 |

## 재현 방법

```bash
pip install -r requirements.txt
python collect.py                      # 리뷰, 업적, 게임 정보 -> data/  (약 30~40분)
python collect.py --achievement-names  # 업적 이름 -> data/achievement_names.csv
jupyter notebook steam_hard_games.ipynb
```

분석에는 저장된 `data/`의 CSV를 사용하므로, 튜토리얼을 실행하기 위해 데이터를 다시 수집할 필요는 없습니다. 리뷰는 계속 새로 올라오기 때문에
새로 수집하면 숫자가 조금씩 달라집니다. 그래프의 한글은 NanumGothic, 맑은 고딕(Windows), AppleGothic(macOS) 중
설치된 폰트로 표시됩니다.
