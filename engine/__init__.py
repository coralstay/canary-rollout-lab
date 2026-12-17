# ---
# title: engine-init
# description: canary-rollout-lab 순수 Python 3 카나리·단계적 롤아웃 제어 엔진 패키지 초기화 모듈
# authors: [coralstay]
# license: AGPL-3.0-only
# status: draft
# created_date: '2026-12-17'
# updated_date: '2026-12-17'
# ---
# [왜] 외부 패키지 없이 Python 3 표준 라이브러리만으로 동작하는 카나리·롤아웃 제어기 및 SQL 마이그레이션 가드를 패키지로 묶기 위함이다.
# [동작] engine.canary_rollout과 engine.sql_migration_guard 모듈의 공개 버전을 노출한다.
# [확인] python3 -m unittest discover -s tests 실행으로 패키지 임포트와 전체 시나리오 테스트를 검증한다.
# [한계] Google Cloud Run v2 서버리스 트래픽 분할과 Cloud Monitoring v3 API를 기본 백엔드로 대상으로 한다.
"""canary-rollout-lab 프로그레시브 딜리버리 엔진 패키지."""

__version__ = "1.0.0"
