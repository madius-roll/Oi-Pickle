"""Oi-Pickle workroom with a local SQLite queue and Ollama generation."""
import argparse
import html
import json
import re
import sqlite3
import threading
import uuid
import webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from prepare import HERE, UPSTREAM, prepare, verify
from subscriptions import SubscriptionUnavailable, enabled_adapters, session_directory, subscription_result

ADDRESS = ("127.0.0.1", 17861)
ORIGIN = "http://127.0.0.1:17861"
MODEL = "qwen3.5:4b"
OLLAMA = "http://127.0.0.1:11434/api/generate"
QUEUE_LIMIT = 20
STAFF = {"qwen": "Qwen", "gpt": "GPT", "claude": "Claude", "gemini": "Gemini", "pickle": "피클"}
HANDOFF = ("handoff_pending", "handoff_sent")
SESSION_LIMIT = 10
INSTRUCTION_LIMIT = 4000
UUID_TEXT = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
LINK_HOSTS = ("https://claude.ai/", "https://chatgpt.com/", "https://gemini.google.com/")
PICKLE_TAG = "[to.Oi-Pickle]"  # 피클은 이 말머리가 제목에 있는 메일을 보고 일을 이행한다
PICKLE_REPO = "https://github.com/madius-roll/Oi-Pickle"
PICKLE_RULE = (
    "\n\n[결과 전달 규칙]\n"
    f"- 결과물과 피드백은 반드시 GitHub 저장소 {PICKLE_REPO} 에 업로드(커밋)해서 전달해 주세요.\n"
    "- 이 저장소로 결과를 돌려줄 수 없는 일이면 수행하지 말고, 할 수 없다고만 답해 주세요."
)
EMAIL_TEXT = re.compile(r"^[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+$")
HIRE_WORDS = ("만들어", "뽑아", "채용", "추가해", "출근시", "고용", "생성해")
FIRE_WORDS = ("퇴근시", "해고", "내보내", "닫아", "없애")
# 관리자가 말에서 담당 AI를 고를 때 보는 낱말. 모델을 부르지 않는 규칙 판정이라 토큰이 들지 않는다.
AGENT_WORDS = {
    "qwen": ("qwen", "큐웬", "퀜"), "gpt": ("gpt", "지피티", "챗지피티", "chatgpt"),
    "claude": ("claude", "클로드"), "gemini": ("gemini", "제미나이", "제미니"), "pickle": ("피클", "pickle"),
}
ORDER_SQL = """CASE state WHEN 'working' THEN 0 WHEN 'queued' THEN 1
    WHEN 'handoff_sent' THEN 2 WHEN 'handoff_pending' THEN 2 ELSE 3 END"""
MANAGER_POSES = ("stand", "walk1", "walk2", "sit_idle", "sit_work", "sit_write")


def manager_pack():
    """Embed the owner's private manager sprite pack if present; otherwise the page draws a placeholder.

    The pack is produced by build_manager_pack.py into office/private/ (ignored by Git).
    Only four data:image frames per pose are accepted so a bad file cannot inject script.
    """
    path = HERE / "private" / "manager_pack.json"
    if not path.is_file():
        return ""
    pack = json.loads(path.read_text("utf-8"))
    for pose in MANAGER_POSES:
        frames = pack.get(pose)
        if (not isinstance(frames, list) or len(frames) != 4 or
                not all(isinstance(f, str) and f.startswith("data:image/webp;base64,") for f in frames)):
            raise ValueError("관리자 아바타 팩 형식이 다릅니다: " + pose)
    clean = {pose: pack[pose] for pose in MANAGER_POSES}
    return "    const MANAGER_PACK = " + json.dumps(clean, separators=(",", ":")) + ";\n"


def pickle_mail():
    """Where Pickle's instruction mails go. Kept in office/private/ (ignored by Git) so the address stays out of the repo."""
    path = HERE / "private" / "pickle_mail.txt"
    try:
        address = path.read_text("utf-8").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        return ""
    return address if EMAIL_TEXT.match(address) else ""


def clean_extras(data):
    """Validate the optional per-employee instruction file (MD) and the conversation to continue."""
    instructions = str(data.get("instructions", "")).replace("\r\n", "\n").strip()
    resume = str(data.get("resume", "")).strip()
    if len(instructions) > INSTRUCTION_LIMIT:
        raise ValueError()
    if resume and not UUID_TEXT.match(resume.lower()) and not resume.startswith(LINK_HOSTS):
        raise ValueError()
    return instructions, resume.lower() if UUID_TEXT.match(resume.lower()) else resume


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
    avatar = manager_pack() + (HERE / "avatar.js").read_text("utf-8")
    changes = {
        '  <script src="https://cdn.tailwindcss.com/3.4.17"></script>': "",
        "    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');": "",
        "</head>": "<style>" + (HERE / "view.css").read_text("utf-8") + "</style></head>",
        "</main>": "</main>" + panel,
        "    let lastTime = performance.now();": avatar + "\n" + adapter + "\n    let lastTime = performance.now();",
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
            CREATE TABLE IF NOT EXISTS sessions(
                id INTEGER PRIMARY KEY, agent TEXT NOT NULL, specialty TEXT NOT NULL,
                created TEXT NOT NULL, closed INTEGER NOT NULL DEFAULT 0,
                instructions TEXT NOT NULL DEFAULT '', resume TEXT NOT NULL DEFAULT ''
            );
        """)
        with self.db:
            columns = {row["name"] for row in self.db.execute("PRAGMA table_info(jobs)")}
            if "agent" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN agent TEXT NOT NULL DEFAULT 'qwen'")
            if "session_id" not in columns:
                self.db.execute("ALTER TABLE jobs ADD COLUMN session_id INTEGER")
            scols = {row["name"] for row in self.db.execute("PRAGMA table_info(sessions)")}
            for name in ("instructions", "resume"):
                if name not in scols:
                    self.db.execute(f"ALTER TABLE sessions ADD COLUMN {name} TEXT NOT NULL DEFAULT ''")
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

    def create_session(self, agent, specialty, instructions="", resume=""):
        """Open a per-AI session employee. Returns its id, or None when the office is full."""
        with self.changed, self.db:
            same = self.db.execute("SELECT id FROM sessions WHERE agent=? AND specialty=? AND closed=0",
                                   (agent, specialty)).fetchone()
            if same:
                return same["id"]
            if self.db.execute("SELECT COUNT(*) FROM sessions WHERE closed=0").fetchone()[0] >= SESSION_LIMIT:
                return None
            key = self.db.execute("INSERT INTO sessions(agent,specialty,created,instructions,resume) VALUES(?,?,?,?,?)",
                                  (agent, specialty, stamp(), instructions, resume)).lastrowid
            self.publish()
            return key

    def session_detail(self, session_id):
        with self.changed:
            row = self.db.execute("SELECT id,agent,specialty,instructions,resume FROM sessions WHERE id=? AND closed=0",
                                  (session_id,)).fetchone()
        return dict(row) if row else None

    def update_session(self, session_id, instructions, resume):
        with self.changed, self.db:
            done = self.db.execute("UPDATE sessions SET instructions=?, resume=? WHERE id=? AND closed=0",
                                   (instructions, resume, session_id)).rowcount
            if done:
                self.publish()
            return bool(done)

    def close_session(self, session_id):
        with self.changed, self.db:
            done = self.db.execute("UPDATE sessions SET closed=1 WHERE id=? AND closed=0", (session_id,)).rowcount
            if done:
                self.publish()
            return bool(done)

    def route_text(self, text):
        """Rule-based dispatch for the manager: session specialty first, then an AI name, else local Qwen."""
        lowered = text.lower()
        with self.changed:
            sessions = self.db.execute("SELECT id,agent,specialty FROM sessions WHERE closed=0").fetchall()
        named = [s for s in sessions if s["specialty"].lower() in lowered]
        if named:
            # 전문분야가 가장 길게 일치하는 직원을 고른다. AI 이름도 함께 말했으면 그 직원을 먼저 본다.
            named.sort(key=lambda s: (not any(w in lowered for w in AGENT_WORDS[s["agent"]]), -len(s["specialty"]), s["id"]))
            pick = named[0]
            return pick["agent"], pick["id"], f"{STAFF[pick['agent']]} · {pick['specialty']} 직원"
        for agent, words in AGENT_WORDS.items():
            if any(word in lowered for word in words):
                return agent, None, STAFF[agent]
        return "qwen", None, "Qwen"

    def staffing(self, text):
        """Hire or dismiss session employees from a sentence. Rule-based, no model call.

        "블로그 담당 클로드 만들어 줘" -> Claude · 블로그.  "블로그 직원 퇴근시켜줘" -> closes it.
        Returns a reply dict, or None when the sentence is an ordinary job.
        """
        lowered = text.lower()
        if len(text) > 120 or "직원" not in text and "담당" not in text and "전문" not in text:
            return None
        hire = any(word in text for word in HIRE_WORDS)
        fire = any(word in text for word in FIRE_WORDS)
        if hire == fire:
            return None
        agent = next((a for a, words in AGENT_WORDS.items() if any(w in lowered for w in words)), None)
        if fire:
            with self.changed:
                open_ = self.db.execute("SELECT id,agent,specialty FROM sessions WHERE closed=0").fetchall()
            hits = [s for s in open_ if s["specialty"].lower() in lowered and (agent in (None, s["agent"]))]
            if not hits:
                return {"action": "none", "reply": "퇴근시킬 직원을 못 찾았어요. 전문분야 이름을 함께 말해 주세요."}
            pick = max(hits, key=lambda s: len(s["specialty"]))
            self.close_session(pick["id"])
            return {"action": "fired", "agent": pick["agent"], "session_id": pick["id"],
                    "reply": f"{STAFF[pick['agent']]} · {pick['specialty']} 직원을 퇴근시켰어요."}
        cleaned = lowered
        for words in AGENT_WORDS.values():
            for word in words:
                cleaned = cleaned.replace(word, " ")
        cleaned = re.sub(r"(?:만들어|뽑아|채용|추가해|출근시|고용|생성해)\S*|줘|주세요|하나|한\s?명|새로|좀|직원을|직원이", " ", cleaned)
        found = re.search(r"([0-9a-z가-힣·]{1,12})\s*(?:담당|전문|전담|분야)", cleaned)
        if not found:
            found = re.search(r"직원\s*[:：]?\s*([0-9a-z가-힣·]{1,12})", cleaned)
        if not found:
            return {"action": "none", "reply": "직원을 만들려면 전문분야를 함께 말해 주세요. 예: 블로그 담당 클로드 만들어 줘"}
        specialty = found.group(1)
        agent = agent or "qwen"
        created = self.create_session(agent, specialty)
        if created is None:
            return {"action": "none", "reply": f"세션 직원은 최대 {SESSION_LIMIT}명이에요. 한 명을 퇴근시킨 뒤 만들어요."}
        return {"action": "hired", "agent": agent, "session_id": created,
                "reply": f"{STAFF[agent]} · {specialty} 직원이 출근했어요."}

    def manager(self, text, request_id):
        """Route a message typed to the central manager. The reply is a template, not a model call."""
        with self.changed:
            old = self.db.execute(
                "SELECT jobs.id, jobs.agent, jobs.session_id, sessions.specialty FROM submissions "
                "JOIN jobs ON jobs.id=submissions.job_id LEFT JOIN sessions ON sessions.id=jobs.session_id "
                "WHERE request_id=?", (request_id,)).fetchone()
        if old:
            agent, session_id, key = old["agent"], old["session_id"], old["id"]
            label = STAFF[agent] + (f" · {old['specialty']} 직원" if old["specialty"] else "")
        else:
            handled = self.staffing(text)
            if handled:
                return handled
            agent, session_id, label = self.route_text(text)
            key = self.submit(text, request_id, agent, session_id)
            if key is None:
                return None
        note = " 앱 인계 카드에서 전달을 확인해 주세요." if self.route(agent) == "manual" else ""
        return {"id": key, "agent": agent, "session_id": session_id,
                "reply": f"{label}에게 맡겼어요 (#{key}).{note}"}

    def submit(self, prompt, request_id, agent="qwen", session_id=None):
        with self.changed, self.db:
            old = self.db.execute(
                "SELECT jobs.id, jobs.prompt, jobs.agent, jobs.session_id FROM submissions JOIN jobs ON jobs.id=submissions.job_id WHERE request_id=?",
                (request_id,),
            ).fetchone()
            if old:
                if (prompt not in old["prompt"] or old["agent"] != agent or old["session_id"] != session_id):
                    raise ValueError("같은 접수 번호로 다른 업무를 등록할 수 없습니다.")
                return old["id"]
            if session_id is not None:
                owner = self.db.execute("SELECT agent,instructions FROM sessions WHERE id=? AND closed=0",
                                        (session_id,)).fetchone()
                if not owner or owner["agent"] != agent:
                    raise ValueError("닫혔거나 없는 세션 직원입니다. 목록을 새로 확인하세요.")
                if owner["instructions"]:
                    # 직원의 업무 지시서(MD)를 이번 업무 앞에 붙여서 보낸다.
                    prompt = f"[업무 지시서]\n{owner['instructions']}\n\n[이번 업무]\n{prompt}"
            if agent == "pickle":
                # 피클은 GitHub 저장소로 결과·피드백을 돌려줄 수 있는 일만 한다.
                prompt += PICKLE_RULE
            manual = self.route(agent) == "manual"
            states = HANDOFF if manual else ("queued", "working")
            count = self.db.execute("SELECT COUNT(*) FROM jobs WHERE state IN (?,?)", states).fetchone()[0]
            if count >= QUEUE_LIMIT:
                return None
            state = "handoff_pending" if manual else "queued"
            detail = ("피클에게 메일로 지시를 전달해 주세요." if agent == "pickle" else "앱에 지시를 전달해 주세요.") if manual else "순서 대기"
            key = self.db.execute(
                "INSERT INTO jobs(prompt,state,detail,model,updated,agent,session_id) VALUES(?,?,?,?,?,?,?)",
                (prompt, state, detail, MODEL if agent == "qwen" else STAFF[agent], stamp(), agent, session_id)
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
                SELECT id,state FROM jobs WHERE agent=? AND session_id IS NULL
                ORDER BY CASE state
                    WHEN 'working' THEN 0 WHEN 'queued' THEN 1
                    WHEN 'handoff_sent' THEN 2 WHEN 'handoff_pending' THEN 2 ELSE 3
                END, id DESC LIMIT 1
            """, (agent,)).fetchone()  # 세션 직원의 일은 그 직원의 상태로만 보인다
            staff[agent] = {"name": name, "route": self.route(agent),
                            "state": job["state"] if job else "idle", "id": job["id"] if job else None}
        handoffs = self.db.execute("""
            SELECT jobs.id,jobs.agent,jobs.state,jobs.prompt,jobs.detail,sessions.specialty,
                   COALESCE(sessions.resume, '') AS resume
            FROM jobs LEFT JOIN sessions ON sessions.id=jobs.session_id
            WHERE jobs.state IN ('handoff_pending','handoff_sent') ORDER BY jobs.id
        """).fetchall()
        sessions = []
        for row in self.db.execute("SELECT id,agent,specialty,instructions,resume FROM sessions WHERE closed=0 ORDER BY id").fetchall():
            job = self.db.execute(f"SELECT id,state FROM jobs WHERE session_id=? ORDER BY {ORDER_SQL}, id DESC LIMIT 1",
                                  (row["id"],)).fetchone()
            sessions.append({"id": row["id"], "agent": row["agent"], "specialty": row["specialty"],
                             "has_md": bool(row["instructions"]),
                             "resume": "link" if row["resume"].startswith("https://") else ("cli" if row["resume"] else ""),
                             "state": job["state"] if job else "idle", "job": job["id"] if job else None})
        return {
            "id": current["id"] if current else None,
            "state": current["state"] if current else "idle",
            "detail": current["detail"] if current else "업무를 입력하세요",
            "queued": count,
            "last_result": dict(last) if last else None,
            "staff": staff,
            "sessions": sessions,
            "handoffs": [self.handoff_item(job) for job in handoffs],
        }

    @staticmethod
    def handoff_item(row):
        """Handoff card data. A conversation link opens in the app; a Claude Code session ID becomes a resume command."""
        item = dict(row)
        resume = item.pop("resume")
        item["link"] = resume if resume.startswith("https://") else ""
        item["resume_cmd"] = ""
        if item["agent"] == "pickle":
            task = item["prompt"].split(PICKLE_RULE)[0].split("[이번 업무]\n", 1)[-1]
            title = " ".join(task.split())[:50]
            item["mail_to"] = pickle_mail()
            item["mail_subject"] = f"{PICKLE_TAG} {title}"
        if item["agent"] == "claude" and UUID_TEXT.match(resume):
            folder = session_directory(resume)
            if folder:
                item["resume_cmd"] = f'cd "{folder}"; claude --resume {resume}'
        return item

    def history(self):
        with self.changed:
            rows = self.db.execute("""
                SELECT jobs.*, sessions.specialty FROM jobs LEFT JOIN sessions ON sessions.id=jobs.session_id
                ORDER BY jobs.id DESC LIMIT 20""").fetchall()
        items = []
        for row in rows:
            who = STAFF[row["agent"]] + (f" · {row['specialty']}" if row["specialty"] else "")
            fields = [who, row["updated"], row["state"], row["detail"], row["prompt"], row["answer"]]
            items.append(f"<h2>#{row['id']}</h2><pre>" + html.escape("\n".join(fields)) + "</pre>")
        return ("<!doctype html><html lang='ko'><meta charset='utf-8'><title>작업 기록</title>"
                "<style>body{font:16px/1.6 system-ui;max-width:70ch;margin:2em auto;padding:1em}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}</style>"
                "<h1>최근 작업 20건</h1><p>시각은 UTC 기준입니다.</p>" + ("".join(items) or "아직 작업이 없습니다.") + "</html>").encode()

    def work(self):
        while True:
            with self.changed:
                row = self.changed.wait_for(lambda: self.db.execute(
                    "SELECT jobs.id,jobs.prompt,jobs.agent,"
                    "(SELECT resume FROM sessions WHERE sessions.id=jobs.session_id) AS resume "
                    "FROM jobs WHERE state='queued' ORDER BY jobs.id LIMIT 1").fetchone())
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
                    values = ("done", "공식 CLI 응답 저장", subscription_result(row["agent"], row["prompt"], row["resume"]))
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
        if self.path.startswith("/session/"):
            tail = self.path.removeprefix("/session/")
            detail = self.server.office.session_detail(int(tail)) if tail.isdigit() else None
            return self.reply(200 if detail else 404, detail or {"detail": "없는 세션 직원입니다."})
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
        if self.path not in {"/jobs", "/handoff", "/sessions", "/sessions/close", "/sessions/update", "/manager"}:
            return self.reply(404, {"detail": "경로 없음"})
        office = self.server.office
        session_id = None
        try:
            size = int(self.headers.get("Content-Length", "0"))
            maximum = 64000 if self.path == "/handoff" else 20000 if self.path.startswith("/sessions") else 8192
            if not 0 < size <= maximum or self.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if self.path == "/sessions":
                agent = data["agent"]
                specialty = " ".join("".join(c for c in data["specialty"] if c.isprintable()).split())
                if agent not in STAFF or not 0 < len(specialty) <= 12:
                    raise ValueError()
                instructions, resume = clean_extras(data)
                created = office.create_session(agent, specialty, instructions, resume)
                if created is None:
                    return self.reply(409, {"detail": f"세션 직원은 최대 {SESSION_LIMIT}명입니다. 한 명을 닫은 뒤 만드세요."})
                return self.reply(201, {"id": created})
            if self.path == "/sessions/update":
                target = data["id"]
                instructions, resume = clean_extras(data)
                if type(target) is not int or not office.update_session(target, instructions, resume):
                    return self.reply(404, {"detail": "이미 닫혔거나 없는 세션 직원입니다."})
                return self.reply(200, {"id": target})
            if self.path == "/sessions/close":
                target = data["id"]
                if type(target) is not int or not office.close_session(target):
                    return self.reply(404, {"detail": "이미 닫혔거나 없는 세션 직원입니다."})
                return self.reply(200, {"id": target})
            if self.path == "/manager":
                text = data["text"].strip()
                request_id = str(uuid.UUID(data["request_id"]))
                if not 0 < len(text) <= 1200:
                    raise ValueError()
                try:
                    routed = office.manager(text, request_id)
                except ValueError as error:
                    return self.reply(409, {"detail": str(error)})
                if routed is None:
                    return self.reply(409, {"detail": f"대기열에 최대 {QUEUE_LIMIT}건이 있습니다. 일부가 끝난 뒤 다시 말씀하세요."})
                return self.reply(202, routed)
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
            session_id = data.get("session_id")
            if (not 0 < len(prompt) <= 1200 or agent not in STAFF
                    or (session_id is not None and type(session_id) is not int)):
                raise ValueError()
        except (TypeError, AttributeError, KeyError, ValueError):
            return self.reply(400, {"detail": "입력 형식을 확인하세요. 업무는 1~1,200자이고 접수 번호가 필요합니다."})
        try:
            key = office.submit(prompt, request_id, agent, session_id)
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
