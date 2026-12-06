/* This script is inserted in the same scope as the upstream renderer. */
let latestJob = {state: 'offline', detail: '연결 확인 중', answer: ''};
const jobNames = {
  offline: '연결 확인', idle: '대기', queued: '배정 대기', working: '작업 중',
  done: '완료', partial: '검토 필요', error: '오류', stale: '워커 응답 만료'
};
const board = document.getElementById('live-panel');


function installLiveDesk() {
  const typeIndex = AI_CHARACTER_TYPES.findIndex(type => type.id === 'qwen');
  const worker = createAgent(typeIndex);
  worker.x = 9.5;
  worker.y = 8.5;
  worker.chatText = '연결 확인';
  state.agents = [worker];
  focusLiveDesk();
  updateStats();
  connectLiveView();
}

function focusLiveDesk() {
  state.zoom = 1.65;
  const seat = gridToScreen(9.5, 9.5);
  state.camX += canvas.width / 2 - seat.x;
  state.camY += canvas.height / 2 - seat.y + 16;
}

function updateLiveAgent(dt) {
  state.animTime = (state.animTime || 0) + dt;
  const a = state.agents[0];
  if (!a) return;
  const working = latestJob.state === 'working';
  const target = working ? 9.5 : 8.5;
  const remaining = target - a.y;
  const step = Math.min(Math.abs(remaining), dt * 2.5);
  a.y += Math.sign(remaining) * step;
  a.walkPhase += step * 2 * Math.PI;
  a.workPhase += dt * 7;
  a.dir = working ? 1 : 3;
  a.seatKey = null;
  a.chatText = jobNames[latestJob.state];
  if (Math.abs(a.y - target) > 0.0001) {
    a.state = 'wander';
  } else if (working) {
    a.state = 'sitting';
    a.seatKey = keyOf(9, 9);
    a.task = '작업 중';
  } else {
    a.state = 'idle';
    a.task = jobNames[latestJob.state];
  }
  if (board.dataset.pose !== a.state) board.dataset.pose = a.state;
}
