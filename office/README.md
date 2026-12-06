# 실제 Qwen 사무실

브라우저에서 일을 보내면 Qwen이 책상으로 이동해 작업한다. 업무는 등록 순서로 한 건씩 처리한다. 폼에는 현재 업무와 대기 건수, 최근 결과와 토큰 수가 표시된다.

1. **Python 3.13**과 **Ollama**가 설치된 Windows에서 Ollama를 실행한다. PowerShell에서 아래를 확인한다. `qwen3.5:4b`가 없으면 `ollama pull qwen3.5:4b`로 받은 뒤 진행한다.

   ```powershell
   py -3.13 --version
   ollama list
   ```

2. 저장소 루트의 **사무실 시작.cmd**를 더블클릭한다. 터미널을 이용할 때는 저장소 루트에서 `py -3.13 .\office\office.py --open`을 실행한다. 이미 켜져 있으면 브라우저에서 [사무실](http://127.0.0.1:17861)을 연다.
3. 업무를 입력해 보낸다. 최대 20건을 진행·대기 상태로 보관하고, 완료한 작업은 **최근 20건 기록**에서 본다. 터미널에서 Ctrl+C로 종료한다. 재기동하면 아직 시작하지 않은 일을 이어받고, 종료 당시 실행 중이던 일은 다시 접수할 수 있게 오류로 남긴다.

화면과 Ollama는 PC의 루프백에서 통신한다. 결과는 `office/runtime/office.sqlite3`에 남으므로 사무실을 닫은 상태에서 백업한다. 이 단계의 추가 모델 API 비용은 0원이다. NAS와 폰은 별도 [9B장](../docs/office-operations.md#chapter-9b)에 나온 읽기 전용 구성으로 확장한다.

사용 조건과 다음 단계는 [구축·운영 백서](../docs/office-operations.md)에 있다. 현재 연결은 Qwen이다. Claude·GPT·Gemini의 구독 연동과 피클 인계는 다음 구현 단계다.
