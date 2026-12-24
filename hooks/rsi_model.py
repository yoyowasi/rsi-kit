"""채점 모델 한 번 호출(claude -p 또는 codex exec). 도구 없음, stdin 입력.
로그인 만료(AuthError)와 일시 오류(TransientError)를 구분한다."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

import rsi_common

CREATE_NO_WINDOW = 0x08000000


class AuthError(RuntimeError):
    """CLI 로그인이 풀림 — 진행분을 남기고 이번 실행을 멈춘다."""


class TransientError(RuntimeError):
    """시간 초과·사용량 한도·그 밖의 0 아닌 종료 — 다음 실행에서 다시."""


class ModelTimeout(TransientError):
    """시간 초과. 묶음이 너무 커서 답이 늦을 수 있으므로 판정은 묶음을 나눠 다시 보낸다."""


# 아래 두 정규식은 second-brain-kit hooks/brain_common.py 의 _AUTH_HEAD, _AUTH_ANY 를 그대로 복사했다.
# CLI 자체 오류는 답의 맨 앞에 나온다. 본문에 '401' 이 들어 있어도 로그인 실패로 보지 않게 앞만 본다.
_AUTH_HEAD = re.compile(r"(?i)\s*(?:failed to authenticate|oauth (?:session|token)|not logged in|invalid api key|"
                        r"please run /login|api error:?\s*401|authentication_error)")
_AUTH_ANY = re.compile(r"(?i)failed to authenticate|oauth session expired|not logged in|please run /login|"
                       r"invalid api key|invalid auth token|authentication_error|api error:?\s*401")


# 출처: second-brain-kit hooks/brain_common.py 의 _CODEX_AUTH (그대로 복사)
_CODEX_AUTH = re.compile(r"(?i)\blogged in\b|not logged|log ?in required|unauthori[sz]ed|\b401\b|authenticat")


def _prefix(var: str, default) -> list:
    """시험·특수 설치용으로 실행 명령을 바꾼다: 환경 변수가 JSON 배열이면 그 명령, 글자열이면 실행 파일."""
    raw = os.environ.get(var, "").strip()
    if raw.startswith("["):
        try:
            prefix = json.loads(raw)
        except ValueError:
            raise TransientError("%s JSON 해석 실패" % var)
        if not prefix or not all(isinstance(x, str) for x in prefix):
            raise TransientError("%s 가 비어 있거나 문자열 배열이 아님" % var)
        return prefix
    exe = raw or default()
    if not exe:
        raise TransientError("%s 실행 파일을 찾지 못함" % ("codex" if "CODEX" in var else "claude"))
    return [exe]


def _find_claude():
    """PATH, 없으면 ~/.local/bin(Claude Code 기본 설치 위치). 설치 질문(tools/setup.py _find_claude)과 같은 곳을 본다:
    설치는 통과했는데 판정 때 못 찾는 일이 없게."""
    found = rsi_common.which("claude")
    if found:
        return found
    for name in ("claude", "claude.exe"):
        local = Path.home() / ".local" / "bin" / name
        if local.is_file():
            return str(local)
    return None


def _exe_prefix():
    return _prefix("RSI_CLAUDE_EXE", _find_claude)


def _kill_tree(p):
    try:
        if os.name == "nt":
            taskkill = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "taskkill.exe")
            subprocess.run([taskkill, "/PID", str(p.pid), "/T", "/F"], capture_output=True, timeout=30,
                           creationflags=CREATE_NO_WINDOW)
        else:
            import signal
            os.killpg(os.getpgid(p.pid), signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        p.kill()
    except OSError:
        pass


def _run(cmd, prompt, timeout, env, cwd=None):
    """subprocess.run 의 timeout 은 손자 프로세스가 파이프를 쥐면 돌아오지 않는다(Windows 의 claude.cmd).
    감시 타이머가 프로세스 트리째 끝내고, 그 뒤에도 파이프가 남으면 포기한다."""
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env, cwd=cwd, **kw)
    expired = []

    def stop():
        expired.append(True)
        _kill_tree(p)

    watchdog = threading.Timer(timeout, stop)
    watchdog.daemon = True
    watchdog.start()
    try:
        out, err = p.communicate(prompt.encode("utf-8"), timeout=timeout + 2)
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        raise
    finally:
        watchdog.cancel()
    if expired:
        raise subprocess.TimeoutExpired(cmd, timeout)
    return p.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")


def ask_model(system: str, prompt: str, model: str = "haiku", timeout: int = 240, backend: str = "claude") -> str:
    if backend == "codex":
        return _ask_codex(system, prompt, model, timeout)
    cmd = _exe_prefix() + ["-p", "--model", model, "--setting-sources", "project", "--strict-mcp-config",
                           "--tools", "", "--no-session-persistence", "--safe-mode", "--output-format", "text",
                           "--system-prompt", system]
    env = dict(os.environ)
    env["RSI_KIT"] = "1"
    tmp = None
    try:
        # 빈 폴더에서 부른다: npm 의 claude.cmd 는 node 를 현재 폴더에서 먼저 찾아, 손으로 친 폴더의 파일이 실행될 수 있다
        tmp = tempfile.mkdtemp(prefix="rsi-")
        code, out, err = _run(cmd, prompt, timeout, env, cwd=tmp)
    except subprocess.TimeoutExpired:
        rsi_common.log("모델 호출 시간 초과(%d초)" % timeout)
        raise ModelTimeout("claude -p 시간 초과(%d초)" % timeout)
    except OSError as e:
        rsi_common.log("모델 실행 실패: %s" % e)
        raise TransientError("claude -p 실행 실패: %s" % e)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    out, err = out.strip(), err.strip()
    if (code == 0 and _AUTH_HEAD.match(out)) or (code != 0 and _AUTH_ANY.search("%s\n%s" % (out, err))):
        rsi_common.log("모델 로그인 오류: %s" % (out or err)[:200])
        raise AuthError((out or err)[:200])
    if code != 0:
        msg = (err or out)[:200]
        rsi_common.log("모델 호출 실패(exit %d): %s" % (code, msg))
        raise TransientError("claude -p 실패(exit %d): %s" % (code, msg))
    return out


def _ask_codex(system: str, prompt: str, model, timeout: int) -> str:
    """codex exec 한 번. 출처: second-brain-kit hooks/brain_common.py 의 _ask_codex (이 킷 로그·예외로).
    지시·본문은 stdin 으로(인자로 주면 Windows codex.cmd 를 거치며 깨진다), 답은 -o 파일에서 읽는다.
    사용자 config.toml(MCP 서버·다른 도구 hook·모델 제공자)과 execpolicy 규칙을 읽지 않는다. 로그인은 CODEX_HOME 의 것을
    그대로 쓴다(2026-12-01 실측: 종료 0, 5초, 호출 한 번에 약 1만 7천 토큰)."""
    if not model:
        raise TransientError("채점 도구가 codex 인데 채점 모델(judge_model)이 없음")
    prefix = _prefix("RSI_CODEX_EXE", rsi_common.codex_exe)
    env = dict(os.environ, RSI_KIT="1", BRAIN_JOURNAL="1")  # 이 킷과 세컨드 브레인 hook 이 채점 세션에서 다시 돌지 않게
    tmp = None
    try:
        tmp = tempfile.mkdtemp(prefix="rsi-")
        work = Path(tmp) / "work"
        work.mkdir()
        answer = Path(tmp) / "answer.txt"
        cmd = prefix + ["exec", "-m", str(model), "-s", "read-only", "--ephemeral", "--skip-git-repo-check",
                        "--ignore-user-config", "--ignore-rules", "-C", str(work), "-o", str(answer)]
        code, out, err = _run(cmd, system + "\n\n" + prompt, timeout, env, cwd=str(work))
        try:
            text = answer.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            text = ""
    except subprocess.TimeoutExpired:
        rsi_common.log("모델 호출 시간 초과(%d초)" % timeout)
        raise ModelTimeout("codex exec 시간 초과(%d초)" % timeout)
    except OSError as e:
        rsi_common.log("모델 실행 실패: %s" % e)
        raise TransientError("codex exec 실행 실패: %s" % e)
    finally:
        if tmp:  # 끝낸 프로세스가 파일을 잠시 쥐고 있어도 받은 답을 일시 오류로 바꾸지 않게 무시한다
            shutil.rmtree(tmp, ignore_errors=True)
    if code != 0:
        detail = ((err or "") + "\n" + (out or "")).strip()[-500:]
        if _CODEX_AUTH.search(detail):
            rsi_common.log("모델 로그인 오류: %s" % detail[:200])
            raise AuthError(detail[:200])
        rsi_common.log("모델 호출 실패(exit %d): %s" % (code, detail[:200]))
        raise TransientError("codex exec 실패(exit %d): %s" % (code, detail[:200]))
    if not text:
        raise TransientError("codex exec 가 빈 답을 줌")
    return text


def extract_json(answer: str) -> dict:
    """첫 '{' 부터 짝이 맞는 '}' 까지 json.loads. 문자열 안의 괄호는 세지 않는다."""
    start = answer.find("{")
    if start < 0:
        raise ValueError("JSON 객체가 없음")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(answer)):
        c = answer[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                obj = json.loads(answer[start:i + 1])
                if not isinstance(obj, dict):
                    raise ValueError("JSON 객체가 아님")
                return obj
    raise ValueError("짝이 맞는 '}' 가 없음")
