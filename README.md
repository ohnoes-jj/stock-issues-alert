# 한·미 금융·AI 주가 이슈 알림 (GitHub Actions)

한국 장(09:00–15:30 KST)과 미국 장(23:30–06:00 KST) 동안 15분마다 무료 시세·뉴스를 확인해서, **중요한 새 이슈가 있을 때만** 봇을 깨워요.
없으면 아무 알림도 보내지 않아요. (봇 사용량이 거의 안 들어요)

## 어떻게 움직이나요?
1. Yahoo Finance에서 관심 종목·지수의 당일 등락률을 가져와요. ±3% 이상이면 후보가 돼요.
   - 한국 장: KB금융, 신한지주, 삼성전자, SK하이닉스, NAVER, 코스피
   - 미국 장: NVDA, MSFT, GOOGL, META, AMD, AVGO, TSM, PLTR, JPM, GS, COIN, 나스닥, S&P 500
2. Google News RSS(한국어·영어)에서 최근 약 20분 기사를 가져와요. (회원가입·API 키 필요 없음)
3. 후보가 **있을 때만** Gemini(`gemini-3.5-flash-lite`)에게 "지금 알려야 할 중요한 이슈인지" 물어보고 한국어로 짧게 요약해요.
   - 단순 시세 중계, 칼럼, 홍보, 루머는 제외해요.
   - Gemini가 안 되면 등락률·키워드 규칙으로 판단해서 알림을 빼먹지 않아요.
4. 이미 알린 이슈는 `seen.json`에 기록해서 다시 알리지 않아요. (7일 지난 기록은 자동 삭제)
5. 중요 이슈가 1건 이상일 때만 웹훅으로 아래 모양의 JSON을 보내요.

```json
{"items": [{"title": "제목", "ticker": "NVDA",
  "summary": "한두 문장 요약", "url": "https://...",
  "source": "출처", "published_at": "2026-12-01T14:30:00+09:00",
  "change_pct": 3.5}]}
```

## 처음 한 번만 설정하기
GitHub 저장소 → **Settings → Secrets and variables → Actions**

| 이름 | 종류 | 내용 |
|---|---|---|
| `GEMINI_API_KEY` | Secret | Gemini API 키 |
| `WEBHOOK_URL` | Secret | 봇을 깨우는 웹훅 주소 |
| `WEBHOOK_SECRET` | Secret | 웹훅 비밀번호(토큰) |
| `WEBHOOK_AUTH_HEADER` | Variable (선택) | 헤더 모양. 비워 두면 `Authorization: Bearer <secret>` |

키·주소·비밀번호는 **절대 코드나 채팅에 적지 마세요.** Secrets에만 넣으면 로그에도 가려져요.

## 사용법
- 자동: 한국 장·미국 장 시간 동안 15분마다 실행돼요. (GitHub 예약은 UTC, 몇 분 늦을 수 있어요)
- 손으로 실행: 저장소 → **Actions → stock-issues → Run workflow**
  - `force`: 장 시간이 아니어도 검사
  - `test_webhook`: 빈 `items` 로 웹훅만 시험 (알림 없음)
- 내 컴퓨터에서 시험(알림·저장 없이 결과만 보기):
  ```
  python check_issues.py --dry-run --force --verbose
  ```
  (`--no-gemini`: Gemini 없이 규칙만)

## 알아 둘 점
- 이 저장소는 public이라 GitHub Actions 무료 시간(공개 저장소 무제한) 안에서 돌아가요. 스크립트는 짧고, 비밀값은 Secrets에만 있어요.
- GitHub는 60일 동안 저장소에 활동이 없으면 예약 실행을 멈춰요. `seen.json`을 가끔 갱신해서 활동이 남도록 했어요.
- 공휴일에는 시세가 당일이 아니면 등락 알림을 내지 않아요.
- 웹훅 전송이 실패하면 그 이슈는 기록하지 않아서 다음 실행에서 다시 보내요.
