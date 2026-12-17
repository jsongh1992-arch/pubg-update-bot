# PUBG 업데이트 알리미 (Steam / Kakao)

기존 이벤트 봇과 별개의 GitHub Actions 프로젝트입니다. 게임을 직접 실행하거나 PC를 켜둘 필요가 없습니다. Python 3.12와 lxml만 사용하며 별도 유료 AI API는 필요하지 않습니다.

## 기능

- 스팀: [PUBG 공식 카페](https://cafe.naver.com/playbattlegrounds)의 공지사항(6)과 패치노트(33) 게시판
- 카카오: [공식 공지 게시판](https://bbs-pubg.kakaogames.com/gaia/do/pubg/update/list?bbsId=PN001&objCate1=201) 및 [업데이트 게시판](https://bbs-pubg.kakaogames.com/gaia/do/pubg/update/list?bbsId=PN002&objCate1=255)
- 공지별 고유 글 번호로 중복 방지. 스팀/카카오 상태 및 메시지 ID는 독립 관리.
- 정기·임시·긴급점검, 무점검 패치, 패치노트·맵 서비스 등 업데이트 안내. 일반 이벤트·상점, 단순 이용제한·제재 명단은 제외.
- 제재만 있는 패치의 경우 제재 내용 없이 날짜/패치 유형/공개된 시간/원문 링크/완료 여부만 표시.
- 한국 시간 시작/종료 예정/실제 완료 시간. 공식 완료가 확인되지 않았으면 종료 예정 시간을 지나도 '종료 확인 중'으로 표시.
- 원문 수정 감지: 같은 글이 수정되어 표시할 요약·시간·상태가 바뀌면 기존 웹훅 메시지를 편집. 제목 또는 본문에서 공식 완료 확인.
- 요약은 공식 원문에서 주요 사항을 뽑는 방식(최대 7항목). 제재 문단·인사·설치 반복 안내 제거. 전문은 공식 링크.
- 최근 7일 공지를 처음 전송하고, 전송된 공지는 30일간 변경 확인. 별도 메시지로 작성된 공지 또는 장기간 지난 수정은 새로운 공지로 분류되거나 놓칠 수 있음.
- 예정/진행/연장/완료/무점검/업데이트별 색상.

## 1. 기존 이벤트 저장소는 그대로 두고 신규 저장소 만들기

https://github.com/new 접속 → Repository name: pubg-update-bot.
Public 또는 Private 선택 후 Create repository. Public을 선택하면 표준 GitHub 호스팅 러너 사용량이 무료지만 코드와 상태 파일(웹훅 ID·메시지 ID·공개 공지 링크)이 공개됩니다. 비공개 저장소는 5분 간격으로 실행 시 월 무료 사용량을 초과할 수 있으니 사용량을 확인하거나 실행 간격을 늘리세요. 웹훅 URL은 어느 경우에도 코드나 상태 파일에 저장하지 마세요.

ZIP 압축을 푼 후 다음을 저장소 루트에 업로드합니다.
- collect_updates.py
- requirements.txt
- sent-updates.json
- test_updates.py
- README.md
- .gitignore (선택)

GitHub 웹에서 Add file → Create new file → 파일 이름에 **.github/workflows/updates.yml** 입력.
압축 안의 동일 경로 updates.yml을 메모장으로 열어 전체 내용을 복사하여 붙여넣고 Commit changes.
(이미 Git으로 업로드했다면 이 파일을 다시 만들 필요 없습니다.)

## 2. 업데이트 전용 디스코드 웹훅 생성

디스코드 테스트 서버에 두 텍스트 채널 #steam-update, #kakao-update를 생성합니다.
각 채널의 설정 → 연동(Integrations) → 웹후크(Webhooks) → 새 웹후크 → 채널 확인 → 웹후크 URL 복사.
기존 이벤트 웹훅과 섞지 마세요. 웹훅 URL은 비밀번호와 같은 정보이므로 채팅에 공유하거나 스크린샷에 노출하지 마세요.

## 3. GitHub Secrets

새 저장소 Settings → Secrets and variables → Actions → Secrets 탭 → New repository secret.

| Name | Secret |
| --- | --- |
| STEAM_WEBHOOK_URL | 스팀 업데이트 채널 웹훅 URL |
| KAKAO_WEBHOOK_URL | 카카오 업데이트 채널 웹훅 URL |

하나의 플랫폼을 여러 서버에 보내려면 해당 Secret에 URL을 줄바꿈 또는 쉼표로 나열하면 됩니다.

## 4. 미리보기 / 테스트 전송

1. 저장소 Actions 탭 → PUBG Update → Run workflow.
2. mode: preview, days: 7, platform: all → Run workflow. 이 모드는 메시지를 전송하거나 상태 파일을 수정하지 않습니다.
3. 실행 결과 → updates → Check sources / send updates 로그에서 두 플랫폼의 제목, 시간, 상태 및 링크를 확인합니다. 최근 7일 글이 없다면 days=14 또는 30으로 미리보기하세요.
4. 동일 메뉴에서 mode: send, days: 7, platform: all으로 실행하여 실제 전송. 이미 전달된 공지가 있다면 중복 전송하지 않습니다.
5. 두 채널에서 내용이 정상 표시되는지 확인한 뒤 자동 실행을 설정합니다.

## 5. 자동 실행 켜기

Settings → Secrets and variables → Actions → Variables 탭 → New repository variable.
Name: PUBG_AUTO_ENABLED / Value: true.

약 5분 간격을 목표로 실행합니다. GitHub 일정은 지연될 수 있으며 정각 알림을 보장하지 않습니다. 꺼 두려면 값을 false로 바꾸세요. 공개 저장소는 장기간 활동이 없으면 예약 실행이 비활성화될 수 있습니다.
Settings → Actions → General의 Workflow permissions 또는 저장소 정책에서 Actions의 contents: write 권한이 허용되어야 상태 파일 커밋이 가능합니다. 보호 브랜치가 상태 커밋을 막으면 중복 방지에 장애가 발생하므로 별도 브랜치 정책 확인이 필요합니다.

## 유지보수 및 제약

- 점검 진행 중은 공식 예정 시작 시각을 기준으로 표시하며, 완료는 공식 표시를 근거로 합니다.
- 실제 완료 시각이 명시되지 않은 공지는 완료 시간 '공식 시간 미공개'로 표시합니다.
- 공식 사이트의 HTML/공개 카페 API가 바뀌거나 GitHub 러너에서 차단되면 수집을 수정해야 합니다. 수집 실패는 로그에 나타나며 이미 등록된 메시지를 삭제하거나 완료로 바꾸지 않습니다.
- 요약은 규칙 기반이라 복잡한 표와 변경 사항 전체를 완벽하게 요약하지는 못합니다. 공식 원문 링크로 확인 가능.
- 동일 글 번호의 공식 수정은 기존 메시지에 반영합니다. 공식 사이트에서 새 글 번호로 별개 완료 공지를 게시하면 별개의 메시지가 될 수 있습니다.
- 직접 삭제된 디스코드 공지는 자동 재생성하지 않도록 기존 기록을 보존합니다.
- Discord 전송 후 GitHub 상태 파일 저장 실패·네트워크 타임아웃 등 예외 시 재실행 전에 실제 채널을 확인하세요. 웹훅 자체에는 완전한 중복 방지용 트랜잭션 기능이 없습니다.
- 수동으로 send를 누를 때도 원문 변경 및 시간 상태를 확인합니다. 테스트용 preview는 아무 메시지도 보내지 않습니다.
- 기록 파일을 지우면 중복 방지 정보도 지워집니다. 삭제하지 마세요.
- 예약 빈도 변경: .github/workflows/updates.yml의 cron을 '7,37 * * * *' 등으로 변경하면 30분 주기가 됩니다.

## 로컬 검증

python -m pip install -r requirements.txt
python -m unittest -v
python collect_updates.py --mode preview --days 7

테스트는 실제 웹훅 대신 가짜 응답으로 점검 상태/중복 방지/기존 메시지 수정/제재 필터를 확인합니다.
