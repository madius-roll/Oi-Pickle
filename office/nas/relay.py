"""Private-network NAS queue exercise. Enqueue, export and backup are local CLI operations."""
import argparse
import contextlib
import hmac
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


DATA = Path(os.environ.get("OFFICE_DATA", "nas-data"))
DB = DATA / "queue.sqlite3"
MODEL = "qwen3.5:4b"
LEASE_SECONDS = 600
MAX_ATTEMPTS = 3
PIXEL = Path(os.environ.get("OFFICE_PIXEL_FILE", "view/pixel.html"))


@contextlib.contextmanager
def database():
    DATA.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(DB, timeout=10)) as db:
        db.row_factory = sqlite3.Row
        with db:
            yield db


def initialize():
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id INTEGER PRIMARY KEY, request_key TEXT UNIQUE NOT NULL,
            prompt TEXT NOT NULL, state TEXT NOT NULL, attempt INTEGER NOT NULL DEFAULT 0,
            receipt TEXT, deadline INTEGER, answer TEXT, input_tokens INTEGER,
            output_tokens INTEGER, updated INTEGER NOT NULL)""")


def acquire():
    now = int(time.time())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""UPDATE jobs SET state='error', updated=?, receipt=NULL
            WHERE state='working' AND deadline<=? AND attempt>=?""", (now, now, MAX_ATTEMPTS))
        row = db.execute("""SELECT * FROM jobs WHERE state='queued' OR
            (state='working' AND deadline<=? AND attempt<?) ORDER BY id LIMIT 1""",
                         (now, MAX_ATTEMPTS)).fetchone()
        if row is None:
            return {}
        receipt = secrets.token_urlsafe(24)
        db.execute("""UPDATE jobs SET state='working', attempt=attempt+1, receipt=?,
            deadline=?,updated=? WHERE id=?""", (receipt, now+LEASE_SECONDS, now, row["id"]))
        return {"id": row["id"], "prompt": row["prompt"], "receipt": receipt, "model": MODEL}


def finish(data):
    job_id, receipt, state = data.get("id"), data.get("receipt"), data.get("state")
    if type(job_id) is not int or not isinstance(receipt, str) or not receipt.isascii() or state not in ("done", "partial", "error"):
        raise ValueError("invalid completion")
    answer = data.get("answer", "")
    counts = (data.get("input_tokens", 0), data.get("output_tokens", 0))
    if (not isinstance(answer, str) or len(answer)>20000 or
            any(type(n) is not int or n<0 for n in counts)):
        raise ValueError("invalid fields")
    now = int(time.time())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row or not hmac.compare_digest(row["receipt"] or "", receipt):
            return False
        if row["state"] != "working":
            return (row["state"], row["answer"], row["input_tokens"], row["output_tokens"]) == (state, answer, *counts)
        if row["deadline"] <= now:
            return False
        db.execute("""UPDATE jobs SET state=?, answer=?, input_tokens=?, output_tokens=?,
            updated=? WHERE id=?""", (state, answer, *counts, now, job_id))
        return True


def snapshot():
    with database() as db:
        # Prompts, answers, worker credentials and lease receipts stay out of the phone view.
        rows = db.execute("""SELECT id,state,attempt,updated,input_tokens,output_tokens,
            CASE WHEN state='working' AND deadline<=? THEN 1 ELSE 0 END AS stale
            FROM jobs WHERE id IN (SELECT id FROM jobs ORDER BY id DESC LIMIT 20)
            OR state='working'
            OR id=(SELECT MIN(id) FROM jobs WHERE state='queued')
            ORDER BY id DESC""", (int(time.time()),))
        return [dict(row) for row in rows]


MONITOR = """<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>사무실 작업 현황</title>
<style>body{font:16px system-ui;max-width:64rem;margin:2rem auto;padding:0 1rem}
li{padding:.65rem 0;border-bottom:1px solid #ccc}h1{font-size:1.4rem}</style>
<h1>Qwen 작업 현황</h1><!-- pixel-view --><p id="when">불러오는 중</p><ol id="list"></ol><script>
const label={queued:"대기",working:"작업 중",done:"완료",partial:"출력 제한 도달",error:"오류"};
async function refresh(){try{const response=await fetch("/status",{cache:"no-store"});
if(!response.ok)throw Error();const jobs=await response.json();const list=document.querySelector("#list");
list.replaceChildren(...jobs.map(j=>{const li=document.createElement("li");
li.textContent="#"+j.id+" · "+(j.stale?"워커 응답 만료":label[j.state])+" · 시도 "+j.attempt+
  (j.output_tokens===null?"":" · 출력 "+j.output_tokens+" 토큰");return li;}));
document.querySelector("#when").textContent="마지막 확인 "+new Date().toLocaleTimeString()+
  (jobs.length?"":" · 등록된 작업 없음");}catch{document.querySelector("#when").textContent="연결 끊김";}}
refresh();setInterval(refresh,5000);</script></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "OfficeRelay"

    def send_bytes(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, obj):
        self.send_bytes(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/":
            link = '<p><a href="/office">픽셀 사무실 열기</a></p>' if PIXEL.is_file() else ""
            self.send_bytes(200, MONITOR.replace("<!-- pixel-view -->", link).encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/office" and PIXEL.is_file():
            self.send_bytes(200, PIXEL.read_bytes(), "text/html; charset=utf-8")
        elif path == "/status":
            self.send_json(200, snapshot())
        else:
            self.send_json(404, {})

    def do_POST(self):
        if self.path not in ("/worker/claim", "/worker/finish"):
            return self.send_json(404, {})
        auth = self.headers.get("Authorization", "")
        if not hmac.compare_digest(auth.encode(), self.server.worker_header):
            return self.send_json(403, {})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 150000 or self.headers.get_content_type() != "application/json":
                raise ValueError("invalid request")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("requires object")
            if self.path == "/worker/claim":
                return self.send_json(200, acquire())
            self.send_json(200 if finish(data) else 409, {})
        except (ValueError, UnicodeError):
            self.send_json(400, {})

    def log_request(self, code="-", size="-"):
        # Avoid per-poll logs and user data. Unexpected failures use stderr.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("serve")
    enqueue = sub.add_parser("enqueue")
    enqueue.add_argument("key", help="re-use the same key when retrying the same submission")
    enqueue.add_argument("prompt")
    export = sub.add_parser("export")
    export.add_argument("id", type=int)
    export.add_argument("file", type=Path)
    backup = sub.add_parser("backup")
    backup.add_argument("file", type=Path)
    args = parser.parse_args()
    initialize()
    if args.action == "serve":
        key_file = os.environ.get("OFFICE_WORKER_KEY_FILE")
        if not key_file:
            parser.error("set OFFICE_WORKER_KEY_FILE to the server-side worker secret file")
        token = Path(key_file).read_text(encoding="utf-8-sig").strip()
        if not token.isascii() or len(token)<32:
            parser.error("worker secret must be at least 32 ASCII characters")
        with ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("OFFICE_PORT", "8766"))), Handler) as server:
            server.worker_header = ("Bearer " + token).encode()
            server.serve_forever()
        return
    with database() as db:
        if args.action == "enqueue":
            if not args.prompt.strip() or len(args.prompt)>2400 or not 1<=len(args.key)<=96:
                parser.error("use a 1–96 character key and a nonempty prompt up to 2400 characters")
            db.execute("""INSERT INTO jobs(request_key,prompt,state,updated) VALUES(?,?,'queued',?)
                ON CONFLICT(request_key) DO NOTHING""", (args.key, args.prompt, int(time.time())))
            row = db.execute("SELECT id,prompt FROM jobs WHERE request_key=?", (args.key,)).fetchone()
            if row["prompt"] != args.prompt:
                parser.error("request key already used for different content")
            print(row["id"])
        elif args.action == "export":
            row = db.execute("SELECT state,answer FROM jobs WHERE id=?", (args.id,)).fetchone()
            if not row or row["state"] != "done":
                parser.error("export requires a completed job")
            with args.file.open("x", encoding="utf-8") as output:
                output.write(row["answer"])
        else:
            # Reserve the destination without overwriting an earlier copy.
            with args.file.open("xb"):
                pass
            with contextlib.closing(sqlite3.connect(args.file)) as dest:
                db.backup(dest)
                if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("backup integrity check failed")
            print("backup integrity_check: ok")


if __name__ == "__main__":
    main()
