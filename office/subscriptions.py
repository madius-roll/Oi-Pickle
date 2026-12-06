"""Optional text-only adapters for the operator's official subscription CLIs."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


class SubscriptionUnavailable(Exception):
    """A subscription-only job needs manual handoff."""


def enabled_adapters():
    return set(os.environ.get("OFFICE_SUBSCRIPTIONS", "").lower().split(",")) & {"gpt", "claude"}


def executable(agent):
    name = "codex" if agent == "gpt" else "claude"
    if os.name != "nt":
        return shutil.which(name)
    direct = shutil.which(name + ".exe")
    if direct or agent == "gpt":
        return direct
    shim = shutil.which("claude.cmd")
    path = Path(shim).parent / "node_modules/@anthropic-ai/claude-code/bin/claude.exe" if shim else None
    return str(path) if path and path.is_file() else None


_FOLDERS = {}


def session_directory(session_id):
    """Find the folder a Claude Code conversation was started in (needed to continue it)."""
    if session_id in _FOLDERS:
        return _FOLDERS[session_id]
    for path in (Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"):
        try:
            with path.open(encoding="utf-8", errors="replace") as lines:
                for _, line in zip(range(80), lines):
                    folder = json.loads(line).get("cwd")
                    if folder and Path(folder).is_dir():
                        _FOLDERS[session_id] = folder
                        return folder
        except (OSError, ValueError, AttributeError):
            continue
    return None


def run_cli(binary, args, directory, env, prompt=None, timeout=12):
    try:
        return subprocess.run(
            [binary, *args], input=prompt or "", capture_output=True,
            encoding="utf-8", errors="replace", cwd=directory, env=env,
            timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SubscriptionUnavailable("공식 CLI 연결 또는 실행 시간이 초과되었습니다.") from error


def subscription_result(agent, instruction, resume=""):
    binary = executable(agent)
    if not binary:
        raise SubscriptionUnavailable("공식 CLI를 찾지 못했습니다.")
    # Use the official login store and remove environment overrides for commercial/API routes.
    env = {
        key: value for key, value in os.environ.items()
        if not key.upper().startswith(("OPENAI_", "ANTHROPIC_", "CLAUDE_", "CODEX_"))
    }
    prompt = "사무실의 텍스트 작성 업무입니다. 도구를 호출하지 말고 한국어 텍스트로 답하세요.\n\n" + instruction
    # 이어서 쓸 Claude Code 대화 ID가 있으면 그 대화가 시작된 폴더에서 이어 실행한다(링크는 앱 인계 카드가 연다).
    resumed = resume if agent == "claude" and resume and not resume.startswith("https://") else ""
    folder = session_directory(resumed) if resumed else None
    if resumed and not folder:
        raise SubscriptionUnavailable("이어쓸 Claude 대화를 이 PC에서 찾지 못했습니다.")
    with TemporaryDirectory(prefix="oi-pickle-cli-") as scratch:
        directory = folder or scratch
        if agent == "gpt":
            status = run_cli(binary, ["login", "status"], directory, env)
            logged_in = "logged in using chatgpt" in (status.stdout + status.stderr).lower()
            args = [
                "-a", "never", "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--json", "-c", 'web_search="disabled"',
                "--disable", "shell_tool", "--disable", "unified_exec", "--disable", "apps",
                "--disable", "plugins", "--disable", "multi_agent", "--disable", "multi_agent_v2", "-",
            ]
        else:
            status = run_cli(binary, ["auth", "status"], directory, env)
            try:
                account = json.loads(status.stdout)
                logged_in = (
                    account.get("loggedIn") is True and account.get("apiProvider") == "firstParty"
                    and account.get("authMethod") == "claude.ai"
                    and account.get("subscriptionType") in {"pro", "max", "ultra"}
                )
            except (TypeError, ValueError, AttributeError):
                logged_in = False
            args = [
                "-p", "--safe-mode", "--strict-mcp-config", "--tools", "",
                "--permission-mode", "dontAsk", "--output-format", "json",
                *(["--resume", resumed] if resumed else ["--no-session-persistence"]),
            ]
        if status.returncode or not logged_in:
            raise SubscriptionUnavailable("지원하는 개인 구독 로그인을 확인하지 못했습니다.")
        result = run_cli(binary, args, directory, env, prompt, timeout=240)
        if result.returncode:
            raise SubscriptionUnavailable("공식 CLI가 응답을 완료하지 못했습니다. 로그인과 구독 한도를 확인하세요.")
        try:
            if agent == "gpt":
                answer = ""
                completed = False
                for line in result.stdout.splitlines():
                    event = json.loads(line)
                    if event["type"] in {"turn.failed", "error"}:
                        raise ValueError("CLI failure")
                    if event["type"] == "turn.completed":
                        completed = True
                    if event["type"] == "item.completed" and event["item"]["type"] == "agent_message":
                        answer = event["item"]["text"]
                if not completed:
                    raise ValueError("missing completion")
            else:
                reply = json.loads(result.stdout)
                if reply.get("is_error") or reply.get("subtype") != "success":
                    raise ValueError("Claude CLI failure")
                answer = reply["result"]
            answer = answer.strip()
            if not answer:
                raise ValueError("empty answer")
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise SubscriptionUnavailable("공식 CLI의 완료 응답을 확인하지 못했습니다.") from error
        return answer[:12000]
