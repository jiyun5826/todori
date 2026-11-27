# 🌰 투두리 (Todori)

노션 체크리스트를 그대로 쓰는 할 일 리마인더 봇이에요. 디스코드 `/todo 내일까지 스페인어 암기`로 등록하고, 마감·미완료 알림, 주간 회고, 자동 완료 제안을 디스코드 DM으로 받아요.

```
Discord /todo /list /done, 버튼 ──▶ API Gateway ──▶ λ todori-interactions ──▶ Notion
EventBridge (10분 / 08:00 / 21:00) ──▶ λ todori-scheduler ──▶ Notion, Claude(선택), Discord DM
                                                  └──▶ DynamoDB (커서, 제안 버튼)
```

설계 결정은 [docs/design/2026-11-27-todori.md](docs/design/2026-11-27-todori.md)에 있어요.

## 사용법

| 하는 일 | 방법 |
|---|---|
| 자연어 | `/todo 내일까지 K6 붙이기` · `/todo K6 금요일로 미뤄줘` · `/todo 레쥬메 끝났어` · `/todo 뭐 남았어?` — 등록·목록은 바로, 수정·완료는 [적용]/[취소] 버튼으로 확인 |
| 등록 | `/add text:내일까지 k6 알아보기 category:사이` (🔥 지금 할 일, `type:📌 해야 할 일`로 길게 가는 일) · `/wish text:기타 배우기` (💭 하고 싶은 일, 재촉 안 함) · 노션에 직접 한 줄 써도 10분 안에 정리돼요 |
| 목록 | `/list` |
| 완료 | `/done item:` (자동완성) · 노션에서 직접 체크 · 자동 제안 DM의 `[완료]` 버튼 |
| 마감 변경 | 노션에서 📅 날짜를 클릭해서 바꾸면 돼요 (마감 지남 구역에서 자동으로 원래 구역으로 돌아가요) |

이해하는 날짜 표현: 오늘, 내일, 모레, 내일모레, 글피, N일 후, N주 뒤, (이번/다음)주 X요일, X요일, 이번주, 다음주, 주말, 12/3, 12월 3일, 2026-12-03, 이번 달 말, 다음 달 말. 그 외 표현은 Claude 키가 있으면 LLM이 해석해요.

## 세팅 (처음 한 번, 30분쯤)

준비물: Python 3.12, [AWS SAM CLI](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/install-sam-cli.html), AWS 계정 (`aws configure` 완료)

### 1. 노션

1. [노션 Integrations](https://www.notion.so/profile/integrations)에서 새 Internal integration을 만들고 토큰(`ntn_…`)을 복사해요.
2. CS 페이지 오른쪽 위 `···` → **연결 추가** → 방금 만든 integration을 선택해요.
   하위 페이지(ALOC 프로젝트 등)도 같이 공유돼요. 자동 완료 감지는 **이 범위 안의 페이지만** 읽어요.
3. 할 일 구역을 만들어요.
   ```bash
   NOTION_TOKEN=ntn_xxx python scripts/setup_notion.py "<CS 페이지 URL>"
   ```
   출력되는 ID 5개를 메모해 두세요. 구역은 노션에서 원하는 위치로 드래그해도 돼요.
4. (선택) 알록 노션도 자동 완료 감지에 넣으려면, 알록 워크스페이스에서도 Internal integration을 하나 더 만들어 토큰을 복사하고, 보고서 페이지 등에 **연결 추가**해요. 이 토큰은 배포 때 `NotionAlocToken`에 넣어요 (읽기만 해요). 알록 페이지에서는 내 이름이 붙은 할 일 중 목록에 없는 것도 [추가]/[무시] 버튼으로 제안해요. integration을 만들려면 그 워크스페이스의 관리자 권한이 필요해요.
5. 기존 체크리스트 항목은 🔥 지금 할 일 / 📌 해야 할 일 / 💭 하고 싶은 일 콜아웃 안으로 드래그하면 다음 sync 때 자동 정리돼요. 콜아웃 안의 굵은 글씨 한 줄이 카테고리 제목이고, 그 아래 할 일들이 그 카테고리예요.

### 2. 디스코드

1. [Developer Portal](https://discord.com/developers/applications) → New Application을 만들어요 (이름: 투두리).
2. General Information에서 **Application ID**와 **Public Key**를 복사해요.
3. Bot 탭 → Reset Token으로 **Bot Token**을 복사해요.
4. 나만 있는 개인 서버를 하나 만들어요 (봇이 DM을 보내려면 같은 서버에 있어야 해요).
5. OAuth2 → URL Generator에서 scopes `bot`, `applications.commands`를 체크하고, 생성된 URL로 개인 서버에 초대해요.
6. 디스코드 설정 → 고급 → 개발자 모드를 켜요. 내 프로필 우클릭 → **사용자 ID 복사**.
7. (선택) 알림을 DM 대신 서버 채널로 받으려면, 그 채널을 우클릭 → **채널 ID 복사**해서 배포 때 `DiscordChannelId`에 넣어요. 비워 두면 DM으로 와요.

### 3. AWS 배포

```bash
sam build
sam deploy --guided     # 스택 이름: todori, 리전: ap-northeast-2, 파라미터에 위에서 모은 값 입력
```

`AnthropicApiKey`를 비워 두면 날짜 LLM 보조와 자동 완료 감지가 꺼지고, 나머지 기능은 그대로 돌아가요. 배포가 끝나면 출력되는 `InteractionsEndpoint` URL을 복사해요.

> `sam build`는 PATH의 `python`이 3.12여야 해요. Windows에서 기본 Python이 다른 버전이면 그 터미널에서만 3.12를 앞에 두고 빌드해요:
> `$env:PATH = "$env:LOCALAPPDATA\Programs\Python\Python312;" + $env:PATH; sam build`
> PyNaCl은 SAM이 Linux용 wheel을 받아서 Windows에서 빌드해도 Lambda에서 돌아가요 (`.aws-sam/build/*/nacl/_sodium.abi3.so` 확인). Docker로 빌드하려면 `sam build --use-container`.

### 4. 연결

1. Developer Portal → General Information → **Interactions Endpoint URL**에 붙여넣고 저장해요. 디스코드가 서명 검증 요청을 보내서 통과하면 저장돼요.
2. 슬래시 명령어를 등록해요.
   ```bash
   DISCORD_APP_ID=... DISCORD_BOT_TOKEN=... python scripts/register_commands.py
   ```
3. 개인 서버에서 봇 프로필 → 메시지 보내기 → `#🐿-todori` 채널이나 DM에서 `/todo 내일까지 테스트`를 입력해 봐요.

## 알림 일정

| 언제 | 무엇 |
|---|---|
| 10분마다 | 노션 정리 (새 줄 해석, 마감 지남 이동, 완료일 기록) + 자동 완료 감지 + 알록 놓친 할 일 제안 (LLM은 수정 끝난 페이지만, 하루 30번 상한) |
| 매일 08:00 | 어제 체크한 항목 → 보관함, 아침 요약 DM (마감 지남 / 오늘 / 3일 안 / 오래 묵은 일) |
| 매일 21:00 | 오늘 마감인데 남은 일 + 내일 마감 (해당 항목이 없으면 안 보냄) |
| 일요일 21:00 | 주간 회고 (완료 목록, 마감 넘긴 일, 오래 묵은 일, 다음 주 마감) |

시각은 `template.yaml`의 `cron(...)`과 `ScheduleExpressionTimezone`에서 바꿀 수 있어요.

## 비용 (개인 사용 기준 추정)

- Lambda 실행: 10분마다 실행하면 한 달에 4,320회예요. 무료 사용량(월 100만 건) 안이에요.
- API Gateway, DynamoDB: 사용량이 거의 없어서 사실상 0원이에요.
- Claude: 하루에 바뀐 페이지 2개 × 약 3천 토큰 → 월 약 18만 토큰이에요. 쓰기 전에 현재 모델 가격을 확인하세요. `MAX_PAGES_PER_SYNC`로 상한을 정할 수 있어요.

## 개발

```bash
pip install pytest PyNaCl
python -m pytest -q        # 68개
```

```
src/
  interactions.py  디스코드 명령어·버튼 (서명 검증 → 지연 응답 → 비동기 처리)
  scheduler.py     sync / morning / evening
  todos.py         노션 체크리스트 ↔ Todo, reconcile(원하는 상태로 맞추기)
  dateparse.py     한국어 날짜 표현 파서 (+ LLM 보조)
  autodetect.py    바뀐 페이지 → 완료 제안
  reports.py       DM 메시지 문구
  notion.py · discord_api.py · llm.py · store.py · config.py
scripts/           setup_notion.py, register_commands.py
```

## 알아둘 점

- 제목 뒤의 **회색 글씨**는 봇이 관리하는 부분이에요. 줄 끝에 이어서 입력해 회색이 된 글자는 봇이 아는 형식(📅, 🚨 N일 지남, 등록·완료 M/D, 해야할일·하고싶은일)이 아니면 제목으로 되돌리고, 다음 sync 때 검정 글씨로 다시 써요.
- 10분 sync와 08:00·21:00 작업이 동시에 돌 수 있어요. 둘 다 같은 "원하는 상태"를 계산해서 대부분 문제없지만, 드물게 한 줄이 중복될 수 있어요.
- 노션 API에는 블록 이동 기능이 없어서, 구역을 옮길 때는 새로 만들고 원래 블록을 지워요. 그래서 블록 링크는 바뀔 수 있어요.

## 자동 배포 (GitHub Actions)

- `ci.yml`: main 이 아닌 브랜치 push·PR 마다 pytest
- `deploy.yml`: main 에 push 하면 pytest → `sam build` → `sam deploy` → 디스코드 슬래시 명령어 등록
- AWS 인증은 **액세스 키 없이 GitHub OIDC**: 배포 전용 역할 `todori-github-deploy` 를 잠깐 빌려 씀. 신뢰 정책은 이 저장소의 main 브랜치로만 제한, 권한은 todori 스택 리소스로 한정 ([docs/github-oidc.yaml](docs/github-oidc.yaml))

처음 한 번:

저장소의 OIDC sub 형식을 먼저 확인해요 (새 저장소는 숫자 ID가 붙는 immutable subject 형식): `gh api repos/<owner>/<repo>/actions/oidc/customization/sub --jq .sub_claim_prefix`
```bash
aws cloudformation deploy --template-file docs/github-oidc.yaml --stack-name todori-github-oidc \
  --capabilities CAPABILITY_NAMED_IAM --region ap-northeast-2 --parameter-overrides GitHubSubjectPrefix=<위 명령 출력값>
```

GitHub 저장소 Settings → Secrets and variables → Actions 에 넣을 값:

| 종류 | 이름 |
| --- | --- |
| Secrets | `AWS_DEPLOY_ROLE_ARN` (위 스택 출력), `NOTION_TOKEN`, `NOTION_ALOC_TOKEN`, `DISCORD_BOT_TOKEN`, `ANTHROPIC_API_KEY` |
| Variables | `NOTION_TODO_PAGE_ID`, `NOTION_OVERDUE_ID`, `NOTION_NOW_ID`, `NOTION_MUST_ID`, `NOTION_WISH_ID`, `NOTION_ARCHIVE_ID`, `DISCORD_PUBLIC_KEY`, `DISCORD_APP_ID`, `DISCORD_USER_ID`, `DISCORD_CHANNEL_ID` |
