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


function installLiveDesk() {
  const seats = privateView ? Object.entries(deskLayout) : [['qwen', deskLayout.qwen]];
  state.agents = seats.map(([id, x]) => {
    const typeIndex = AI_CHARACTER_TYPES.findIndex(type => type.id === id);
    const worker = createAgent(typeIndex);
    worker.agentId = id;
    worker.x = x + .5;
    worker.y = 8.5;
    worker.chatText = '연결 확인';
    if (!state.items.has(keyOf(x, 9))) {
      state.items.set(keyOf(x, 9), {x, y: 9, type: 'chair', rot: 1, variant: 0});
      state.items.set(keyOf(x, 10), {x, y: 10, type: 'desk', rot: 3, variant: 0});
    }
    return worker;
  });
  focusLiveDesk();
  updateStats();
  connectLiveView();
}

function focusLiveDesk() {
  state.zoom = privateView ? Math.min(1.5, canvas.width / 460) : 1.65;
  const seat = gridToScreen(privateView ? 11.5 : 9.5, 9.5);
  state.camX += canvas.width / 2 - seat.x;
  state.camY += canvas.height / 2 - seat.y + 16;
}

function updateLiveAgent(dt) {
  state.animTime = (state.animTime || 0) + dt;
  for (const a of state.agents) moveLiveAgent(a, dt);
}

function moveLiveAgent(a, dt) {
  const status = privateView ? (liveStaff[a.agentId]?.state || 'offline') : latestJob.state;
  const working = status === 'working';
  const target = working ? 9.5 : 8.5;
  const remaining = target - a.y;
  const step = Math.min(Math.abs(remaining), dt * 2.5);
  a.y += Math.sign(remaining) * step;
  a.walkPhase += step * 2 * Math.PI;
  a.workPhase += dt * 7;
  a.dir = working ? 1 : 3;
  a.seatKey = null;
  a.chatText = jobNames[status];
  if (Math.abs(a.y - target) > 0.0001) {
    a.state = 'wander';
  } else if (working) {
    a.state = 'sitting';
    a.seatKey = keyOf(deskLayout[a.agentId], 9);
    a.task = '작업 중';
  } else {
    a.state = 'idle';
    a.task = jobNames[status];
  }
  if (a.agentId === 'qwen' && board.dataset.pose !== a.state) board.dataset.pose = a.state;
}
