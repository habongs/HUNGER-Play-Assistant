# 개발 로드맵 및 PC 간 동기화 가이드 (`docs/ROADMAP_AND_SYNC.md`)

## 1. 버전별 개발 로드맵

| 버전 | 단계 | 핵심 구현 목표 | 완료 기준 (Definition of Done) |
| :---: | :--- | :--- | :--- |
| **v0.0** | Phase 0 (완료) | 아키텍처·SQLite 마스터 스키마·DuksanBI 양식 README·Git 초기 푸시 | 다른 PC에서 `git clone` 후 즉시 Phase 1 착수 가능 |
| **v0.1** | Phase 1 | SQLite 초기화 + 외부 DB(MetaForge/Companion/TH.GL) 동기화 + 로컬 `Game.locres` 한패 임포터 + 컴패니언 웹 뼈대(`:4173`) | 900+ 아이템이 한패명·영문명·초성으로 검색되고, 동기화 시 개인 테이블이 무손실 유지됨 |
| **v0.2** | Phase 2 | **개인 창고 & 퀘스트 스마트 트래커** | 창고 보유 수량 입력 시 `MUST_LOOT`(부족 수량) vs `STASH_SUFFICIENT`(이미 충분·먹지 말기) 즉시 판정, 퀘스트 완료 체크 및 스캐빈저 재료 연동 |
| **v0.3** | Phase 3 | **무기·방어구·가방·제작법 DB 체크리스트** | 카테고리/등급/탄종/부위 필터링, 스펙 조회, 보유 개수·제작법 등록·파밍 찜(⭐) 체크 저장 |
| **v0.4** | Phase 4 | **인터랙티브 파밍 맵 + 완전 숨김 토글 오버레이** | 부족한 퀘스트품 스폰·열쇠·탈출구·영구 북마크·5경유지 표시 + 단축키(`F6~F8`) 완전 숨김 토글 |
| **v1.0** | Phase 5 | **개인 데이터 JSON 백업/복원 · 패치 감지 · 안정화** | PC 간 창고/체크리스트 무손실 이관 및 게임 핫픽스 시 자동 동기화 알림 |

---

## 2. PC 간 작업 이어하기 체크리스트

### 새 PC(게이밍 PC)에서 처음 시작할 때
1. `git clone https://github.com/habongs/HUNGER-Play-Assistant.git`
2. 루트 `README.md`와 `AGENTS.md` 확인
3. `copy .env.example .env` 후 `LOCAL_KR_PATCH_LOCRES_PATH`(게임 설치 폴더 내 한글 패치 `Game.locres`) 설정
4. Phase 1부터 개발 진행

### 작업 종료 후 푸시 전 체크리스트
1. `Database/00_HungerAssistant_Schema_Master.sql` 변경 시 `Database/README.md`와 루트 `README.md` DB 객체 현황을 갱신했는가?
2. 완료한 기능을 루트 `README.md`의 **현재 상태** 및 **개발 로드맵** 체크박스에 반영했는가?
3. `git status`에 `.env`, `*.db`, `*.zip`, `*.exe`, `*.locres`, `*.pak` 파일이 포함되지 않았는가?
4. `git push origin main` 완료!
