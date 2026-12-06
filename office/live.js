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

const managerForm = document.getElementById('manager-form');
const managerText = document.getElementById('manager-text');
const managerSend = document.getElementById('manager-send');
const managerLog = document.getElementById('manager-log');
const sessionForm = document.getElementById('session-form');
const sessionMake = document.getElementById('session-make');
let pendingManager;
let pendingSession;

function updateSendButton() {
  sendButton.disabled = !connected || submitting;
  managerSend.disabled = !connected || submitting;
  sessionMake.disabled = !connected || submitting;
}

function logManager(kind, text) {
  const line = document.createElement('p');
  line.className = kind;
  line.textContent = text;
  managerLog.append(line);
  while (managerLog.children.length > 40) managerLog.firstChild.remove();
  managerLog.scrollTop = managerLog.scrollHeight;
}

// 세션 직원은 '직접 지시할 직원' 목록에도 나타난다. 값은 agent 또는 s<번호>.
function renderSessions() {
  const list = document.getElementById('session-list');
  list.replaceChildren();
  if (!liveSessions.length) addElement(list, 'li', '아직 세션 직원이 없습니다.').className = 'none';
  for (const session of liveSessions) {
    const item = addElement(list, 'li');
    const who = addElement(item, 'strong', liveStaff[session.agent]?.name + ' · ' + session.specialty);
    const tags = [session.has_md ? '지시서' : '', session.resume === 'cli' ? '이어쓰기' : session.resume === 'link' ? '대화 링크' : '']
      .filter(Boolean).join(' · ');
    if (tags) addElement(who, 'span', tags).className = 'tag';
    addElement(item, 'span', connected ? jobNames[session.state] : '연결 끊김');
    const edit = addElement(item, 'button', '지시서');
    edit.onclick = () => toggleEditor(item, session);
    const close = addElement(item, 'button', '닫기');
    close.onclick = async () => {
      close.disabled = true;
      try {
        await post('/sessions/close', {id: session.id});
        notice.textContent = who.textContent + ' 직원을 닫았습니다.';
      } catch (error) {
        notice.textContent = error.message;
        close.disabled = false;
      }
    };
  }
  const keep = assignee.value;
  for (const option of [...assignee.options]) if (option.value.startsWith('s')) option.remove();
  for (const session of liveSessions) {
    const option = document.createElement('option');
    option.value = 's' + session.id;
    option.textContent = liveStaff[session.agent]?.name + ' · ' + session.specialty;
    assignee.append(option);
  }
  assignee.value = [...assignee.options].some(option => option.value === keep) ? keep : 'qwen';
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
  addElement(card, 'h3', liveStaff[job.agent].name + (job.specialty ? ' · ' + job.specialty : '') +
    ' #' + job.id + ' · ' + jobNames[job.state]);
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
  if (job.mail_subject) {
    // 피클: 제목에 [to.Oi-Pickle]이 들어간 메일을 보내면 피클이 보고 이행한다. 작성창만 열고 보내기는 직접 누른다.
    const query = 'to=' + encodeURIComponent(job.mail_to || '') + '&su=' + encodeURIComponent(job.mail_subject) +
      '&body=' + encodeURIComponent(job.prompt);
    if (job.mail_to) {
      const gmail = addElement(card, 'a', '메일 작성창 열기');
      gmail.href = 'https://mail.google.com/mail/?view=cm&fs=1&' + query;
      gmail.target = '_blank';
      gmail.rel = 'noopener noreferrer';
    } else {
      addElement(card, 'p', '받는 주소를 office/private/pickle_mail.txt에 적으면 메일 작성창이 열립니다.');
    }
    const subject = addElement(card, 'button', '제목 복사');
    subject.onclick = async () => {
      try {
        await navigator.clipboard.writeText(job.mail_subject);
        notice.textContent = '제목을 복사했습니다. 제목에 ' + '[to.Oi-Pickle]' + '이 있어야 피클이 봅니다.';
      } catch {
        notice.textContent = job.mail_subject;
      }
    };
  } else {
    const app = addElement(card, 'a', job.link ? '기존 대화 열기' : '공식 앱 열기');
    app.href = job.link || apps[job.agent];
    app.target = '_blank';
    app.rel = 'noopener noreferrer';
  }
  if (job.resume_cmd) {
    const resume = addElement(card, 'button', '이어쓰기 명령 복사');
    resume.onclick = async () => {
      try {
        await navigator.clipboard.writeText(job.resume_cmd);
        notice.textContent = '터미널에 붙여 넣으면 기존 대화를 이어서 엽니다.';
      } catch {
        notice.textContent = job.resume_cmd;
      }
    };
  }
  let input;
  if (job.state === 'handoff_sent') {
    const label = addElement(card, 'label', '앱에서 받은 회신');
    input = addElement(label, 'textarea');
    input.rows = 3;
    input.maxLength = 12000;
  }
  const action = addElement(card, 'button', input ? '회신 등록' : job.agent === 'pickle' ? '메일 보냈어요' : '앱에 전달했어요');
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
    liveSessions = job.sessions || [];
    updateSendButton();
    renderStaff();
    renderSessions();
    syncSessionAgents();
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
  const target = assignee.value;
  const session = target.startsWith('s') ? liveSessions.find(item => 's' + item.id === target) : null;
  const agent = session ? session.agent : target;
  const session_id = session ? session.id : null;
  if (!prompt || sendButton.disabled) return;
  submitting = true;
  updateSendButton();
  notice.textContent = '';
  if (pendingSubmission?.prompt !== prompt || pendingSubmission.agent !== agent ||
      pendingSubmission.session_id !== session_id) {
    pendingSubmission = {prompt, agent, session_id, request_id: crypto.randomUUID()};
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

managerForm.addEventListener('submit', async event => {
  event.preventDefault();
  const text = managerText.value.trim();
  if (!text || managerSend.disabled) return;
  submitting = true;
  updateSendButton();
  if (pendingManager?.text !== text) pendingManager = {text, request_id: crypto.randomUUID()};
  logManager('me', text);
  try {
    const response = await post('/manager', pendingManager);
    pendingManager = undefined;
    managerText.value = '';
    logManager('mgr', response.reply);
    say(response.reply);
    dispatchManager(response);
  } catch (error) {
    logManager('mgr', '맡기지 못했어요 · ' + error.message);
    say('맡기지 못했어요');
  } finally {
    submitting = false;
    updateSendButton();
  }
});

sessionForm.addEventListener('submit', async event => {
  event.preventDefault();
  const specialty = document.getElementById('session-specialty').value.trim();
  const agent = document.getElementById('session-agent').value;
  if (!specialty || sessionMake.disabled) return;
  submitting = true;
  updateSendButton();
  try {
    await post('/sessions', {agent, specialty,
      instructions: document.getElementById('session-md').value, resume: document.getElementById('session-resume').value});
    for (const id of ['session-specialty', 'session-md', 'session-resume', 'session-md-file']) document.getElementById(id).value = '';
    notice.textContent = liveStaff[agent].name + ' · ' + specialty + ' 직원이 출근했습니다.';
  } catch (error) {
    notice.textContent = error.message;
  } finally {
    submitting = false;
    updateSendButton();
  }
});

// MD 파일을 골라 지시서 칸에 채운다. 파일은 이 화면 안에서만 읽고 서버에는 저장 버튼을 눌러야 보낸다.
async function loadMarkdown(file, target) {
  if (!file) return;
  if (file.size > 20000) {
    notice.textContent = 'MD 파일은 4,000자 이내여야 합니다.';
    return;
  }
  target.value = (await file.text()).slice(0, 4000);
}
document.getElementById('session-md-file').addEventListener('change', event =>
  loadMarkdown(event.target.files[0], document.getElementById('session-md')));

// 만든 직원의 지시서·이어쓸 대화를 고친다.
async function toggleEditor(item, session) {
  const open = item.nextElementSibling;
  if (open?.classList.contains('editor')) {
    open.remove();
    return;
  }
  const row = document.createElement('li');
  row.className = 'editor';
  item.after(row);
  let detail = {instructions: '', resume: ''};
  try {
    detail = await (await fetch('/session/' + session.id)).json();
  } catch {
    notice.textContent = '지시서를 불러오지 못했습니다.';
  }
  const md = addElement(row, 'textarea');
  md.maxLength = 4000;
  md.value = detail.instructions || '';
  const file = addElement(row, 'input');
  file.type = 'file';
  file.accept = '.md,.txt,text/markdown,text/plain';
  file.onchange = () => loadMarkdown(file.files[0], md);
  const resume = addElement(row, 'input');
  resume.maxLength = 300;
  resume.placeholder = '이어서 쓸 대화 링크 또는 Claude Code 세션 ID';
  resume.value = detail.resume || '';
  const actions = addElement(row, 'div');
  actions.className = 'row';
  const save = addElement(actions, 'button', '저장');
  save.onclick = async () => {
    save.disabled = true;
    try {
      await post('/sessions/update', {id: session.id, instructions: md.value, resume: resume.value});
      notice.textContent = '지시서를 저장했습니다. 다음 업무부터 적용됩니다.';
      row.remove();
    } catch (error) {
      notice.textContent = error.message;
      save.disabled = false;
    }
  };
}
