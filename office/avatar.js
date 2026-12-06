/* This script is inserted in the same scope as the upstream renderer. */
let latestJob = {state: 'offline', detail: '연결 확인 중', answer: ''};
const jobNames = {
  offline: '연결 확인', idle: '대기', queued: '배정 대기', working: '작업 중',
  done: '완료', partial: '검토 필요', error: '오류', stale: '워커 응답 만료',
  handoff_pending: '앱 전달 대기', handoff_sent: '회신 대기', returned: '회신 등록'
};
const board = document.getElementById('live-panel');
const deskLayout = {qwen: 9, gpt: 11, claude: 13, gemini: 7, pickle: 15};
const privateView = Boolean(document.getElementById('live-form'));
let liveStaff = {};
let liveSessions = [];

// 세션 직원 자리: 책상 줄 두 개(의자 y=14, 18)에 다섯 칸씩. 기존 가구와 겹치지 않는 빈 바닥이다.
const sessionSlots = [];
for (const chairY of [14, 18]) for (const x of [7, 9, 11, 13, 15]) sessionSlots.push({x, chairY, session: null});

// 중앙 관리자. 그림 팩(MANAGER_PACK)이 있으면 쓰고, 없으면 임시 그림을 직접 그린다.
const MANAGER_TYPE = {id: 'manager', label: '뚱이 · 관리자', badgeBg: '#e0678a', tasks: ['대기']};
const managerSpeech = {text: '', until: 0};
const MANAGER_IDLE_LINE = '무엇을 도와드릴까요?';

function say(text) {
  managerSpeech.text = text;
  managerSpeech.until = performance.now() + 9000;
}

// 임시 관리자 그림: 단색 분홍 별 캐릭터. 실제 아트가 들어오면 사용되지 않는다.
function placeholderManager() {
  const c = document.createElement('canvas');
  c.width = 60;
  c.height = 92;
  const g = c.getContext('2d');
  const poly = (pts, fill, stroke) => {
    g.beginPath();
    pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
    g.closePath();
    g.fillStyle = fill;
    g.fill();
    if (stroke) { g.strokeStyle = stroke; g.lineWidth = 2; g.stroke(); }
  };
  poly([[30, 3], [39, 30], [57, 31], [43, 49], [48, 82], [30, 68], [12, 82], [17, 49], [3, 31], [21, 30]], '#f29a9a', '#c76b6b');
  poly([[14, 52], [46, 52], [49, 72], [33, 72], [30, 65], [27, 72], [11, 72]], '#a5d142', '#6b8f1f');
  g.fillStyle = '#8a5fb5';
  for (const [x, y] of [[20, 60], [38, 62], [30, 68]]) { g.beginPath(); g.arc(x, y, 3, 0, 7); g.fill(); }
  g.fillStyle = '#fff';
  for (const x of [24, 36]) { g.beginPath(); g.arc(x, 23, 5.5, 0, 7); g.fill(); }
  g.fillStyle = '#111';
  for (const x of [25, 35]) { g.beginPath(); g.arc(x, 24, 2, 0, 7); g.fill(); }
  g.fillStyle = '#9b2c3c';
  g.beginPath();
  g.arc(30, 33, 6, 0, Math.PI);
  g.fill();
  const url = c.toDataURL('image/png');
  return {stand: [url, url, url, url]};
}

function installManagerSprites() {
  const mk = src => { const im = new Image(); im.src = src; return im; };
  const pack = (typeof MANAGER_PACK !== 'undefined' && MANAGER_PACK) ? MANAGER_PACK : placeholderManager();
  const four = pose => (pack[pose] || pack.stand).map(mk);
  spritePack.chars.manager = {
    stand: four('stand'), walk1: four('walk1'), walk2: four('walk2'),
    sit_idle: four('sit_idle'), sit_work: four('sit_work'), sit_write: four('sit_write')
  };
}

function placeDesk(x, chairY) {
  if (state.items.has(keyOf(x, chairY))) return;
  state.items.set(keyOf(x, chairY), {x, y: chairY, type: 'chair', rot: 1, variant: 0});
  state.items.set(keyOf(x, chairY + 1), {x, y: chairY + 1, type: 'desk', rot: 3, variant: 0});
}

function installLiveDesk() {
  const seats = privateView ? Object.entries(deskLayout) : [['qwen', deskLayout.qwen]];
  state.agents = seats.map(([id, x]) => {
    const typeIndex = AI_CHARACTER_TYPES.findIndex(type => type.id === id);
    const worker = createAgent(typeIndex);
    worker.agentId = id;
    worker.x = x + .5;
    worker.y = 8.5;
    worker.chatText = '연결 확인';
    placeDesk(x, 9);
    return worker;
  });
  if (privateView) {
    installManagerSprites();
    const manager = createAgent(0);
    manager.agentId = 'manager';
    manager.isManager = true;
    manager.aiType = MANAGER_TYPE;
    manager.x = 11.5;
    manager.y = 6.5;
    manager.dir = 1;
    manager.task = '대기';
    state.agents.push(manager);
  }
  focusLiveDesk();
  updateStats();
  connectLiveView();
}

// 세션 직원: 소속 AI와 같은 그림을 쓰고, 머리 위 팻말에 전문분야를 적는다.
function addSessionAgent(session) {
  const slot = sessionSlots.find(item => !item.session);
  const typeIndex = AI_CHARACTER_TYPES.findIndex(type => type.id === session.agent);
  if (!slot || typeIndex < 0) return;
  slot.session = session.id;
  const base = AI_CHARACTER_TYPES[typeIndex];
  const worker = createAgent(typeIndex);
  worker.aiType = {...base, label: base.label + ' · ' + session.specialty};
  worker.agentId = session.agent;
  worker.sessionId = session.id;
  worker.deskX = slot.x;
  worker.chairY = slot.chairY;
  worker.x = slot.x + .5;
  worker.y = slot.chairY - .5;
  worker.chatText = jobNames[session.state] || '대기';
  placeDesk(slot.x, slot.chairY);
  state.agents.push(worker);
}

function removeSessionAgent(slot) {
  const index = state.agents.findIndex(agent => agent.sessionId === slot.session);
  if (index >= 0) state.agents.splice(index, 1);
  state.items.delete(keyOf(slot.x, slot.chairY));
  state.items.delete(keyOf(slot.x, slot.chairY + 1));
  slot.session = null;
}

function syncSessionAgents() {
  if (!privateView) return;
  const open = new Set(liveSessions.map(session => session.id));
  for (const slot of sessionSlots) if (slot.session && !open.has(slot.session)) removeSessionAgent(slot);
  for (const session of liveSessions) {
    if (!state.agents.some(agent => agent.sessionId === session.id)) addSessionAgent(session);
    // 전문분야 팻말은 서버 값이 바뀌면 따라간다(같은 직원의 이름은 바뀌지 않지만 안전하게 맞춘다).
    const agent = state.agents.find(item => item.sessionId === session.id);
    const base = AI_CHARACTER_TYPES.find(type => type.id === session.agent);
    if (agent && base) agent.aiType = {...base, label: base.label + ' · ' + session.specialty};
  }
  const rows = liveSessions.length ? (liveSessions.length > 5 ? 2 : 1) : 0;
  if (rows !== syncSessionAgents.rows) {
    syncSessionAgents.rows = rows;
    focusLiveDesk();
  }
  updateStats();
}
syncSessionAgents.rows = 0;

function focusLiveDesk() {
  const lastChairY = liveSessions.length > 5 ? 18 : liveSessions.length ? 14 : 9;
  state.zoom = privateView ? Math.min(liveSessions.length ? 1.1 : 1.5, canvas.width / 460) : 1.65;
  const centerY = privateView ? (6.5 + lastChairY + 1) / 2 : 9.5;
  const seat = gridToScreen(privateView ? 11.5 : 9.5, centerY);
  state.camX += canvas.width / 2 - seat.x;
  state.camY += canvas.height / 2 - seat.y + 16;
}

function updateLiveAgent(dt) {
  state.animTime = (state.animTime || 0) + dt;
  for (const a of state.agents) moveLiveAgent(a, dt);
}

// 뚱이가 직원 자리까지 걸어가 지시를 전해 주고 돌아오는 연출. 모델을 부르지 않는 화면 효과다.
const MANAGER_HOME = {x: 11.5, y: 6.5};
const managerErrands = [];
let managerErrand = null;

function dispatchManager(response) {
  if (!privateView || !response || !response.agent) return;
  const line = response.action === 'hired' ? '새 직원이에요! 잘 부탁해요' :
    response.action === 'fired' ? '수고했어요, 퇴근!' : '이 일 부탁해요!';
  if (managerErrands.length < 4) managerErrands.push({agent: response.agent, sessionId: response.session_id ?? null, line});
}

function errandTarget(errand) {
  const worker = state.agents.find(item => !item.isManager && item.agentId === errand.agent &&
    (item.sessionId ?? null) === errand.sessionId);
  return worker ? {x: worker.x + .9, y: worker.y} : null;
}

// 뚱이가 아직 지시를 전하러 오는 중이면 그 직원은 일어서서 기다린다. 도착하면 뚱이를 보며 듣는다.
function sameWorker(errand, worker) {
  return errand.agent === worker.agentId && (errand.sessionId ?? null) === (worker.sessionId ?? null);
}

function awaitingBriefing(worker) {
  if (!privateView) return false;
  if (managerErrand && managerErrand.phase !== 'back' && sameWorker(managerErrand, worker)) return true;
  return managerErrands.some(errand => sameWorker(errand, worker));
}

function listeningTo(worker) {
  return Boolean(managerErrand && managerErrand.phase === 'hand' && sameWorker(managerErrand, worker));
}

function directionOf(dx, dy) {
  return Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 0 : 2) : (dy > 0 ? 1 : 3);
}

function stepManager(a, goal, dt) {
  const dx = goal.x - a.x;
  const dy = goal.y - a.y;
  const distance = Math.hypot(dx, dy);
  if (distance < 0.05) return true;
  const step = Math.min(distance, dt * 2.4);
  a.x += dx / distance * step;
  a.y += dy / distance * step;
  a.walkPhase += step * 2 * Math.PI;
  a.dir = directionOf(dx, dy);
  a.state = 'wander';
  return false;
}

function moveManager(a, dt) {
  a.task = '대기';
  if (!managerErrand && managerErrands.length) {
    const next = managerErrands.shift();
    const goal = errandTarget(next);
    managerErrand = goal ? {...next, goal, phase: 'go', wait: 0} : null;
  }
  if (managerErrand) {
    const errand = managerErrand;
    a.chatText = errand.phase === 'go' ? '갑니다!' : errand.phase === 'back' ? '돌아가요' : errand.line;
    if (errand.phase === 'go' && stepManager(a, errand.goal, dt)) errand.phase = 'hand';
    else if (errand.phase === 'hand') {
      a.state = 'idle';
      const worker = state.agents.find(item => !item.isManager && sameWorker(errand, item));
      a.dir = worker ? directionOf(worker.x - a.x, worker.y - a.y) : 2;
      errand.wait += dt;
      if (errand.wait > 2.2) errand.phase = 'back';
    } else if (errand.phase === 'back' && stepManager(a, MANAGER_HOME, dt)) managerErrand = null;
    return;
  }
  a.state = 'idle';
  a.dir = 1;
  const line = performance.now() < managerSpeech.until ? managerSpeech.text : MANAGER_IDLE_LINE;
  a.chatText = line.length > 26 ? line.slice(0, 25) + '…' : line;
}

function moveLiveAgent(a, dt) {
  if (a.isManager) return moveManager(a, dt);
  const session = a.sessionId ? liveSessions.find(item => item.id === a.sessionId) : null;
  const status = privateView ? ((session || liveStaff[a.agentId])?.state || 'offline') : latestJob.state;
  // 지시를 받은 직원은 책상에 앉아 처리한다. 앱으로 넘긴 일(전달 대기·회신 대기)도 앉아서 기다린다.
  const active = privateView ? ['working', 'queued', 'handoff_pending', 'handoff_sent'].includes(status) : status === 'working';
  const working = active && !awaitingBriefing(a);
  if (privateView && listeningTo(a)) {
    const boss = state.agents.find(item => item.isManager);
    a.state = 'idle';
    a.task = '지시 듣는 중';
    a.chatText = '알겠습니다!';
    if (boss) a.dir = directionOf(boss.x - a.x, boss.y - a.y);
    return;
  }
  const chairY = a.chairY ?? 9;
  const deskX = a.deskX ?? deskLayout[a.agentId];
  const target = chairY + (working ? .5 : -.5);
  const remaining = target - a.y;
  const step = Math.min(Math.abs(remaining), dt * 2.5);
  a.y += Math.sign(remaining) * step;
  a.walkPhase += step * 2 * Math.PI;
  a.workPhase += dt * 7;
  a.seatKey = null;
  a.chatText = jobNames[status];
  const moving = Math.abs(a.y - target) > 0.0001;
  // 걸어서 자리로 돌아갈 때만 뒷모습. 제자리 대기는 모두 같은 앞모습 자세를 쓴다.
  // (GPT의 뒷모습 대기 그림만 정면 뒤통수라 다른 직원과 각도가 달라 보였다.)
  a.dir = (working || !moving) ? 1 : 3;
  if (moving) {
    a.state = 'wander';
  } else if (working) {
    a.state = 'sitting';
    a.seatKey = keyOf(deskX, chairY);
    a.task = '작업 중';
  } else {
    a.state = 'idle';
    a.task = jobNames[status];
  }
  if (a.agentId === 'qwen' && !a.sessionId && board.dataset.pose !== a.state) board.dataset.pose = a.state;
}
