# AI 가상 사무실 빌더 (oi-pickle)

## 처음 읽을 문서

**[AI 가상 사무실 구축·운영 백서](docs/office-operations.md)** · 추천 구조, API 크레딧 0원 운영, 실제 업무 흐름, Windows·NAS 실습과 검수 기준

AI 도구는 루트의 [AGENTS.md](AGENTS.md)부터 읽는다. Claude Code와 Gemini용 지침 파일도 같은 원칙과 백서를 가리킨다.

진행 중인 다음 단계와 마지막 검증은 [작업 인수인계](HANDOFF.md)에 기록한다.

## 실제 사무실 실행

Windows에서 Ollama를 켜고 [설치 확인](office/README.md)을 마친 뒤 **사무실 시작.cmd**를 실행한다. Qwen이 대기열을 처리하고, 다른 직원에게 보낸 업무는 선택한 연결 경로에 따라 구독 CLI 또는 앱 인계로 진행한다.

- `index.html` : 쿼터뷰 픽셀아트 AI 가상 사무실 빌더 웹 앱 (단일 HTML 파일, 바로 실행 가능)
- `assets/` : 5종 AI 캐릭터 12포즈 시트, 의자 3종(4방향), 책상 3종(4방향), 책상 소품 시트
