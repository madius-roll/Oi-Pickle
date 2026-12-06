"""Run one local Qwen adapter. Only the relay URL and worker key come from the environment."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, ProxyHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


client = build_opener(ProxyHandler({}), NoRedirect())


def post(url, data, token=None, timeout=25):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, data=json.dumps(data).encode("utf-8"), headers=headers)
    with client.open(req, timeout=timeout) as response:
        return json.load(response)


def process(job):
    if job["model"] != "qwen3.5:4b":
        raise ValueError("unsupported model")
    body = {"model": job["model"], "prompt": job["prompt"], "think": False, "stream": False,
            "options": {"num_ctx": 4096, "num_predict": 512}}
    result = post("http://127.0.0.1:11434/api/generate", body, timeout=180)
    if not result.get("done") or not result.get("response", "").strip():
        raise ValueError("empty or incomplete result")
    return {"state": "done" if result.get("done_reason") == "stop" else "partial",
            "answer": result["response"], "input_tokens": result["prompt_eval_count"],
            "output_tokens": result["eval_count"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="claim at most one job and exit")
    args = parser.parse_args()
    base = os.environ.get("OFFICE_RELAY", "").rstrip("/")
    url = urlsplit(base)
    localhost = url.scheme == "http" and url.hostname in ("127.0.0.1", "localhost", "::1")
    if not base or (not localhost and url.scheme != "https") or url.username or url.password or url.path or url.query or url.fragment:
        parser.error("set OFFICE_RELAY to the private HTTPS origin, or to http://127.0.0.1:8766 for testing")
    token = Path(os.environ["OFFICE_WORKER_KEY_FILE"]).read_text(encoding="utf-8-sig").strip()
    while True:
        try:
            job = post(base+"/worker/claim", {}, token)
        except (URLError, OSError, ValueError) as exc:
            if isinstance(exc, HTTPError) and exc.code in (401, 403):
                parser.exit(1, "Worker credentials rejected. Check the paired key files.\n")
            if args.once:
                parser.exit(1, "Unable to contact the private relay.\n")
            time.sleep(15)
            continue
        if job:
            try:
                result = process(job)
            except (URLError, OSError, KeyError, ValueError):
                result = {"state": "error"}  # Do not leak exception text or the prompt.
            result.update(id=job["id"], receipt=job["receipt"])
            accepted = False
            for delay in (0, 2, 8):
                time.sleep(delay)
                try:
                    post(base+"/worker/finish", result, token)
                    accepted = True
                    break
                except HTTPError as exc:
                    if exc.code in (400, 401, 403, 409):
                        break
                except (OSError, ValueError):
                    pass
            print("job", job["id"], result["state"] if accepted else "report not accepted", flush=True)
            if args.once and (not accepted or result["state"] != "done"):
                parser.exit(1)
        if args.once:
            return
        if not job:
            time.sleep(5)


if __name__ == "__main__":
    main()
