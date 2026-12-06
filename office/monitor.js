function connectLiveView() {
  const status = document.getElementById('job-state');
  const meta = document.getElementById('job-meta');
  const usage = document.getElementById('job-tokens');
  let lastSuccess = '';
  async function refresh() {
    const timeout = new AbortController();
    const timer = setTimeout(() => timeout.abort(), 5000);
    try {
      const reply = await fetch('/status', {cache: 'no-store', signal: timeout.signal});
      if (!reply.ok) throw Error('status');
      const rows = await reply.json();
      if (!Array.isArray(rows)) throw Error('schema');
      const row = rows.find(r => r.state === 'working' && !r.stale)
        || rows.find(r => r.state === 'working')
        || rows.filter(r => r.state === 'queued').sort((a, b) => a.id - b.id)[0]
        || rows.slice().sort((a, b) => b.updated - a.updated || b.id - a.id)[0];
      const value = row ? (row.stale ? 'stale' : row.state) : 'idle';
      if (!Object.hasOwn(jobNames, value)) throw Error('schema');
      latestJob = {state: value};
      board.dataset.state = value;
      status.textContent = jobNames[value] + (row ? ' · #' + row.id : '');
      lastSuccess = new Date().toLocaleTimeString();
      meta.textContent = '최근 확인 ' + lastSuccess + (row ? ' · 시도 ' + row.attempt : '');
      usage.textContent = row && row.output_tokens != null ?
        '로컬 입력 ' + row.input_tokens + ' · 출력 ' + row.output_tokens + ' 토큰' : '';
    } catch {
      latestJob = {state: 'offline'};
      board.dataset.state = 'offline';
      status.textContent = '연결 끊김 · 재확인 중';
      meta.textContent = lastSuccess ? '마지막 성공 ' + lastSuccess : '상태 서버에 연결할 수 없습니다.';
      usage.textContent = '';
    } finally {
      clearTimeout(timer);
      setTimeout(refresh, 5000);
    }
  }
  window.addEventListener('resize', () => {
    resizeCanvas();
    focusLiveDesk();
  });
  refresh();
}
