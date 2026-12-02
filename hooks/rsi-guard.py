#!/usr/bin/env python3
"""RSI 킷 잠금 hook (PreToolUse, Claude Code·Codex). 판정 기준(~/.rsi-kit/spec/)과 설치된 킷 코드
(~/.rsi-kit/hooks/, 옛 위치 ~/.claude/hooks/rsi*)를 에이전트가 고치지 못하게 막는다.
모든 도구 호출마다 돌므로 표준 라이브러리만 쓰고, 고장 나면 막지 않는다(fail open). 완전한 경계가 아니라 가드레일이다."""
import json
import posixpath
import re
import sys

REASON = "RSI 킷 판정 기준·판정 코드는 사람이 에디터로만 고친다(평가 분리)."
EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SHELL_TOOLS = ("Bash", "PowerShell")
PATCH_TOOLS = ("apply_patch",)  # Codex 편집: tool_input.command 가 패치 본문(2026-12-01 데스크톱 앱 실측)
CODE_TOOLS = ("mcp__node_repl__js",)  # Codex 앱의 Node.js 실행 도구: tool_input.code 로 파일을 쓸 수 있다(실측)

_PRE = r"(?:^|[/~\s\"'=(])"
_SPEC = _PRE + r"\.rsi-kit/spec(?![\w.\-])"
_KIT_HOOKS = _PRE + r"\.rsi-kit/hooks(?![\w.\-])"  # 범용화 설치 위치. 폴더째 킷 코드다(로그는 hooks 밖)
# 채점 도구·모델·codex 실행 파일을 정하는 설정. 에이전트가 고치면 채점자를 바꿀 수 있다(바꾸려면 사람이 설치를 다시 돌린다)
_KIT_CONFIG = _PRE + r"\.rsi-kit/config\.json(?![\w.\-])"
_HOOKS = _PRE + r"\.claude/hooks/rsi(?!\.log(?![\w.\-]))"  # v1 설치 위치(옛 파일이 남아 있는 동안)
# ~/.rsi-kit 폴더째(rm -rf ~/.rsi-kit, cd ~/.rsi-kit)나 와일드카드(~/.rsi-kit/*, ~/.rsi-kit/sp?c)로 spec 을 건드리는 길
_KIT_ROOT = _PRE + r"\.rsi-kit/?(?=$|[\s\"';&|<>`)*?\[{])"
_KIT_GLOB = _PRE + r"\.rsi-kit/[^/\s\"';&|<>`]*[*?\[{]"
SPEC = re.compile(_SPEC)
MARKER = re.compile("|".join((_SPEC, _KIT_HOOKS, _KIT_CONFIG, _HOOKS, _KIT_ROOT, _KIT_GLOB)))
_SCRIPT = r"\.(?:claude|rsi-kit)/hooks/rsi\.py"
_TOKEN = (r"(?:\"[^\"\r\n`<>]*" + _SCRIPT + r"\"|'[^'\r\n`<>]*" + _SCRIPT + r"'"
          r"|[^\s\"';&|<>`(){},*?\[\]]*" + _SCRIPT + ")")
CLI = re.compile(r"^\s*(?:py\s+-3|python3?)\s+" + _TOKEN + r"\s+(?:init|collect|judge|status)\s*$")
DRAFT_SUFFIX = "/.rsi-kit/spec/rules.draft.json"
_PATCH_PATH = re.compile(r"^\*\*\* (?:(?:Update|Add|Delete) File|Move to): (.+?)\s*$", re.M)


def _norm(s):
    s = s.lower().replace("\\", "/")
    return re.sub(r"/{2,}", "/", s)


def _norm_path(s):
    n = posixpath.normpath(_norm(s))
    return "/".join(seg.rstrip(". ") if seg not in ("", ".", "..") else seg for seg in n.split("/"))


def _path_blocked(path, cwd=None):
    """편집 대상 경로 하나. 상대 경로는 cwd 기준으로 본다(Codex 패치는 상대 경로를 쓸 수 있다)."""
    raw = _norm(path.strip())
    if cwd and not re.match(r"^(?:[a-z]:/|/|~|\$)", raw):
        raw = _norm(cwd) + "/" + raw
    n = _norm_path(raw)
    if not MARKER.search(n):
        return False
    return not (n.endswith(DRAFT_SUFFIX) and "/../" not in n)


def blocked(tool_name, tool_input, cwd=None):
    if not isinstance(tool_input, dict):
        return None
    if tool_name in EDIT_TOOLS:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        return REASON if isinstance(path, str) and _path_blocked(path) else None
    if tool_name in PATCH_TOOLS:
        patch = tool_input.get("command") or tool_input.get("input") or tool_input.get("patch")
        if not isinstance(patch, str):
            return None
        return REASON if any(_path_blocked(m.group(1), cwd) for m in _PATCH_PATH.finditer(patch)) else None
    if tool_name in CODE_TOOLS:
        code = tool_input.get("code")
        return REASON if isinstance(code, str) and MARKER.search(_norm(code)) else None
    if tool_name in SHELL_TOOLS:
        cmd = tool_input.get("command")
        if not isinstance(cmd, str):
            return None
        n = _norm(cmd)
        if not MARKER.search(n):
            return None
        if CLI.match(n) and not SPEC.search(n) and not re.search(r"[\r\n<>`]|\$\(", n):
            return None
        return REASON
    return None


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8-sig", errors="replace"))
        cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else None
        reason = blocked(data.get("tool_name"), data.get("tool_input"), cwd)
        if reason:
            out = {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                          "permissionDecision": "deny",
                                          "permissionDecisionReason": reason}}
            sys.stdout.write(json.dumps(out))
            sys.stdout.flush()
    except Exception as exc:  # 고장 나도 도구를 막지 않는다(fail open)
        try:
            sys.path.insert(0, __file__.rsplit("rsi-guard.py", 1)[0] or ".")
            from rsi_common import log, scrub
            log(scrub("rsi-guard 오류(막지 않고 통과): %s: %s" % (type(exc).__name__, str(exc)[:120])))
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
