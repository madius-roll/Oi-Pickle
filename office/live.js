const sendButton = document.getElementById('send-job');
const promptInput = document.getElementById('job-prompt');
const assignee = document.getElementById('job-agent');
const notice = document.getElementById('job-notice');
const apps = {
  gpt: 'https://chatgpt.com/', claude: 'https://claude.ai/new',
  gemini: 'https://gemini.google.com/app',
  pickle: 'https://play.google.com/store/apps/details?id=com.pickle.client&hl=ko',
};
const routeNames = {local: '로컬', subscription: '구독 CLI 사용 설정', manual: '수동 인계'};
const cards = new Map();
let connected = false;
let submitting = false;
let pendingSubmission;

function updateSendButton() {
  sendButton.disabled = !connected || submitting;
}

async function post(url, data) {
  const reply = await fetch(url, {
    method: 'POST',
    headers: {'Content-Type': 'application/json', 'X-Office-Request': '1'},
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(10000)
  });
  const response = await reply.json();
  if (!reply.ok) throw new Error(response.detail);
  return response;
}

function addElement(parent, tag, text = '') {
  const element = document.createElement(tag);
  element.textContent = text;
  parent.append(element);
  return element;
}

function renderStaff() {
  const list = document.getElementById('staff-status');
  list.replaceChildren();
  for (const [id, staff] of Object.entries(liveStaff)) {
    const item = addElement(list, 'li');
    item.dataset.staff = id;
    item.dataset.state = connected ? staff.state : 'offline';
    addElement(item, 'strong', staff.name);
    addElement(item, 'span', routeNames[staff.route] + ' · ' + (connected ? jobNames[staff.state] : '연결 끊김'));
  }
}

function handoffCard(job) {
  const card = document.createElement('article');
  card.className = 'handoff-card';
  card.dataset.state = job.state;
  card.dataset.handoff = job.id;
  addElement(card, 'h3', liveStaff[job.agent].name + ' #' + job.id + ' · ' + jobNames[job.state]);
  addElement(card, 'p', job.detail);
  addElement(card, 'pre', job.prompt);
  const copy = addElement(card, 'button', '지시 복사');
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(job.prompt);
      notice.textContent = '업무 #' + job.id + ' 지시를 복사했습니다.';
    } catch {
      notice.textContent = '지시 문장을 선택해 직접 복사해 주세요.';
    }
  };
  const app = addElement(card, 'a', job.agent === 'pickle' ? '피클 앱 안내' : '공식 앱 열기');
  app.href = apps[job.agent];
  app.target = '_blank';
  app.rel = 'noopener noreferrer';
  let input;
  if (job.state === 'handoff_sent') {
    const label = addElement(card, 'label', '앱에서 받은 회신');
    input = addElement(label, 'textarea');
    input.rows = 3;
    input.maxLength = 12000;
  }
  const action = addElement(card, 'button', input ? '회신 등록' : '앱에 전달했어요');
  action.onclick = async () => {
    const answer = input?.value.trim();
    if (input && !answer) {
      input.focus();
      return;
    }
    action.disabled = true;
    try {
      await post('/handoff', {id: job.id, action: input ? 'return' : 'sent', answer});
      notice.textContent = input ? '회신을 등록했습니다.' : '앱 전달을 기록했습니다.';
    } catch (error) {
      notice.textContent = error.message;
      action.disabled = false;
    }
  };
  return card;
}

function renderHandoffs(handoffs) {
  const list = document.getElementById('handoffs');
  const current = new Set(handoffs.map(job => job.id));
  for (const [id, card] of cards) {
    if (!current.has(id)) {
      card.remove();
      cards.delete(id);
    }
  }
  for (const job of handoffs) {
    const existing = cards.get(job.id);
    if (existing?.dataset.state === job.state) continue;
    const next = handoffCard(job);
    if (existing) existing.replaceWith(next);
    else list.append(next);
    cards.set(job.id, next);
  }
  document.getElementById('handoff-panel').hidden = !handoffs.length;
  list.inert = false;
}

function connectLiveView() {
  const feed = new EventSource('/events');
  feed.onmessage = event => {
    const job = JSON.parse(event.data);
    if (!Object.hasOwn(jobNames, job.state)) return;
    latestJob = job;
    connected = true;
    liveStaff = job.staff;
    updateSendButton();
    renderStaff();
    renderHandoffs(job.handoffs);
    board.dataset.state = job.state;
    document.getElementById('job-state').textContent =
      [jobNames[job.state], job.id ? '#' + job.id : '', job.detail].filter(Boolean).join(' · ');
    document.getElementById('queue-size').textContent = '대기 ' + job.queued + '건';
    const result = job.last_result;
    document.getElementById('result-panel').hidden = !result;
    document.getElementById('result-title').textContent = result ?
      '최근 결과 #' + result.id + ' · ' + liveStaff[result.agent].name + ' · ' + jobNames[result.state] : '';
    document.getElementById('job-answer').textContent = result?.answer || result?.detail || '';
    document.getElementById('job-tokens').textContent = result?.output_tokens == null ? '' :
      '실측 로컬 토큰 · 입력 ' + result.input_tokens + ' / 출력 ' + result.output_tokens;
  };
  feed.onerror = () => {
    latestJob = {state: 'offline', detail: '서버 연결 끊김', answer: ''};
    board.dataset.state = 'offline';
    connected = false;
    updateSendButton();
    renderStaff();
    document.getElementById('handoffs').inert = true;
    document.getElementById('job-state').textContent = '연결 끊김 · 재연결 중';
  };
  window.addEventListener('resize', () => {
    resizeCanvas();
    focusLiveDesk();
  });
}

document.getElementById('live-form').addEventListener('submit', async event => {
  event.preventDefault();
  const prompt = promptInput.value.trim();
  const agent = assignee.value;
  if (!prompt || sendButton.disabled) return;
  submitting = true;
  updateSendButton();
  notice.textContent = '';
  if (pendingSubmission?.prompt !== prompt || pendingSubmission.agent !== agent) {
    pendingSubmission = {prompt, agent, request_id: crypto.randomUUID()};
  }
  try {
    const response = await post('/jobs', pendingSubmission);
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
