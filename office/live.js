const sendButton = document.getElementById('send-job');
const promptInput = document.getElementById('job-prompt');
let connected = false;
let submitting = false;
let pendingSubmission;

function updateSendButton() {
  sendButton.disabled = !connected || submitting;
}

function connectLiveView() {
  const feed = new EventSource('/events');
  feed.onmessage = event => {
    const job = JSON.parse(event.data);
    if (!Object.hasOwn(jobNames, job.state)) return;
    latestJob = job;
    connected = true;
    updateSendButton();
    board.dataset.state = job.state;
    document.getElementById('job-state').textContent =
      [jobNames[job.state], job.id ? '#' + job.id : '', job.detail].filter(Boolean).join(' · ');
    document.getElementById('queue-size').textContent = '대기 ' + job.queued + '건';
    const result = job.last_result;
    document.getElementById('result-panel').hidden = !result;
    document.getElementById('result-title').textContent = result ?
      '최근 결과 #' + result.id + ' · ' + jobNames[result.state] : '';
    document.getElementById('job-answer').textContent = result?.answer || result?.detail || '';
    document.getElementById('job-tokens').textContent = result?.output_tokens == null ? '' :
      '실측 로컬 토큰 · 입력 ' + result.input_tokens + ' / 출력 ' + result.output_tokens;
  };
  feed.onerror = () => {
    latestJob = {state: 'offline', detail: '서버 연결 끊김', answer: ''};
    board.dataset.state = 'offline';
    connected = false;
    updateSendButton();
    document.getElementById('job-state').textContent = '연결 끊김 · 재연결 중';
  };
}

document.getElementById('live-form').addEventListener('submit', async event => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  if (!prompt || sendButton.disabled) return;
  submitting = true;
  updateSendButton();
  const notice = document.getElementById('job-notice');
  notice.textContent = '';
  if (pendingSubmission?.prompt !== prompt) pendingSubmission = {prompt, request_id: crypto.randomUUID()};
  try {
    const reply = await fetch('/jobs', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'X-Office-Request': '1'},
      body: JSON.stringify(pendingSubmission),
      signal: AbortSignal.timeout(10000)
    });
    const response = await reply.json();
    if (!reply.ok) throw new Error(response.detail);
    notice.textContent = '업무 #' + response.id + ' 접수';
    pendingSubmission = undefined;
    if (promptInput.value.trim() === prompt) promptInput.value = '';
  } catch (error) {
    notice.textContent = '접수 확인 필요 · ' + error.message;
  } finally {
    submitting = false;
    updateSendButton();
  }
});
