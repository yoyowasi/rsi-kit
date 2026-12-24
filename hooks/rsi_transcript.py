"""대화 기록(transcript)에서 사용자 말 발췌를 모아 저장한다."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import rsi_common

U_MAX = 1500
TAIL_MAX = 300
ARG_MAX = 200
SCRUB_SPAN = 4000  # 자르기 전에 가려 볼 길이. RSA 개인 키 하나(3.2KB)가 들어간다
NO_FOLDER = "폴더 없음"

# 출처: C:\dev\second-brain-kit\hooks\brain_common.py 의 _TAGS (그대로 복사)
_TAGS = re.compile(r"<(system-reminder|local-command-stdout|local-command-stderr|local-command-caveat|"
                   r"command-message|bash-stdout|bash-stderr)>.*?</\1>", re.S)
# 출처: 같은 파일의 ROUTINE (그대로 복사)
ROUTINE = re.compile(r"^\s*<scheduled-task\b|This is an automated run of a scheduled task|^자동 루틴\(", re.M)
# 출처: 같은 파일의 SKIP_PATH. 에이전트 scratchpad(임시 작업 폴더) 세션은 뺀다(저장 폴더 이름이나 cwd 에 있으면).
SKIP_PATH = re.compile(r"(?i)scratchpad")
# 앱·다른 세션이 사용자 줄에 끼워 넣는 알림 블록. 사람이 친 말이 아니다(지우고 남는 것이 없으면 사람 말이 아님).
_INJECTED = re.compile(r"<(side-sessions-event|artifact-view-context|ci-monitor-event|cross-session-message|"
                       r"task-notification)\b[^>]*>.*?</\1>", re.S)

_CMD_TOOLS = ("Bash", "PowerShell")
_FILE_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def _valid(text: str) -> str:
    """짝 없는 서로게이트(\\ud83d)는 UTF-8 로 쓸 수 없다. ? 로 바꾼다."""
    return text.encode("utf-8", "replace").decode("utf-8")


def _content(obj: dict):
    message = obj.get("message")
    return message.get("content") if isinstance(message, dict) else None


def _is_human_origin(obj: dict) -> bool:
    origin = obj.get("origin")
    return not origin or (isinstance(origin, dict) and origin.get("kind") in (None, "human"))


def _skipped(obj: dict) -> bool:
    return bool(obj.get("isMeta") or obj.get("isSidechain") or obj.get("isCompactSummary")
                or obj.get("isVisibleInTranscriptOnly"))


def _midturn(obj: dict):
    """작업 중에 사용자가 끼어들어 친 말(글 또는 블록 목록). 아니면 None.
    출처: second-brain-kit hooks/brain_common.py 의 _midturn (같은 조건). Claude Code 는 이 말을 user 줄이 아니라
    attachment(queued_command) 줄로만 남긴다. 작업 알림·다른 세션·앱 알림도 같은 꼴이라 출처가 사람으로 적힌 것만 본다."""
    a = obj.get("attachment") if obj.get("type") == "attachment" else None
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt" or a.get("isMeta"):
        return None
    origin = a.get("origin")
    return a.get("prompt") if isinstance(origin, dict) and origin.get("kind") == "human" else None


def _human_text(obj: dict) -> Optional[str]:
    """사람이 친 말(태그 제거). 사람 말이 아니면 None."""
    midturn = _midturn(obj)
    if (obj.get("type") != "user" and midturn is None) or _skipped(obj) or not _is_human_origin(obj):
        return None
    content = _content(obj) if midturn is None else midturn
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
            return None
        text = "\n".join(b["text"] for b in content
                         if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
    else:
        return None
    text = _INJECTED.sub("", _TAGS.sub("", _valid(text))).strip()
    return text or None


def _cut(text: str, limit: int, tail: bool = False) -> str:
    """앞(tail 이면 뒤) limit 자. 가린 다음에 자른다: 먼저 자르면 값 가운데에서 끊겨, 앞머리(sk-, 비밀번호는)가 사라진 조각이
    가림 규칙에 걸리지 않고 저장된다."""
    if tail:
        return rsi_common.scrub(text[-SCRUB_SPAN:])[-limit:]
    return rsi_common.scrub(text[:SCRUB_SPAN])[:limit]


def _assistant_parts(obj: dict) -> Tuple[List[str], List[dict]]:
    """assistant 줄의 (text 블록들, tool_use 도구들)."""
    if obj.get("type") != "assistant" or _skipped(obj):
        return [], []
    content = _content(obj)
    if not isinstance(content, list):
        return [], []
    texts, tools = [], []
    for b in content:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text" and isinstance(b.get("text"), str):
            texts.append(_valid(b["text"]))
        elif b.get("type") == "tool_use" and isinstance(b.get("name"), str):
            tools.append({"name": _valid(b["name"]), "arg": _tool_arg(b["name"], b.get("input"))})
    return texts, tools


def _tool_arg(name: str, inp) -> str:
    if not isinstance(inp, dict):
        return ""
    if name in _CMD_TOOLS:
        value = inp.get("command")
        return _cut(_valid(value), ARG_MAX) if isinstance(value, str) else ""
    if name in _FILE_TOOLS:
        value = inp.get("file_path") or inp.get("notebook_path")
        return _valid(value) if isinstance(value, str) else ""
    return ""


def _timestamp(obj: dict) -> Optional[Tuple[str, str]]:
    """(표시·날짜용 현지 ISO, id 용 UTC `YYYY-MM-DDTHH:MM:SS(.ffffff)Z`). 시각이 없거나 깨졌으면 None."""
    try:
        parsed = datetime.fromisoformat(obj["timestamp"].replace("Z", "+00:00"))
        utc = parsed.astimezone(timezone.utc)
        key = utc.strftime("%Y-%m-%dT%H:%M:%S") + (".%06d" % utc.microsecond if utc.microsecond else "") + "Z"
        return parsed.astimezone().replace(microsecond=0).isoformat(), key
    except (KeyError, ValueError, AttributeError, TypeError, OverflowError, OSError):
        return None


def _sha8(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", text)


def _pick_cwd(seen: List[str], stored: str) -> Optional[str]:
    """저장 폴더 이름(slug)과 맞는 cwd, 없으면 처음 나온 Windows 형식, 없으면 처음 것."""
    return (next((c for c in seen if _slug(c) == stored), None)
            or next((c for c in seen if re.match(r"^[A-Za-z]:[\\/]", c)), None)
            or (seen[0] if seen else None))


def _project_name(cwd: Optional[str]) -> str:
    if not cwd:
        return NO_FOLDER
    parts = [p for p in re.split(r"[\\/]", cwd) if p]
    return parts[-1] if parts else NO_FOLDER


def _iter_lines(path: Path):
    """줄바꿈(LF)에서만 나눈다(splitlines 는 U+2028 등 JSON 안의 글자에서도 끊는다). 줄마다 서로게이트를 없앤다."""
    with open(path, encoding="utf-8", errors="replace", newline=chr(10)) as f:
        for line in f:
            yield _valid(line)


def _loads(line: str):
    try:
        return json.loads(line)
    except (ValueError, RecursionError):
        return None


def parse_transcript(path: Path) -> Tuple[List[dict], Optional[str]]:
    """(발췌들, cwd). 깨진 줄은 건너뛴다."""
    path = Path(path)
    session = path.stem
    objs, seen = [], []
    for line in _iter_lines(path):
        obj = _loads(line)
        if not isinstance(obj, dict):
            continue
        cwd = obj.get("cwd")
        if isinstance(cwd, str) and cwd:
            cwd = _valid(cwd)
            if cwd not in seen:
                seen.append(cwd)
        objs.append(obj)
    cwd = _pick_cwd(seen, path.parent.name)
    project = _project_name(cwd)

    def make(ex_id: str, ts: str, u: str, texts: List[str], tools: List[dict]) -> dict:
        return {"id": ex_id, "ts": ts, "project": project,
                "session": session, "u": _cut(u, U_MAX), "a_tail": _cut("".join(texts), TAIL_MAX, tail=True), "tools": tools}

    # id 는 세션과 시간대에 기대지 않는다(원래 UTC 시각 + 내용 해시). 재개·포크한 세션 파일이 같은 사람 말을
    # 다시 담아도 id 가 같아 store_excerpts 가 하나만 남긴다(같은 교정이 세션 둘로 세어지지 않게).
    excerpts: List[dict] = []
    texts: List[str] = []
    tools: List[dict] = []
    last: Optional[Tuple[str, str]] = None
    for obj in objs:
        ts = _timestamp(obj)
        human = _human_text(obj)
        if human is not None:
            if ts is None:
                continue
            excerpts.append(make("%s:%s" % (ts[1], _sha8(human)), ts[0], human, texts, tools))
            texts, tools = [], []
            last = ts
            continue
        new_texts, new_tools = _assistant_parts(obj)
        texts.extend(new_texts)
        tools.extend(new_tools)
        if new_tools and ts:
            last = ts
    if tools and last:
        digest = _sha8("|".join("%s:%s" % (t["name"], t["arg"]) for t in tools))
        excerpts.append(make("%s:end:%s" % (last[1], digest), last[0], "", texts, tools))
    for e in excerpts:
        e["agent"] = "claude"
    return excerpts, cwd


# ---------------------------------------------------------------- Codex 대화(rollout)

# 출처: second-brain-kit hooks/brain_common.py 의 CODEX_CONTEXT_TAGS·_CODEX_BLOCK·_CODEX_WHOLE·_CODEX_AGENTS·_CODEX_IMAGE·
# _CODEX_OPEN·_CODEX_REQUEST·codex_user_text (그대로 복사). Codex 가 사람 말 자리에 끼워 넣는 맥락을 뺀다.
CODEX_CONTEXT_TAGS = (
    "environment_context", "user_instructions", "permissions",
    "in-app-browser-context", "external_codex_apps_open_page",
    "codex_internal_context", "skill", "heartbeat", "turn_aborted", "guardian_tool_descriptions",
    "user_shell_command", "subagent_notification", "user_action",
)
_CODEX_TAGS = "|".join(map(re.escape, CODEX_CONTEXT_TAGS))
_CODEX_BLOCK = re.compile(r"\s*<(%s)(?:\s[^>]*)?>.*?</\1(?:\s[^>]*)?>\s*" % _CODEX_TAGS, re.S)
_CODEX_WHOLE = re.compile(r"\A\s*<([a-z][a-z0-9]*(?:_[a-z0-9]+)+)(?:\s[^>]*)?>.*</\1>\s*\Z", re.S)
_CODEX_AGENTS = re.compile(r"\A\s*# AGENTS\.md instructions[^\n]*\n\s*<INSTRUCTIONS>.*?</INSTRUCTIONS>\s*", re.S)
_CODEX_IMAGE = re.compile(r"<image name=\[[^\]\n]*#\d+\][^>]*>|\A\s*</image>\s*\Z")
_CODEX_OPEN = re.compile(r"# AGENTS\.md instructions|<(?:%s)(?=[\s>])" % _CODEX_TAGS)
_CODEX_REQUEST = re.compile(r"^## My request(?: for Codex)?:[ \t]*$", re.M)


def codex_user_text(text: str) -> str:
    if _CODEX_WHOLE.match(text):
        return ""
    text = _CODEX_AGENTS.sub("", text)
    text = _CODEX_BLOCK.sub("\n", text)
    text = _CODEX_REQUEST.split(text)[-1]
    text = _CODEX_IMAGE.sub("", text).strip()
    if _CODEX_OPEN.match(text):
        return ""
    return text


# 도구 이름을 v1(Claude) 이름에 맞춘다: 사람이 잠근 spec/rules.json 의 opportunity.tools 를 고치지 않고 쓰기 위해서다.
_CODEX_SHELL = ("shell", "exec_command", "local_shell", "container.exec")
_CODEX_EDIT = ("apply_patch",)
# 데스크톱 앱 코드 모드: custom_tool_call `exec` 의 JS 안에서 tools.<이름>(…) 으로 부른다(2026-12-01 이 PC 0.171 실측)
_JS_CALL = re.compile(r"\btools\.([A-Za-z_]\w*)\s*\(")
# cmd:"…"·cmd:'…'·cmd:`…`·cmd:String.raw`…`. cmd:변수 처럼 글자열이 아니면 실행하지 않고는 알 수 없어 빈 인자로 둔다
_JS_CMD = re.compile(r"""["']?(?:cmd|command)["']?\s*:\s*(String\.raw\s*)?(["'`])((?:\\.|(?!\2).)*)\2""", re.S)
# 패치에서 고치는 파일 경로. 실제 줄바꿈이 있는 글(function_call 인자를 JSON 으로 푼 것)과
# JS 글자열 리터럴 안(줄바꿈이 \n 이스케이프, Windows 경로의 \ 는 \\)을 따로 읽는다: C:\\x\\new 의 \n 에서 끊기지 않게.
_PATCH_LINE = re.compile(r"^\*\*\* (?:(?:Update|Add|Delete) File|Move to): (.+?)\s*$", re.M)
_PATCH_JS = re.compile(r"\*\*\* (?:(?:Update|Add|Delete) File|Move to): ((?:\\\\|\\(?!n)|[^\\\n\"'`])+)")


def _js_unescape(text: str) -> str:
    """JS 글자열 리터럴의 흔한 이스케이프만 푼다(정확한 해석이 아니라 경로·명령을 사람이 읽을 모양으로)."""
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), text)


def _patch_tools(patch: str, js: bool = False) -> List[dict]:
    """패치에서 고치는 파일마다 Edit 하나(나온 차례대로). 경로를 못 찾아도 편집 호출은 있었으므로 빈 Edit 하나."""
    if js:
        paths = [_js_unescape(m.group(1)).strip() for m in _PATCH_JS.finditer(patch)]
    else:
        paths = [m.group(1).strip() for m in _PATCH_LINE.finditer(patch)]
    return [{"name": "Edit", "arg": _valid(p)} for p in paths if p] or [{"name": "Edit", "arg": ""}]


def _shell_tool(command) -> dict:
    if isinstance(command, list):
        command = " ".join(str(c) for c in command)
    return {"name": "Bash", "arg": _cut(_valid(command), ARG_MAX) if isinstance(command, str) else ""}


def _string_spans(code: str) -> Dict[int, int]:
    """JS 글자열 리터럴('…'·"…"·`…`)의 {시작: 끝}. 이스케이프만 따진다(템플릿 ${} 안은 따로 보지 않는다)."""
    spans: Dict[int, int] = {}
    i, n = 0, len(code)
    while i < n:
        c = code[i]
        if c in "\"'`":
            j = i + 1
            while j < n and code[j] != c:
                j += 2 if code[j] == "\\" else 1
            spans[i] = min(j, n - 1)
            i = j + 1
        else:
            i += 1
    return spans


def _call_body(code: str, start: int, spans: Dict[int, int]) -> str:
    """tools.x( 바로 뒤부터 짝이 맞는 ) 앞까지(글자열 안의 괄호는 세지 않는다). 닫히지 않으면 끝까지."""
    depth, i = 1, start
    while i < len(code):
        if i in spans:
            i = spans[i] + 1
            continue
        if code[i] == "(":
            depth += 1
        elif code[i] == ")":
            depth -= 1
            if depth == 0:
                return code[start:i]
        i += 1
    return code[start:]


def _code_mode_tools(code: str) -> List[dict]:
    """코드 모드 JS 에서 tools.<이름>( 호출을 순서대로. JS 를 실행하지 않고 정규식으로만 읽는다.
    글자열 안의 "tools.x(" 는 호출이 아니고, 인자는 그 호출의 괄호 안에서만 찾는다: 못 읽는 호출은 기회를 덜 세는
    쪽으로만 틀리고 없는 호출·남의 인자를 만들지 않는다(최종 검토 지적 반영)."""
    tools: List[dict] = []
    spans = _string_spans(code)
    inside = [(s, e) for s, e in spans.items()]
    calls = [m for m in _JS_CALL.finditer(code) if not any(s < m.start() <= e for s, e in inside)]
    for m in calls:
        name = m.group(1)
        body = _call_body(code, m.end(), spans)
        if name in _CODEX_SHELL:
            c = _JS_CMD.search(body)
            cmd = (c.group(3) if c.group(1) else _js_unescape(c.group(3))) if c else ""  # String.raw 는 이스케이프를 풀지 않는다
            tools.append(_shell_tool(cmd))
        elif name in _CODEX_EDIT:
            tools.extend(_patch_tools(body, js=True))
        else:
            tools.append({"name": _valid(name), "arg": ""})
    return tools


def _codex_item_tools(payload: dict) -> List[dict]:
    """response_item 하나의 도구 호출(없으면 빈 목록)."""
    kind, name = payload.get("type"), payload.get("name")
    raw = payload.get("arguments") if kind == "function_call" else payload.get("input")
    if kind == "local_shell_call":
        action = payload.get("action") if isinstance(payload.get("action"), dict) else {}
        return [_shell_tool(action.get("command"))]
    if kind not in ("function_call", "custom_tool_call") or not isinstance(name, str):
        return []
    if name == "exec" and kind == "custom_tool_call":
        return _code_mode_tools(raw) if isinstance(raw, str) else []
    args = None
    if isinstance(raw, str):
        try:
            args = json.loads(raw)
        except (ValueError, RecursionError):
            args = None
    if name in _CODEX_SHELL:
        command = args.get("command") or args.get("cmd") if isinstance(args, dict) else None
        return [_shell_tool(command)]
    if name in _CODEX_EDIT:
        patch = (args.get("input") or args.get("patch") or "") if isinstance(args, dict) else (raw or "")
        return _patch_tools(patch if isinstance(patch, str) else "")
    return [{"name": _valid(name), "arg": ""}]


def _codex_texts(blocks, kind: str) -> List[str]:
    return [_valid(b["text"]) for b in blocks
            if isinstance(b, dict) and b.get("type") == kind and isinstance(b.get("text"), str)]


def parse_codex_rollout(path: Path, session: str, cwd: Optional[str] = None) -> Tuple[List[dict], Optional[str]]:
    """Codex rollout 에서 Claude 와 같은 모양의 발췌(사람 말 + 그 앞 도구·답 끝)를 만든다. agent 는 codex.
    사람 말 = response_item 의 user message(맥락 블록 뺌). 개발자·시스템 지침, 하위 에이전트 메시지는 보지 않는다."""
    seen_cwd = cwd
    excerpts: List[dict] = []
    texts: List[str] = []
    tools: List[dict] = []
    last: Optional[Tuple[str, str]] = None
    rows = []
    for line in _iter_lines(Path(path)):
        obj = _loads(line)
        if isinstance(obj, dict):
            rows.append(obj)
            payload = obj.get("payload") if isinstance(obj.get("payload"), dict) else {}
            if not seen_cwd and obj.get("type") in ("session_meta", "turn_context") and isinstance(payload.get("cwd"), str):
                seen_cwd = payload["cwd"]
    project = _project_name(seen_cwd)

    def make(ex_id: str, ts: str, u: str) -> dict:
        return {"id": ex_id, "ts": ts, "project": project, "session": session, "u": _cut(u, U_MAX),
                "a_tail": _cut("".join(texts), TAIL_MAX, tail=True), "tools": list(tools), "agent": "codex"}

    for obj in rows:
        if obj.get("type") != "response_item" or not isinstance(obj.get("payload"), dict):
            continue
        payload = obj["payload"]
        ts = _timestamp(obj)
        if payload.get("type") == "message" and isinstance(payload.get("content"), list):
            role = payload.get("role")
            if role == "user":
                human = "\n".join(t.strip() for t in (codex_user_text(x) for x in
                                                       _codex_texts(payload["content"], "input_text")) if t.strip())
                if human and ts:
                    excerpts.append(make("%s:%s" % (ts[1], _sha8(human)), ts[0], human))
                    texts, tools = [], []
                    last = ts
            elif role == "assistant":
                texts.extend(_codex_texts(payload["content"], "output_text"))
            continue
        new_tools = _codex_item_tools(payload)
        if new_tools:
            tools.extend(new_tools)
            if ts:
                last = ts
    if tools and last:
        digest = _sha8("|".join("%s:%s" % (t["name"], t["arg"]) for t in tools))
        excerpts.append(make("%s:end:%s" % (last[1], digest), last[0], ""))
    return excerpts, seen_cwd


def codex_threads(since_epoch: float) -> List[dict]:
    """Codex 상태 DB(state_5.sqlite, 읽기 전용)에서 since 뒤에 바뀐 사람 대화 스레드 [{"id","path","cwd"}].
    VS Code·CLI·앱에서 연 스레드만(source vscode·cli, agent_role 없음: exec·하위 에이전트는 뺀다).
    출처: second-brain-kit hooks/brain_common.py 의 codex_threads (같은 조건, 이 킷 로그로)."""
    home = rsi_common.codex_home()
    db = home / "state_5.sqlite"
    if not db.is_file():
        if home.is_dir():
            rsi_common.log("Codex 상태 DB 없음(%s): Codex 대화 수집 건너뜀" % db.name)
        return []
    try:
        import sqlite3
        from urllib.parse import quote
    except ImportError as e:
        rsi_common.log("sqlite3 를 쓸 수 없음(%s): Codex 대화 수집 건너뜀" % e)
        return []
    posix = Path(_plain_path(str(db))).as_posix()
    uri = ("file://" if posix.startswith("//") else "file:") + quote(posix, safe="/:") + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=5)
        try:
            rows = con.execute(
                "SELECT id, rollout_path, cwd FROM threads WHERE source IN ('vscode', 'cli') "
                "AND (agent_role IS NULL OR agent_role = '') AND updated_at > ?", (int(since_epoch),)).fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        rsi_common.log("Codex 상태 DB 를 읽지 못함(%s: %s): Codex 대화 수집 건너뜀" % (type(e).__name__, e))
        return []
    return [{"id": str(tid), "path": _plain_path(rollout), "cwd": _plain_path(cwd) if cwd else None}
            for tid, rollout, cwd in rows if tid and rollout]


def _plain_path(text):
    r"""Windows 긴 경로 표기(\\?\C:\…)를 보통 경로로(출처: second-brain-kit brain_common._plain_path)."""
    if not text:
        return text
    if text.startswith("\\\\?\\UNC\\"):
        return "\\\\" + text[8:]
    return text[4:] if text.startswith("\\\\?\\") else text


# ---------------------------------------------------------------- 수집

def _is_routine_start(path: Path, limit: int = 400) -> bool:
    """첫 사람 말이 예약 실행인가."""
    for n, line in enumerate(_iter_lines(path)):
        if n >= limit:
            break
        if '"user"' not in line:
            continue
        obj = _loads(line)
        if not isinstance(obj, dict) or obj.get("type") != "user" or obj.get("isMeta"):
            continue
        origin = obj.get("origin")
        if isinstance(origin, dict) and origin.get("subkind") == "scheduled-trigger":
            return True
        content = _content(obj)
        if isinstance(content, list):
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                continue
            content = "\n".join(b["text"] for b in content if isinstance(b, dict) and isinstance(b.get("text"), str))
        if isinstance(content, str) and content.strip():
            return bool(ROUTINE.search(content.lstrip("\ufeff")))
    return False


def _excluded_cwd(cwd: Optional[str], excludes: List[str]) -> bool:
    norm = os.path.normcase(os.path.abspath(cwd)) if cwd else ""
    for part in excludes:
        p = os.path.normcase(part or "").rstrip("\\/")
        if p and norm and p + os.sep in norm + os.sep:
            return True
    return False


def _scrub_row(row: dict) -> dict:
    row = dict(row)
    row.setdefault("agent", "claude")  # 범용화 전에 저장한 발췌는 모두 Claude 것이다
    row["u"] = rsi_common.scrub(row.get("u", ""))
    row["a_tail"] = rsi_common.scrub(row.get("a_tail", ""))
    row["tools"] = [{"name": t.get("name", ""), "arg": rsi_common.scrub(t.get("arg", ""))}
                    for t in row.get("tools", [])]
    return row


def collect(since_epoch: float) -> List[dict]:
    """since_epoch 뒤에 바뀐 대화 기록에서 발췌를 모은다(scrub 한 상태). 설치한 에이전트(config agents) 것만."""
    agents = rsi_common.config()["agents"]
    rows: List[dict] = []
    if "claude" in agents:
        rows.extend(_collect_claude(since_epoch))
    if "codex" in agents:
        rows.extend(_collect_codex(since_epoch))
    return rows


def _collect_codex(since_epoch: float) -> List[dict]:
    """since 뒤에 바뀐 Codex 스레드 rollout 을 통째로 다시 읽는다. 발췌 id 가 내용 기반이라 store_excerpts 가 겹침을 뺀다.
    압축(.zst)된 옛 rollout 은 표준 라이브러리로 못 읽어 건너뛴다(그래서 매일 압축 전에 모은다)."""
    excludes = rsi_common.journal_exclude()
    rows: List[dict] = []
    for th in codex_threads(since_epoch):
        cwd = th.get("cwd")
        if (cwd and SKIP_PATH.search(cwd)) or _excluded_cwd(cwd, excludes):
            continue
        path = Path(th["path"])
        if path.suffix.lower() != ".jsonl":
            continue
        try:
            excerpts, _ = parse_codex_rollout(path, th["id"], cwd)
        except OSError:
            continue
        rows.extend(_scrub_row(e) for e in excerpts)
    return rows


def _collect_claude(since_epoch: float) -> List[dict]:
    excludes = rsi_common.journal_exclude()
    rows: List[dict] = []
    for path in sorted((rsi_common.claude_dir() / "projects").glob("*/*.jsonl")):
        try:
            if path.stat().st_mtime <= since_epoch:
                continue
            if SKIP_PATH.search(path.parent.name) or _is_routine_start(path):
                continue
            excerpts, cwd = parse_transcript(path)
        except OSError:
            continue
        if (cwd and SKIP_PATH.search(cwd)) or _excluded_cwd(cwd, excludes):
            continue
        rows.extend(_scrub_row(e) for e in excerpts)
    return rows


# ---------------------------------------------------------------- 저장·읽기

def _month_file(month: str) -> Path:
    return rsi_common.kit_dir() / "excerpts" / ("%s.jsonl" % month)


def store_excerpts(rows: List[dict]) -> int:
    """새 발췌만 월별 파일 끝에 붙인다. 이미 있는 줄은 고치지 않는다. 새로 쓴 수를 돌려준다."""
    by_month: dict = {}
    for row in rows:
        by_month.setdefault(str(row.get("ts", ""))[:7], []).append(row)
    written = 0
    for month, group in sorted(by_month.items()):
        if not re.match(r"^\d{4}-\d{2}$", month):
            continue
        path = _month_file(month)
        known = {r.get("id") for r in rsi_common.read_jsonl(path)}
        fresh = []
        for row in group:
            if row.get("id") in known:
                continue
            known.add(row.get("id"))
            fresh.append(_scrub_row(row))
        if fresh:
            rsi_common.append_jsonl(path, fresh)
            written += len(fresh)
    return written


def load_excerpts(since: date) -> List[dict]:
    """ts 날짜가 since 이상인 발췌를 ts 순으로 돌려준다."""
    folder = rsi_common.kit_dir() / "excerpts"
    first = since.strftime("%Y-%m")
    rows: List[dict] = []
    for path in sorted(folder.glob("*.jsonl")):
        if path.stem < first:
            continue
        rows.extend(r for r in rsi_common.read_jsonl(path) if str(r.get("ts", ""))[:10] >= since.isoformat())
    for r in rows:
        r.setdefault("agent", "claude")  # 범용화 전에 저장한 발췌(agent 없음)는 Claude 것이다
    rows.sort(key=lambda r: r.get("ts", ""))
    return rows
