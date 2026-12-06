"""Oi-Pickle workroom with a local SQLite queue and Ollama generation."""
import argparse
import html
import json
import sqlite3
import threading
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from prepare import HERE, UPSTREAM, prepare, verify
from subscriptions import SubscriptionUnavailable, enabled_adapters, subscription_result

ADDRESS = ("127.0.0.1", 17861)
ORIGIN = "http://127.0.0.1:17861"
MODEL = "qwen3.5:4b"
OLLAMA = "http://127.0.0.1:11434/api/generate"
QUEUE_LIMIT = 20
STAFF = {"qwen": "Qwen", "gpt": "GPT", "claude": "Claude", "gemini": "Gemini", "pickle": "피클"}
HANDOFF = ("handoff_pending", "handoff_sent")


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


LOCAL = build_opener(ProxyHandler({}), LocalOnly())


def page(read_only=False):
    source = verify(UPSTREAM.read_bytes()).decode("utf-8")
    if read_only:
        panel = """<section id="live-panel" aria-label="읽기 전용 사무실">
        <div class="heading"><h1>사무실 현황</h1><span>읽기 전용 · Qwen3.5 4B</span></div>
        <p id="job-state" role="status">연결 확인 중</p><p id="job-meta"></p>
        <small id="job-tokens"></small><p><a href="/">작업 목록 열기</a></p></section>"""
        # Retain the renderer's required elements, remove the editor markup and input listeners.
        start = source.index("  <!-- Top Bar -->")
        end = source.index("  <script>\n", start)
        source = (source[:start] + '<span hidden id="stats-text"></span><main id="canvas-wrap">'
                  '<canvas id="office-canvas"></canvas></main>\n' + source[end:])
        start = source.index("    function setActiveTool(toolName)")
        end = source.index("    let lastTime = performance.now();", start)
        source = source[:start] + "    function setActiveTool() {}\n" + source[end:]
    else:
        panel = (HERE / "panel.html").read_text("utf-8")
    adapter = (HERE / ("monitor.js" if read_only else "live.js")).read_text("utf-8")
    changes = {
        '  <script src="https://cdn.tailwindcss.com/3.4.17"></script>': "",
        "    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');": "",
        "</head>": "<style>" + (HERE / "view.css").read_text("utf-8") + "</style></head>",
        "</main>": "</main>" + panel,
        "    let lastTime = performance.now();": (HERE / "avatar.js").read_text("utf-8") + "\n" + adapter + "\n    let lastTime = performance.now();",
        "      updateAgents(dt);": "      updateLiveAgent(dt);",
        "      const loaded = loadFromLocal();": "      const loaded = false;",
        "        syncAgentsCount(8);": "        installLiveDesk();",
        "      setActiveTool('desk');": "      setActiveTool('pan');",
    }
    for before, after in changes.items():
        if source.count(before) != 1:
            raise ValueError("원본 연결 위치가 변경되었습니다: " + before)
        source = source.replace(before, after)
    return source.encode("utf-8")


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def as_json(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


class Office:
    def __init__(self):
        self.changed = threading.Condition()
        self.revision = 0
        self.db = sqlite3.connect(UPSTREAM.parent / "office.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.subscriptions = enabled_adapters()
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS jobs(
                id INTEGER PRIMARY KEY, prompt TEXT NOT NULL, state TEXT NOT NULL,
                detail TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', model TEXT NOT NULL,
                input_tokens INTEGER, output_tokens INTEGER, updated TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events(
                number INTEGER PRIMARY KEY, job_id INTEGER NOT NULL, state TEXT NOT NULL, time TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS submissions(
                request_id TEXT PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id)
            );
        """)
        with self.db:
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}
            if "agent" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN agent TEXT NOT NULL DEFAULT 'qwen'")
            for row in self.db.execute("SELECT id FROM jobs WHERE state='working'").fetchall():
                self.finish(row["id"], "error", "실행 중 서버가 종료되었습니다. 원하면 새로 접수하세요.")

    def route(self, agent):
        if agent == "qwen":
            return "local"
        return "subscription" if agent in self.subscriptions else "manual"

    def record(self, job_id, state):
        self.db.execute("INSERT INTO events(job_id,state,time) VALUES(?,?,?)", (job_id, state, stamp()))

    def publish(self):
        self.revision += 1
        self.changed.notify_all()

    def submit(self, prompt, request_id, agent="qwen"):
        with self.changed, self.db:
            old = self.db.execute(
                "SELECT jobs.id, jobs.prompt, jobs.agent FROM submissions JOIN jobs ON jobs.id=submissions.job_id WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if old:
                if old["prompt"] != prompt or old["agent"] != agent:
                    raise ValueError("같은 접수 번호로 다른 업무를 등록할 수 없습니다.")
                return old["id"]
            manual = self.route(agent) == "manual"
            states = HANDOFF if manual else ("queued", "working")
            count = self.db.execute("SELECT COUNT(*) FROM jobs WHERE state IN (?,?)", states).fetchone()[0]
            if count >= QUEUE_LIMIT:
                return None
            state = "handoff_pending" if manual else "queued"
            detail = "앱에 지시를 전달해 주세요." if manual else "순서 대기"
            key = self.db.execute(
                "INSERT INTO jobs(prompt,state,detail,model,updated,agent) VALUES(?,?,?,?,?,?)",
                (prompt, state, detail, MODEL if agent == "qwen" else STAFF[agent], stamp(), agent)
            ).lastrowid
            self.db.execute("INSERT INTO submissions(request_id,job_id) VALUES(?,?)", (request_id, key))
            self.record(key, state)
            self.publish()
            return key

    def handoff(self, job_id, action, answer):
        with self.changed, self.db:
            job = self.db.execute("SELECT state,answer FROM jobs WHERE id=?", (job_id,)).fetchone()
            if not job:
                return False
            if action == "sent" and job["state"] == "handoff_sent":
                return True
            if action == "return" and job["state"] == "returned":
                return job["answer"] == answer
            if action == "sent" and job["state"] == "handoff_pending":
                self.finish(job_id, "handoff_sent", "운영자가 앱 전달을 확인했습니다.")
            elif action == "return" and job["state"] == "handoff_sent":
                self.finish(job_id, "returned", "운영자가 회신을 등록했습니다.", answer)
            else:
                return False
            self.publish()
            return True

    def finish(self, job_id, state, detail, answer="", inputs=None, outputs=None):
        self.db.execute(
            "UPDATE jobs SET state=?, detail=?, answer=?, input_tokens=?, output_tokens=?, updated=? WHERE id=?",
            (state, detail, answer, inputs, outputs, stamp(), job_id)
        )
        self.record(job_id, state)

    def snapshot(self):
        active = self.db.execute("""
            SELECT id,state,detail,agent FROM jobs WHERE state IN ('working','queued')
            ORDER BY CASE state WHEN 'working' THEN 0 ELSE 1 END, id LIMIT 1
        """).fetchone()
        last = self.db.execute("""
            SELECT id,state,detail,answer,input_tokens,output_tokens,agent
            FROM jobs WHERE state IN ('done','partial','error','returned')
            ORDER BY (SELECT MAX(number) FROM events WHERE job_id=jobs.id) DESC LIMIT 1
        """).fetchone()
        count = self.db.execute("SELECT COUNT(*) FROM jobs WHERE state='queued'").fetchone()[0]
        current = active or last
        staff = {}
        for agent, name in STAFF.items():
            job = self.db.execute("""
                SELECT id,state FROM jobs WHERE agent=?
                ORDER BY CASE state
                    WHEN 'working' THEN 0 WHEN 'queued' THEN 1
                    WHEN 'handoff_sent' THEN 2 WHEN 'handoff_pending' THEN 2 ELSE 3
                END, id DESC LIMIT 1
            """, (agent,)).fetchone()
            staff[agent] = {"name": name, "route": self.route(agent),
                            "state": job["state"] if job else "idle", "id": job["id"] if job else None}
        handoffs = self.db.execute("""
            SELECT id,agent,state,prompt,detail FROM jobs
            WHERE state IN ('handoff_pending','handoff_sent') ORDER BY id
        """).fetchall()
        return {
            "id": current["id"] if current else None,
            "state": current["state"] if current else "idle",
            "detail": current["detail"] if current else "업무를 입력하세요",
            "queued": count,
            "last_result": dict(last) if last else None,
            "staff": staff,
            "handoffs": [dict(job) for job in handoffs],
        }

    def history(self):
        with self.changed:
            rows = self.db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 20").fetchall()
        items = []
        for row in rows:
            fields = [STAFF[row["agent"]], row["updated"], row["state"], row["detail"], row["prompt"], row["answer"]]
            items.append(f"<h2>#{row['id']}</h2><pre>" + html.escape("\n".join(fields)) + "</pre>")
        return ("<!doctype html><html lang='ko'><meta charset='utf-8'><title>작업 기록</title>"
                "<style>body{font:16px/1.6 system-ui;max-width:70ch;margin:2em auto;padding:1em}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}</style>"
                "<h1>최근 작업 20건</h1><p>시각은 UTC 기준입니다.</p>" + ("".join(items) or "아직 작업이 없습니다.") + "</html>").encode()

    def work(self):
        while True:
            with self.changed:
                row = self.changed.wait_for(lambda: self.db.execute(
                    "SELECT id,prompt,agent FROM jobs WHERE state='queued' ORDER BY id LIMIT 1").fetchone())
                route = self.route(row["agent"])
                with self.db:
                    state = "handoff_pending" if route == "manual" else "working"
                    detail = {"local": "로컬 모델 요청 중", "subscription": "공식 CLI 실행 중",
                              "manual": "구독 실행이 꺼져 있어 앱 인계를 기다립니다."}[route]
                    self.finish(row["id"], state, detail)
                self.publish()
            if route == "manual":
                continue
            if route == "subscription":
                try:
                    values = ("done", "공식 CLI 응답 저장", subscription_result(row["agent"], row["prompt"]))
                except SubscriptionUnavailable as error:
                    values = ("handoff_pending", str(error))
            else:
                values = self.local_result(row["prompt"])
            with self.changed, self.db:
                self.finish(row["id"], *values)
                self.publish()

    def local_result(self, prompt):
        try:
            payload = {"model": MODEL, "prompt": prompt, "stream": False, "think": False,
                       "options": {"num_ctx": 4096, "num_predict": 384}}
            request = Request(OLLAMA, data=as_json(payload), headers={"Content-Type": "application/json"})
            with LOCAL.open(request, timeout=240) as reply:
                result = json.load(reply)
            answer = result.get("response", "").strip()
            if not answer or not result.get("done"):
                raise ValueError("빈 응답 또는 미완료")
            partial = result.get("done_reason") == "length"
            return ("partial" if partial else "done", "출력 상한 도달" if partial else "결과 저장",
                    answer, result.get("prompt_eval_count"), result.get("eval_count"))
        except HTTPError as error:
            return ("error", f"Ollama HTTP {error.code} · ollama list에서 모델과 버전을 확인하세요.")
        except (OSError, URLError, ValueError, KeyError, AttributeError) as error:
            return ("error", f"Ollama 응답 확인 필요 ({type(error).__name__}) · 서비스와 모델을 확인하세요.")


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = False


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *_):
        pass

    def allowed_host(self):
        return self.headers.get("Host") == ORIGIN.removeprefix("http://")

    def reply(self, code, body, content_type="application/json; charset=utf-8"):
        payload = body if isinstance(body, bytes) else as_json(body)
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self.allowed_host():
            return self.reply(403, {"detail": "지정한 로컬 주소를 사용하세요."})
        if self.path == "/":
            return self.reply(200, self.server.frontend, "text/html; charset=utf-8")
        if self.path == "/health":
            return self.reply(200, {"app": "oi-pickle-office", "model": MODEL})
        if self.path == "/history":
            return self.reply(200, self.server.office.history(), "text/html; charset=utf-8")
        if self.path != "/events":
            return self.reply(404, {"detail": "경로 없음"})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        office = self.server.office
        revision = -1
        try:
            while True:
                with office.changed:
                    updated = office.changed.wait_for(lambda: office.revision != revision, timeout=15)
                    revision = office.revision
                    data = b"data: " + as_json(office.snapshot()) + b"\n\n" if updated else b": ping\n\n"
                self.wfile.write(data)
                self.wfile.flush()
        except OSError:
            return

    def do_POST(self):
        if not (self.allowed_host() and self.headers.get("Origin") == ORIGIN and self.headers.get("X-Office-Request") == "1"):
            return self.reply(403, {"detail": "사무실 화면에서 접수하세요."})
        if self.path not in {"/jobs", "/handoff"}:
            return self.reply(404, {"detail": "경로 없음"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            maximum = 64000 if self.path == "/handoff" else 8192
            if not 0 < size <= maximum or self.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if self.path == "/handoff":
                job_id, action = data["id"], data["action"]
                answer = data.get("answer", "").strip()
                if (type(job_id) is not int or not 0 < job_id < 2**63 or action not in {"sent", "return"}
                        or len(answer) > 12000 or (action == "return" and not answer)):
                    raise ValueError()
                if not self.server.office.handoff(job_id, action, answer):
                    return self.reply(409, {"detail": "업무의 최신 인계 상태를 확인해 주세요."})
                return self.reply(200, {"id": job_id})
            prompt = data["prompt"].strip()
            request_id = str(uuid.UUID(data["request_id"]))
            agent = data.get("agent", "qwen")
            if not 0 < len(prompt) <= 1200 or agent not in STAFF:
                raise ValueError()
        except (TypeError, AttributeError, KeyError, ValueError):
            return self.reply(400, {"detail": "업무 길이(1~1,200자)와 접수 번호를 확인하세요."})
        try:
            key = self.server.office.submit(prompt, request_id, agent)
        except ValueError as error:
            return self.reply(409, {"detail": str(error)})
        if key is None:
            return self.reply(409, {"detail": f"대기열에 최대 {QUEUE_LIMIT}건이 있습니다. 일부가 끝난 뒤 다시 접수하세요."})
        return self.reply(202, {"id": key})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open", action="store_true", help="open the workroom in the default browser")
    parser.add_argument("--port", type=int, default=ADDRESS[1], help="local port (default: 17861)")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    ADDRESS = (ADDRESS[0], args.port)
    ORIGIN = f"http://{ADDRESS[0]}:{args.port}"
    prepare()
    frontend = page()
    with LocalServer(ADDRESS, Handler) as server:
        server.frontend = frontend
        server.office = Office()
        threading.Thread(target=server.office.work, daemon=True).start()
        print(f"브라우저에서 {ORIGIN} 을 여세요. 종료: Ctrl+C", flush=True)
        if args.open:
            webbrowser.open(ORIGIN)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
