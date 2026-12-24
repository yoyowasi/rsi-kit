"""RSI 킷 설치 — 환경을 찾고, 몇 가지를 묻고, 바뀔 것을 보여 준 뒤 적용한다(세컨드 브레인 킷 설치와 같은 흐름).
Python 3.9+, 표준 라이브러리만. install.ps1·install.sh 는 이 파일을 부르기만 한다.

  python tools/setup.py install [--yes] [--agents claude,codex] [--judge-backend claude|codex] [--judge-model NAME]
                                [--python CMD] [--home DIR] [--claude-dir DIR] [--codex-home DIR]
  python tools/setup.py remove  [--home DIR] [--claude-dir DIR] [--codex-home DIR]
      두 에이전트의 hook 등록만 뺀다(hook 파일·~/.rsi-kit 은 그대로)

하는 일: hooks/rsi*.py 를 <home>/.rsi-kit/hooks 로 복사, <home>/.rsi-kit/config.json 쓰기, 고른 에이전트에 hook 두 개
(세션 시작 수집, 잠금) 등록 — Claude Code 는 settings.json, Codex 는 hooks.json(맨 뒤에 붙인다).
세컨드 브레인 킷(볼트)이 먼저 설치되어 있어야 한다. 없으면 아무것도 바꾸지 않고 종료 코드 2.
stdin 이 터미널이 아니거나 --yes 면 묻지 않는다(기본값: 플래그 > 이전 ~/.rsi-kit/config.json > 세컨드 브레인 설정 > 찾은 값).
종료 코드: 0 정상·취소, 2 입력·전제 조건 오류(아무것도 바꾸지 않음), 3 설치는 했지만 일부 단계 실패.
여러 번 실행해도 결과가 같다. 파일은 바뀔 때만 `<파일>.bak-<날짜시각>` 으로 남기고 원자적으로 쓴다.
"""
import argparse
import copy
from dataclasses import dataclass
import datetime as dt
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
from typing import Callable, List, Mapping, Optional, Tuple

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "hooks"))

from rsi_common import which  # noqa: E402  (hook 과 같은 곳에서 찾게)

AGENT_NAMES = ("claude", "codex")
AGENT_LABEL = {"claude": "Claude Code", "codex": "Codex"}
AGENT_CHOICES = {"1": ["claude"], "2": ["codex"], "3": ["claude", "codex"]}  # 첫 질문의 번호
DEFAULT_CLAUDE_MODEL = "haiku"
FAIL = "실패: "  # apply 가 돌려주는 안내 줄 중 이 접두어로 시작하면 설치를 실패로 본다(main 이 종료 코드 3)
SECOND_BRAIN_URL = "https://github.com/yoyowasi/second-brain-kit"
SOURCE_REL = ("99_System", "배운 규칙.md")  # hooks/rsi_registry.SOURCE_REL 과 같다
TIMEOUT = 10
# Claude Code: v1 matcher 그대로. Codex: 셸(Bash)·편집(apply_patch, matcher 에서는 Edit·Write 로도 맞음)·Node 실행 도구
MATCHER = "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell"
CODEX_MATCHER = "^Bash$|apply_patch|Edit|Write|mcp__node_repl__js"
# 이벤트별 우리 handler 를 알아보는 문자열. v1(~/.claude/hooks)과 지금(~/.rsi-kit/hooks) 명령에 모두 들어 있다
MARKS = {"SessionStart": 'rsi.py" hook-session-start', "PreToolUse": 'rsi-guard.py"'}
V1_MARKS = ('.claude/hooks/rsi.py" hook-session-start', '.claude/hooks/rsi-guard.py"')
REMOVE_HOW = ("빼려면 저장소 폴더에서 hook 등록 빼기(`install.ps1 -Remove`·`install.sh --remove`·`python tools/setup.py "
              "remove` — 두 에이전트의 등록을 모두 뺀다)를 한 뒤 install 을 다시 실행한다")


class SetupError(Exception):
    """설정 파일 모양이 틀려 아무것도 바꾸지 않고 멈춘다(종료 코드 2)."""


@dataclass
class Detected:
    home: Path
    claude_dir: Path
    codex_home: Path
    sb_home: Path
    kit: Path  # <home>/.rsi-kit
    sb_config: dict  # 세컨드 브레인 config.json(없거나 깨졌으면 {})
    previous: dict  # 이 킷의 이전 config.json(없거나 깨졌으면 {})
    vault: Optional[Path]  # 세컨드 브레인 설정의 vault(절대 경로). 폴더가 있는지는 vault_ok
    vault_ok: bool
    rules_file: Optional[Path]  # 볼트 규칙 원본(있을 때만)
    claude: bool
    codex: bool
    claude_exe: Optional[str]
    codex_exe: Optional[str]
    codex_exe_bundled: bool  # PATH 가 아니라 Windows 앱 설치 폴더에서 찾았다(config.json 에 적는다)
    codex_models: List[str]
    v1_claude: bool  # settings.json 에 옛 v1 등록($HOME/.claude/hooks/rsi…)이 있다


@dataclass
class Answers:
    agents: List[str]
    judge_backend: str
    judge_model: str


# ---------------------------------------------------------------- 파일 읽기·쓰기

# 출처: second-brain-kit tools/setup.py 의 _read_json
def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


# 출처: second-brain-kit tools/claude_setup.py 의 load_settings (sys.exit 대신 SetupError, v1 의 command 문자열 검사 더함)
def load_settings(path: Path, label: str) -> Tuple[Optional[bytes], dict]:
    if not path.exists():
        return None, {}
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise SetupError(f"{label} 을 읽지 못해 고치지 않았습니다({e}): {path}\nJSON 형식을 고친 뒤 다시 실행하세요.")
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise SetupError(f"{label} 모양이 예상과 달라 고치지 않았습니다(최상위·hooks 가 객체가 아님): {path}")
    odd = [event for event, groups in data.get("hooks", {}).items() if not isinstance(groups, list)]
    if odd:  # 이벤트 값은 hook 그룹 목록이어야 한다. 아니면 어디에 넣을지 알 수 없으니 손대지 않는다
        raise SetupError(f"{label} 모양이 예상과 달라 고치지 않았습니다(hooks.{odd[0]} 이 목록이 아님): {path}")
    for event, groups in data.get("hooks", {}).items():
        for g in groups:
            inner = g.get("hooks") if isinstance(g, dict) else None
            if isinstance(inner, list) and any(isinstance(h, dict) and "command" in h and not isinstance(h["command"], str)
                                               for h in inner):
                raise SetupError(f"{label} 모양이 예상과 달라 고치지 않았습니다(hooks.{event} 의 command 가 문자열이 아님): {path}")
    return raw, data


def load_object(path: Path, label: str) -> Tuple[Optional[bytes], dict]:
    """hooks 가 없는 JSON 객체 파일(config.json)."""
    if not path.exists():
        return None, {}
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as e:
        raise SetupError(f"{label} 을 읽지 못해 고치지 않았습니다({e}): {path}\nJSON 형식을 고친 뒤 다시 실행하세요.")
    if not isinstance(data, dict):
        raise SetupError(f"{label} 모양이 예상과 달라 고치지 않았습니다(객체가 아님): {path}")
    return raw, data


# 출처: second-brain-kit tools/codex_setup.py 의 _encode
def _encode(data, raw) -> bytes:
    """원본의 BOM·줄바꿈 방식을 살려 쓴다(들여쓰기는 2칸으로 다시 쓴다)."""
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if raw and b"\r\n" in raw:
        text = text.replace("\n", "\r\n")
    head = b"\xef\xbb\xbf" if raw and raw.startswith(b"\xef\xbb\xbf") else b""
    return head + text.encode("utf-8")


# 출처: second-brain-kit tools/claude_setup.py 의 backup
def backup(path: Path) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    target, n = path.with_name(f"{path.name}.bak-{stamp}"), 2
    while target.exists():
        target, n = path.with_name(f"{path.name}.bak-{stamp}-{n}"), n + 1
    shutil.copy2(path, target)
    return target


# 출처: second-brain-kit tools/claude_setup.py 의 write_atomic
def write_atomic(path: Path, data: bytes) -> None:
    path = path.resolve()  # dotfile 관리처럼 심볼릭 링크면 링크를 살리고 원본에 쓴다
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


# 출처: second-brain-kit tools/claude_setup.py 의 save (바뀌었는지는 부르는 쪽이 파싱한 값으로 본다, 안내 줄을 돌려준다)
def save(path: Path, raw: Optional[bytes], data: bytes, label: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = backup(path) if raw is not None and path.exists() else None
    write_atomic(path, data)
    return f"{label}: {'갱신' if saved else '만듦'} ({path})" + (f" — 백업 {saved.name}" if saved else "")


# 출처: second-brain-kit tools/claude_setup.py 의 same_dir
def same_dir(a, b) -> bool:
    try:
        return Path(a).expanduser().resolve() == Path(b).expanduser().resolve()
    except OSError:
        return False


# ---------------------------------------------------------------- hook 명령

# 출처: second-brain-kit tools/claude_setup.py 의 py_command
def py_command(python: str) -> str:
    """실행 파일 경로(공백 가능)는 따옴표로 감싼다. python·python3·py -3 같은 이름은 그대로."""
    return f'"{python}"' if Path(python).is_file() else python


# 출처: second-brain-kit tools/setup.py 의 _ps_command
def _ps_command(python: str) -> str:
    """PowerShell 에서 부를 Python 명령. 따옴표로 감싼 실행 파일 경로는 호출 연산자 & 가 있어야 명령으로 돈다."""
    py = py_command(python)
    return f"& {py}" if py.startswith('"') else py


# 출처: second-brain-kit tools/codex_setup.py 의 hook_python
def hook_python(python: str, windows: Optional[bool] = None) -> str:
    """Codex hook 명령에 쓸 Python. macOS·Linux 의 Codex 데스크톱 앱은 hook 을 좁은 PATH 로 돌릴 수 있어 python3 같은 이름을
    지금 PATH 에서 찾은 절대 경로로 바꾼다. 심볼릭 링크는 풀지 않는다. Windows, 이미 경로인 값, 찾지 못한 이름,
    `py -3` 처럼 인자가 붙은 명령은 그대로."""
    windows = os.name == "nt" if windows is None else windows
    if windows or not python or Path(python).is_file() or any(c.isspace() for c in python):
        return python
    return shutil.which(python) or python


# 출처: second-brain-kit tools/codex_setup.py 의 command (뒤에 붙일 인자를 더함)
def command(python: str, hook_dir: Path, name: str, arg: str = "") -> str:
    if Path(python).is_file():  # 실행 파일 경로(공백 가능)는 따옴표로 감싼다. python·python3·py -3 같은 이름은 그대로
        python = f'"{python}"'
    return f'{python} "{hook_dir.as_posix()}/{name}"' + (f" {arg}" if arg else "")


def claude_groups(python: str) -> dict:
    # 잠금 hook 은 파일이 없거나 python 이 없으면 exit 2·127 로 끝나 모든 도구를 막을 수 있다. `|| true` 로 늘 0 을
    # 돌려준다(막을 때는 rsi-guard.py 가 deny JSON 을 내고 0 으로 끝나므로 그대로 막힌다). Claude Code 는 셸로 돌린다
    py = py_command(python)
    return {
        "SessionStart": {"hooks": [{"type": "command", "command": f'{py} "$HOME/.rsi-kit/hooks/rsi.py" hook-session-start',
                                    "timeout": TIMEOUT}]},
        "PreToolUse": {"matcher": MATCHER,
                       "hooks": [{"type": "command", "command": f'{py} "$HOME/.rsi-kit/hooks/rsi-guard.py" || true',
                                  "timeout": TIMEOUT}]},
    }


# Codex 잠금 명령 앞부분: 파일이 있을 때만 돌린다. `python 없는파일.py` 는 종료 코드 2 로 끝나는데, Codex 는 PreToolUse 의
# 종료 코드 2 를 '막기'로 읽어 파일이 지워지면 모든 셸·편집이 막힌다. 셸 문법(`|| true`)은 Windows 의 Codex 에서 안 통할 수
# 있어 Python 안에서 처리한다. 경로는 인자로 넘겨 명령 끝이 `…/rsi-guard.py"` 로 남는다(MARKS 로 우리 등록을 알아본다)
GUARD_SHIM = "import os,runpy,sys;p=sys.argv[1];os.path.isfile(p) and runpy.run_path(p,run_name='__main__')"


def codex_guard_command(python: str, hook_dir: Path) -> str:
    py = f'"{python}"' if Path(python).is_file() else python
    return f'{py} -c "{GUARD_SHIM}" "{hook_dir.as_posix()}/rsi-guard.py"'


def codex_groups(python: str, hook_dir: Path) -> dict:
    # Codex 는 펼친 절대 경로를 쓴다. 잠금 명령은 codex_guard_command(파일이 없어도 막지 않게)
    py = hook_python(python)
    return {
        "SessionStart": {"hooks": [{"type": "command", "command": command(py, hook_dir, "rsi.py", "hook-session-start"),
                                    "timeout": TIMEOUT}]},
        "PreToolUse": {"matcher": CODEX_MATCHER,
                       "hooks": [{"type": "command", "command": codex_guard_command(py, hook_dir),
                                  "timeout": TIMEOUT}]},
    }


def _is_hook_ours(hook, event: str) -> bool:
    c = hook.get("command") if isinstance(hook, dict) else None
    return isinstance(c, str) and MARKS[event] in c


def _is_ours(group, event: str) -> bool:
    inner = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(inner, list) and any(_is_hook_ours(h, event) for h in inner)


def _has_ours(path: Path) -> bool:
    hooks = _read_json(path).get("hooks")
    return isinstance(hooks, dict) and any(isinstance(hooks.get(e), list) and any(_is_ours(g, e) for g in hooks[e])
                                           for e in MARKS)


def _place_claude(hooks: dict, event: str, group: dict) -> None:
    """우리 그룹은 첫 우리 자리에 정식 모양으로 둔다(옛 v1 등록도 그 자리에서 바뀐다). 다른 hook 이 섞인 그룹은 그 hook 과
    matcher 를 살려 바로 뒤에 둔다. 우리 등록이 없으면 맨 뒤에 붙인다."""
    new, placed = [], False
    for g in hooks.setdefault(event, []):
        if not _is_ours(g, event):
            new.append(g)
            continue
        if not placed:
            new.append(copy.deepcopy(group))
            placed = True
        rest = [h for h in g["hooks"] if not _is_hook_ours(h, event)]
        if rest:
            new.append(dict(g, hooks=rest))
    if not placed:
        new.append(copy.deepcopy(group))
    hooks[event] = new


def _place_codex(hooks: dict, event: str, group: dict) -> bool:
    """Codex 는 hook 신뢰를 그룹 번호에 묶는다. 그래서 다른 그룹은 순서도 내용도 건드리지 않는다.
    우리 그룹이 없으면 맨 뒤에 붙이고, 있으면 그 자리에서 고친다(같으면 그대로). 이미 있던 우리 등록이 바뀌었으면 True."""
    groups = hooks.setdefault(event, [])
    idx = [i for i, g in enumerate(groups) if _is_ours(g, event)]
    if not idx:
        groups.append(copy.deepcopy(group))
        return False
    first = groups[idx[0]]
    old = copy.deepcopy(first)
    if all(_is_hook_ours(h, event) for h in first["hooks"]):
        groups[idx[0]] = copy.deepcopy(group)
    else:  # 다른 도구 handler 가 섞인 그룹: 그 handler 와 matcher 는 두고 우리 handler 자리만 바꾼다
        out, placed = [], False
        for h in first["hooks"]:
            if not _is_hook_ours(h, event):
                out.append(h)
            elif not placed:
                out.extend(copy.deepcopy(group["hooks"]))
                placed = True
        groups[idx[0]] = dict(first, hooks=out)
    for i in reversed(idx[1:]):  # 겹친 우리 등록은 뺀다
        rest = [h for h in groups[i]["hooks"] if not _is_hook_ours(h, event)]
        if rest:
            groups[i] = dict(groups[i], hooks=rest)
        else:
            del groups[i]
    return groups[idx[0]] != old or len(idx) > 1


def _strip(hooks: dict) -> bool:
    """우리 handler 만 뺀다. 그 때문에 빈 그룹·빈 이벤트가 되면 그것도 뺀다. 뺀 그룹 뒤에 다른 그룹이 있었으면 True
    (Codex 에서는 그 그룹 번호가 당겨져 신뢰가 풀릴 수 있다)."""
    shifted = False
    for event in MARKS:
        groups = hooks.get(event)
        if not isinstance(groups, list) or not groups:
            continue
        kept, dropped = [], False
        for g in groups:
            if not _is_ours(g, event):
                shifted = shifted or dropped
                kept.append(g)
                continue
            rest = [h for h in g["hooks"] if not _is_hook_ours(h, event)]
            if rest:
                kept.append(dict(g, hooks=rest))
            else:
                dropped = True
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    return shifted


# ---------------------------------------------------------------- 찾기

# 출처: second-brain-kit tools/setup.py 의 _sb_home
def _sb_home(home: Path, env: Mapping[str, str]) -> Path:
    return Path(env.get("SECOND_BRAIN_HOME") or home / ".second-brain").expanduser()


def _find_claude(home: Path) -> Optional[str]:
    """채점 hook 이 부르는 claude CLI: PATH, 없으면 ~/.local/bin(Claude Code 기본 설치 위치)."""
    found = which("claude")
    if found:
        return found
    for name in ("claude", "claude.exe"):
        local = home / ".local" / "bin" / name
        if local.is_file():
            return str(local)
    return None


# 출처: second-brain-kit tools/setup.py 의 _find_codex (PATH 는 hooks/rsi_common.codex_exe 처럼 그대로 찾는다)
def _find_codex(previous: dict, env: Mapping[str, str]) -> Tuple[Optional[str], bool]:
    """hook(rsi_common.codex_exe)과 같은 순서: config codex_exe > PATH > Windows 앱 설치 폴더의 최신.
    (경로, 앱 폴더에서 찾았나)"""
    configured = previous.get("codex_exe")
    if isinstance(configured, str) and configured.strip() and Path(configured.strip()).expanduser().is_file():
        return str(Path(configured.strip()).expanduser()), False
    found = which("codex")
    if found:
        return found, False
    local = env.get("LOCALAPPDATA")
    if os.name == "nt" and local:
        builds = sorted((Path(local) / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        if builds:
            return str(builds[0]), True
    return None, False


# 출처: second-brain-kit tools/setup.py 의 _codex_models
def _codex_models(codex_home: Path) -> List[str]:
    try:
        data = json.loads((codex_home / "models_cache.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    items = data.get("models") if isinstance(data, dict) else data
    names = []
    for item in items if isinstance(items, list) else []:
        if isinstance(item, str):
            names.append(item)
        elif isinstance(item, dict):
            name = item.get("slug") or item.get("id") or item.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return names


def _v1_registered(claude_dir: Path) -> bool:
    hooks = _read_json(claude_dir / "settings.json").get("hooks")
    if not isinstance(hooks, dict):
        return False
    return any(isinstance(h, dict) and isinstance(h.get("command"), str) and any(m in h["command"] for m in V1_MARKS)
               for groups in hooks.values() if isinstance(groups, list)
               for g in groups if isinstance(g, dict) and isinstance(g.get("hooks"), list)
               for h in g["hooks"])


def detect(home: Path, claude_dir: Path, codex_home: Path, env: Mapping[str, str]) -> Detected:
    sb_home = _sb_home(home, env)
    sb_config = _read_json(sb_home / "config.json")
    kit = home / ".rsi-kit"
    previous = _read_json(kit / "config.json")
    raw = sb_config.get("vault")
    vault = Path(os.path.abspath(Path(raw.strip()).expanduser())) if isinstance(raw, str) and raw.strip() else None
    vault_ok = bool(vault and vault.is_dir())
    rules = vault.joinpath(*SOURCE_REL) if vault_ok else None
    codex_exe, bundled = _find_codex(previous, env)
    claude_exe = _find_claude(home)
    return Detected(
        home=home, claude_dir=claude_dir, codex_home=codex_home, sb_home=sb_home, kit=kit, sb_config=sb_config,
        previous=previous, vault=vault, vault_ok=vault_ok, rules_file=rules if rules and rules.is_file() else None,
        claude=bool(claude_exe) or claude_dir.exists(), codex=bool(codex_exe) or codex_home.exists(),
        claude_exe=claude_exe, codex_exe=codex_exe, codex_exe_bundled=bundled,
        codex_models=_codex_models(codex_home), v1_claude=_v1_registered(claude_dir))


def _prereq_message(d: Detected) -> str:
    if d.vault and not d.vault_ok:
        why = f"세컨드 브레인 설정({d.sb_home / 'config.json'})의 볼트 폴더가 없습니다: {d.vault}"
    else:
        why = f"세컨드 브레인 설정({d.sb_home / 'config.json'})에 볼트(vault)가 없습니다"
    return (f"{why}.\n"
            "RSI 킷은 세컨드 브레인 킷과 같이 설치하는 것이 전제입니다(규칙 원본을 볼트 99_System/배운 규칙.md 에서 읽습니다).\n"
            f"  세컨드 브레인 킷: {SECOND_BRAIN_URL}\n"
            "설치 순서: 1) 세컨드 브레인 킷 설치(볼트 연결) 2) 이 RSI 킷 설치 3) rsi init 후 spec/rules.json 확정.\n"
            "아무것도 바꾸지 않았습니다.")


# ---------------------------------------------------------------- 기본값

def _lower(value: str) -> str:
    return value.strip().lower()


# 출처: second-brain-kit tools/setup.py 의 _split
def _split(value: Optional[str]) -> List[str]:
    """쉼표·공백으로 나눈 이름(소문자). 같은 이름은 처음 나온 자리에 한 번만."""
    return list(dict.fromkeys(x.lower() for x in re.split(r"[,\s]+", value or "") if x))


def _ordered(names) -> List[str]:
    return [x for x in AGENT_NAMES if x in names]


def _known_agents(value) -> List[str]:
    return _ordered(value) if isinstance(value, list) else []


def _detected_agents(d: Detected) -> List[str]:
    return [n for n, on in (("claude", d.claude), ("codex", d.codex)) if on] or ["claude"]


def _default_agents(d: Detected) -> List[str]:
    """이전 이 킷 설정 > 세컨드 브레인 agents > 찾은 값."""
    return _known_agents(d.previous.get("agents")) or _known_agents(d.sb_config.get("agents")) or _detected_agents(d)


def _resolve_backend(d: Detected, agents: List[str], flag: Optional[str]) -> str:
    """채점 도구: 플래그 > 이전 judge_backend > 세컨드 브레인 model_backend > claude(골랐으면) > codex.
    설치한 뒤로는 세컨드 브레인과 따로 간다(요약 모델을 바꿔도 채점 모델이 말없이 바뀌면 안 된다)."""
    if flag:
        return flag
    if d.previous.get("judge_backend") in AGENT_NAMES:
        return d.previous["judge_backend"]
    if _v1_judged(d):
        return "claude"
    if d.sb_config.get("model_backend") in AGENT_NAMES:
        return d.sb_config["model_backend"]
    return "claude" if "claude" in agents else "codex"


def _v1_judged(d: Detected) -> bool:
    """v1 에서 올리는 설치: 이전 config.json(채점 설정)이 없는데 판정 캐시가 있다. v1 은 claude/haiku 로 채점했으므로
    그대로 둔다. 세컨드 브레인 요약 모델을 따라가면 judge_hash 가 바뀌어 지금까지 판정을 모두 다시 부른다."""
    return not d.previous.get("judge_backend") and (d.kit / "judgments.jsonl").is_file()


def _resolve_model(d: Detected, backend: str, flag: Optional[str]) -> Optional[str]:
    """채점 모델: 플래그 > 이전 judge_model(같은 도구일 때) > 세컨드 브레인 model(같은 도구일 때) > claude 는 haiku,
    codex 는 없음(대화형은 묻고, --yes 는 종료 코드 2)."""
    if flag:
        return flag
    if _v1_judged(d) and backend == "claude":
        return DEFAULT_CLAUDE_MODEL
    for cfg, b_key, m_key in ((d.previous, "judge_backend", "judge_model"), (d.sb_config, "model_backend", "model")):
        model = cfg.get(m_key)
        if cfg.get(b_key) == backend and isinstance(model, str) and model.strip():
            return model.strip()
    return DEFAULT_CLAUDE_MODEL if backend == "claude" else None


def _defaults(d: Detected, a: argparse.Namespace) -> dict:
    agents = _split(a.agents)
    unknown = [x for x in agents if x not in AGENT_NAMES]
    if unknown:
        raise ValueError(f"알 수 없는 에이전트: {', '.join(unknown)} (claude, codex 만 쓸 수 있음)")
    flag = bool(agents)
    agents = _ordered(agents) if agents else _default_agents(d)
    model_flag = (a.judge_model or "").strip() or None
    backend = _resolve_backend(d, agents, a.judge_backend)
    return {"agents": agents, "agents_flag": flag, "judge_backend": backend,
            "judge_model": _resolve_model(d, backend, model_flag),
            "backend_flag": a.judge_backend or None, "model_flag": model_flag}


# ---------------------------------------------------------------- 묻기

# 출처: second-brain-kit tools/setup.py 의 _yes
def _yes(answer: str, default: bool = True) -> bool:
    answer = answer.strip().lower()
    return default if not answer else answer in ("y", "yes", "예", "네", "ㅇ")


def _agents_number(agents: List[str]) -> str:
    return next(k for k, v in AGENT_CHOICES.items() if v == _ordered(agents))


def _ask_agents(reader, default: List[str]) -> List[str]:
    """첫 질문. 번호(1·2·3)나 이름(claude, codex 를 공백·쉼표로)을 받는다. 틀리면 다시 묻고(최대 3번) 그래도 안 되면 기본값."""
    shown = _agents_number(default)
    for _ in range(3):
        raw = reader(f"어느 에이전트를 쓰나요? 1) Claude만 2) Codex만 3) 둘 다 [{shown}]: ").strip()
        if not raw:
            return list(default)
        if raw in AGENT_CHOICES:
            return list(AGENT_CHOICES[raw])
        names = _split(raw)
        if names and all(x in AGENT_NAMES for x in names):
            return _ordered(names)
        print(f"알 수 없는 답: {raw}. 1, 2, 3 중 하나(또는 claude, codex)를 적어 주세요.")
    print(f"3번 다 맞지 않아 기본값 [{shown}] 을 씁니다.")
    return list(default)


def _ask_backend(reader, default: str) -> str:
    for _ in range(3):
        raw = reader(f"채점 도구 1) claude 2) codex [{default}]: ").strip().lower()
        if not raw:
            return default
        if raw in ("1", "2"):
            return AGENT_NAMES[int(raw) - 1]
        if raw in AGENT_NAMES:
            return raw
        print(f"알 수 없는 답: {raw}. 1, 2(또는 claude, codex)를 적어 주세요.")
    print(f"3번 다 맞지 않아 기본값 [{default}] 을 씁니다.")
    return default


# 출처: second-brain-kit tools/setup.py 의 _ask_model (채점 문구로)
def _ask_model(d: Detected, reader, backend: str, preset: Optional[str], fixed: Optional[str] = None) -> str:
    """채점 모델. fixed(--judge-model)가 있으면 묻지 않는다. codex 는 models_cache.json 목록에서 번호로 고른다."""
    if backend == "claude":
        print("채점은 claude CLI 로 돌립니다(대화 발췌 일부가 Anthropic 으로 갑니다).")
        if fixed:
            print(f"claude 채점 모델: {fixed} (--judge-model 로 정함)")
            return fixed
        default = preset or DEFAULT_CLAUDE_MODEL
        return reader(f"claude 채점 모델 [{default}]: ").strip() or default
    print("채점은 codex exec 로 돌립니다(대화 발췌 일부가 OpenAI 로 갑니다).")
    if fixed:
        print(f"codex 채점 모델: {fixed} (--judge-model 로 정함)")
        return fixed
    models = d.codex_models
    for i, name in enumerate(models, 1):
        print(f"  {i}. {name}")
    default = preset or (models[0] if models else "")
    for _ in range(3):
        label = f"codex 채점 모델 번호 또는 이름 [{default}]: " if default else "codex 채점 모델 이름: "
        raw = reader(label).strip()
        if raw.isdigit() and 1 <= int(raw) <= len(models):
            return models[int(raw) - 1]
        if raw:
            return raw
        if default:
            return default
    return ""


def ask(d: Detected, reader: Callable[[str], str], defaults: dict) -> Answers:
    # 1. 에이전트 — 기본값이 있어도 늘 묻는다(2026-12-02 사용자 요청). --agents 로 주면 묻지 않는다
    if defaults["agents_flag"]:
        agents = list(defaults["agents"])
        print(f"에이전트: {','.join(agents)} (--agents 로 정함)")
    else:
        agents = _ask_agents(reader, defaults["agents"])
    # 2. 채점 도구 — 고른 에이전트로 기본값을 다시 계산한다. --judge-backend 로 주면 묻지 않는다
    backend = defaults["backend_flag"]
    if backend:
        print(f"채점 도구: {backend} (--judge-backend 로 정함)")
    else:
        backend = _ask_backend(reader, _resolve_backend(d, agents, None))
    # 3. 채점 모델
    model = _ask_model(d, reader, backend, _resolve_model(d, backend, None), defaults["model_flag"])
    return Answers(agents, backend, model)


# ---------------------------------------------------------------- 보여 주기

def _hook_names() -> List[str]:
    return sorted(p.name for p in (KIT / "hooks").glob("rsi*.py"))


def _source_text(d: Detected) -> str:
    return str(d.vault.joinpath(*SOURCE_REL)) if d.vault else "볼트 없음"


def plan(d: Detected, a: Answers) -> List[str]:
    lines = [f"설정 {d.kit / 'config.json'} — agents={','.join(a.agents)}(고른 에이전트의 대화만 모음), "
             f"채점 {a.judge_backend}/{a.judge_model or '(미정)'}"
             + (f", codex_exe={d.codex_exe}" if d.codex_exe and d.codex_exe_bundled else "") + " (다른 키는 그대로)",
             f"hook 복사: {d.kit / 'hooks'} ({', '.join(_hook_names())})"]
    if "claude" in a.agents:
        how = "옛 v1 등록($HOME/.claude/hooks/rsi…)은 그 자리에서 새 경로로 바꿈" if d.v1_claude else "세션 시작·잠금 hook"
        lines.append(f"Claude Code hook 등록: {d.claude_dir / 'settings.json'} ({how}. 다른 도구 hook 은 그대로, 바뀌면 백업)")
    if "codex" in a.agents:
        lines.append(f"Codex hook 등록: {d.codex_home / 'hooks.json'} (세션 시작·잠금 그룹을 맨 뒤에 붙임. 다른 그룹은 "
                     "순서도 그대로, 바뀌면 백업)")
    if not d.rules_file:
        lines.append(f"규칙 원본 없음({_source_text(d)}) — 설치는 하고, 첫 규칙이 생기면 판정 시작")
    lines += _unlocked(d, a)
    return lines


def _unlocked(d: Detected, a: Answers) -> List[str]:
    """이 PC 에 있지만 고르지 않은 에이전트: 그 세션은 잠금 hook 이 없어 판정 기준을 고칠 수 있다(계획·마무리에 알린다)."""
    found = {"claude": d.claude, "codex": d.codex}
    return [f"주의: {AGENT_LABEL[x]} 가 이 PC 에 있지만 고르지 않아 {AGENT_LABEL[x]} 세션에는 잠금 hook 이 걸리지 않는다"
            f"(그 세션이 판정 기준을 고칠 수 있다). 그 에이전트를 쓴다면 둘 다를 골라 다시 설치한다"
            for x in AGENT_NAMES if found.get(x) and x not in a.agents]


# ---------------------------------------------------------------- 적용

def _write_config(d: Detected, a: Answers, raw: Optional[bytes], data: dict) -> str:
    path = d.kit / "config.json"
    new = dict(data)  # 다른 키는 그대로 둔다
    new.update({"agents": _ordered(a.agents), "judge_backend": a.judge_backend, "judge_model": a.judge_model})
    if d.codex_exe and d.codex_exe_bundled:  # PATH 에 없고 앱 설치 폴더에만 있을 때만 적는다
        new["codex_exe"] = d.codex_exe
    # hook 은 CODEX_HOME 없이 돌 수 있다: 기본(~/.codex)이 아닌 Codex 폴더에 설치했으면 적어 둬야 그 폴더의 대화·사본을 읽는다.
    # 기본 폴더로 다시 설치하면 옛 값을 지운다
    if "codex" in a.agents and not same_dir(d.codex_home, d.home / ".codex"):
        new["codex_home"] = str(d.codex_home)
    elif "codex" in a.agents:
        new.pop("codex_home", None)
    if raw is not None and new == data:
        return f"config.json: 변경 없음 ({path})"
    return save(path, raw, _encode(new, raw), "config.json")


def copy_hooks(hook_dir: Path) -> str:
    hook_dir.mkdir(parents=True, exist_ok=True)
    names = _hook_names()
    for name in names:
        shutil.copyfile(KIT / "hooks" / name, hook_dir / name)
    return f"hook 복사: {hook_dir} ({', '.join(names)})"


def configure_claude(path: Path, python: str, raw: Optional[bytes], data: dict) -> str:
    before = copy.deepcopy(data)
    hooks = data.setdefault("hooks", {})
    for event, group in claude_groups(python).items():
        _place_claude(hooks, event, group)
    if raw is not None and data == before:  # Claude Code 는 끝 줄바꿈 없이 쓰므로 바이트가 아니라 파싱한 값으로 본다
        return f"settings.json: 변경 없음 ({path})"
    return save(path, raw, _encode(data, raw), "settings.json")


def configure_codex(path: Path, python: str, hook_dir: Path, raw: Optional[bytes], data: dict) -> Tuple[str, bool]:
    """(안내 줄, 이미 있던 우리 등록을 고쳤나)."""
    before = copy.deepcopy(data)
    hooks = data.setdefault("hooks", {})
    changed = False
    for event, group in codex_groups(python, hook_dir).items():
        changed = _place_codex(hooks, event, group) or changed
    if raw is not None and data == before:
        return f"hooks.json: 변경 없음 ({path})", False
    return save(path, raw, _encode(data, raw), "hooks.json"), changed


def _step(notes: List[str], label: str, fn, *args):
    """쓰기 단계 하나. 실패하면 실패 줄을 남기고 다음 단계로 간다(종료 코드 3)."""
    try:
        return fn(*args)
    except OSError as e:
        notes.append(f"{FAIL}{label}: {e}")
        return None


def _left_hooks(d: Detected, a: Answers) -> List[str]:
    """이번에 고르지 않은 에이전트에 rsi hook 등록이 남아 있으면 알린다(자동으로 빼지 않는다)."""
    notes = []
    for agent, path in (("claude", d.claude_dir / "settings.json"), ("codex", d.codex_home / "hooks.json")):
        if agent not in a.agents and _has_ours(path):
            notes.append(f"{AGENT_LABEL[agent]} 를 이번에 고르지 않았지만 {path} 의 rsi hook 등록은 그대로 남는다(그 세션을 열 "
                         f"때도 hook 이 돈다. 대화는 이제 모으지 않는다). {REMOVE_HOW}")
    return notes


def _init_note(d: Detected, python: str) -> List[str]:
    spec = d.kit / "spec"
    if (spec / "rules.json").is_file():
        return []
    py = _ps_command(python) if os.name == "nt" else py_command(python)
    when = "규칙 원본이 생긴 뒤 " if not d.rules_file else ""
    return [f'다음 단계(v1 그대로): {when}{py} "{d.kit / "hooks" / "rsi.py"}" init 을 실행해 {spec / "rules.draft.json"} 을 '
            "만들고, 사람이 에디터로 확인·수정한 뒤 rules.json 으로 이름을 바꾼다"]


def apply(d: Detected, a: Answers, python: str) -> List[str]:
    hook_dir = d.kit / "hooks"
    settings, hooks_json = d.claude_dir / "settings.json", d.codex_home / "hooks.json"
    # 고칠 파일을 먼저 모두 읽는다. 모양이 틀리면 아무것도 쓰기 전에 멈춘다(SetupError → 종료 코드 2)
    cfg = load_object(d.kit / "config.json", "config.json")
    claude_file = load_settings(settings, "settings.json") if "claude" in a.agents else None
    codex_file = load_settings(hooks_json, "hooks.json") if "codex" in a.agents else None
    notes = []  # type: List[str]
    done = [_step(notes, "hook 복사", copy_hooks, hook_dir),
            _step(notes, "config.json 쓰기", _write_config, d, a, *cfg)]
    if claude_file is not None:
        done.append(_step(notes, "settings.json 쓰기", configure_claude, settings, python, *claude_file))
    if codex_file is not None:
        result = _step(notes, "hooks.json 쓰기", configure_codex, hooks_json, python, hook_dir, *codex_file)
        done.append(result[0] if result else None)
        notes.append("Codex hook 신뢰: Codex 앱 설정 > Hooks 에서 이 킷의 hook 2개(세션 시작 rsi.py, 잠금 rsi-guard.py)를 "
                     "신뢰한다. 신뢰하기 전에는 Codex 세션에서 돌지 않는다(대화 모으기·잠금 모두)")
        if result and result[1]:
            notes.append("Codex hook 명령이 바뀌어 그 자리에서 고쳤다: 전에 한 신뢰는 바뀐 명령에 맞지 않으니 Codex 앱 설정 > "
                         "Hooks 에서 다시 신뢰한다")
    for line in done:
        if line:
            print(line)
    notes += _left_hooks(d, a)
    notes += _unlocked(d, a)
    # 채점 도구는 고른 에이전트와 상관없이 판정 hook 이 부른다. 실행 파일이 없으면 판정이 멈춘다
    if a.judge_backend == "claude" and not d.claude_exe:
        notes.append(f"{FAIL}채점 도구가 claude 인데 claude CLI 를 PATH·~/.local/bin 에서 찾지 못함 — 판정을 돌릴 수 없다"
                     "(Claude Code CLI 를 설치하거나 PATH 에 넣은 뒤 다시 실행한다)")
    if a.judge_backend == "codex" and not d.codex_exe:
        notes.append(f"{FAIL}채점 도구가 codex 인데 Codex 실행 파일을 PATH·앱 설치 폴더에서 찾지 못함 — 판정을 돌릴 수 없다"
                     f"(codex 를 설치하거나 {d.kit / 'config.json'} 의 codex_exe 에 경로를 적는다)")
    if not d.rules_file:
        notes.append(f"규칙 원본({_source_text(d)})이 아직 없다 — 설치는 했고, 첫 규칙이 생기면 판정 시작"
                     "(세컨드 브레인 dream·`sb rules import` 가 만든다)")
    if not same_dir(d.home, Path.home()):
        notes.append(f'주의: hook 파일은 {hook_dir} 에 복사했지만(--home) Claude Code 명령은 "$HOME/.rsi-kit/hooks/..." 를 '
                     "가리키고, hook 은 실행될 때 실제 홈의 ~/.rsi-kit 에 기록한다. 시험용 설치가 아니면 --home 없이 다시 "
                     "설치한다")
    active = os.environ.get("CLAUDE_CONFIG_DIR")
    if "claude" in a.agents and active and not same_dir(d.claude_dir, active):
        notes.append(f"주의: CLAUDE_CONFIG_DIR 이 {active} 라서 Claude Code 는 방금 고친 {settings} 를 읽지 않는다. "
                     f'같은 옵션에 --claude-dir "{active}" 를 더해 다시 설치한다')
    old = sorted((d.claude_dir / "hooks").glob("rsi*.py")) if (d.claude_dir / "hooks").is_dir() else []
    if old:
        notes.append(f"옛 hook {d.claude_dir / 'hooks'} 의 rsi*.py({len(old)}개)는 더 쓰지 않는다. 직접 지워도 된다"
                     "(잠금 hook 때문에 에이전트는 못 지운다)")
    notes += _init_note(d, python)
    return notes


# ---------------------------------------------------------------- 빼기

def remove(home: Path, claude_dir: Path, codex_home: Path) -> List[str]:
    """두 에이전트의 rsi hook 등록만 뺀다(바뀔 때만 백업). 두 파일을 먼저 다 읽어 하나라도 모양이 틀리면 아무것도 바꾸지 않는다."""
    settings, hooks_json = claude_dir / "settings.json", codex_home / "hooks.json"
    s_raw, s_data = load_settings(settings, "settings.json")
    h_raw, h_data = load_settings(hooks_json, "hooks.json")
    out = []
    before = copy.deepcopy(s_data)
    _strip(s_data.get("hooks", {}))
    if s_raw is None or s_data == before:
        out.append(f"settings.json: 변경 없음 — rsi hook 등록 없음 ({settings})")
    else:
        out.append(save(settings, s_raw, _encode(s_data, s_raw), "settings.json"))
    before = copy.deepcopy(h_data)
    shifted = _strip(h_data.get("hooks", {}))
    if h_raw is None or h_data == before:
        out.append(f"hooks.json: 변경 없음 — rsi hook 등록 없음 ({hooks_json})")
    else:
        out.append(save(hooks_json, h_raw, _encode(h_data, h_raw), "hooks.json"))
        if shifted:
            out.append("주의: rsi 그룹 뒤에 있던 다른 도구의 hook 그룹 번호가 당겨졌다. 그 도구들의 Codex 신뢰가 풀릴 수 있으니 "
                       "Codex 앱 설정 > Hooks 에서 다시 신뢰한다")
    out.append(f"남긴 것(필요하면 직접 지운다, 자동으로 지우지 않음): {home / '.rsi-kit'} (hooks·config.json·판정 기록)")
    return out


# ---------------------------------------------------------------- 진입

def _parse(argv) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="RSI 킷 설치(대화형)·제거")
    ap.add_argument("action", choices=("install", "remove"))
    ap.add_argument("--yes", action="store_true", help="묻지 않고 기본값으로 진행")
    ap.add_argument("--agents", help="쉼표로: claude,codex (주면 첫 질문을 건너뜀)")
    ap.add_argument("--judge-backend", type=_lower, choices=AGENT_NAMES, help="채점 도구")
    ap.add_argument("--judge-model", help="채점 모델")
    ap.add_argument("--python", default="python", help="hook 을 돌릴 명령(기본 python)")
    ap.add_argument("--home", default=str(Path.home()))
    ap.add_argument("--claude-dir", help="Claude Code 설정 폴더(기본 <home>/.claude)")
    ap.add_argument("--codex-home", help="Codex 폴더(기본 $CODEX_HOME 또는 <home>/.codex)")
    return ap.parse_args(argv)


# 출처: second-brain-kit tools/setup.py 의 _rerun_args (이 킷의 옵션으로)
def _rerun_args(argv, shell: str = "posix") -> str:
    """다시 실행할 옵션(동작 install·remove 는 빼고, 안내가 앞에 install 을 붙인다). 파싱한 결과로 다시 만든다.
    setup.py 기본값과 같은 값은 뺀다. --judge-model 은 안내가 뒤에 붙이므로 뺀다. '-' 로 시작하는 값은 --opt=값 으로 적는다."""
    a = _parse(list(argv))
    home = Path(a.home).expanduser()
    out = ["--yes"] if a.yes else []

    def opt(name: str, value: str) -> List[str]:
        return [f"{name}={value}"] if value.startswith("-") else [name, value]

    if a.python != "python":
        out += opt("--python", a.python)
    if not same_dir(home, Path.home()):
        out += opt("--home", a.home)
    if a.claude_dir and not same_dir(a.claude_dir, home / ".claude"):
        out += opt("--claude-dir", a.claude_dir)
    if a.codex_home:
        out += opt("--codex-home", a.codex_home)
    if _split(a.agents):
        out += ["--agents", ",".join(_split(a.agents))]
    if a.judge_backend:
        out += ["--judge-backend", a.judge_backend]
    return " ".join(_quote(x, shell) for x in out)


# 출처: second-brain-kit tools/setup.py 의 _quote
def _quote(value: str, shell: str) -> str:
    if shell == "posix":
        return shlex.quote(value)
    # Windows PowerShell 5.1 은 '' 인자를 빼고 넘기고, 공백이 든 인자는 "..." 로 감싸기만 한다(끝의 \ 가 닫는 따옴표를
    # \" 로 먹어 뒤 인자까지 삼킨다). 그래서 빈 값은 '""', 공백이 든 값 끝의 \ 는 두 배로 적는다
    if value == "":
        return "'\"\"'"
    if re.fullmatch(r"[A-Za-z0-9_.,:/=\\-]+", value):
        return value
    if re.search(r"\s", value):
        value = re.sub(r"\\+$", lambda m: m.group(0) * 2, value)
    return "'" + value.replace("'", "''") + "'"


# 출처: second-brain-kit tools/setup.py 의 _stdin_state
def _stdin_state() -> str:
    """'tty'(질문할 수 있음), 'closed'(0<&- 처럼 stdin 이 없음 — sys.stdin 이 None), 'pipe'(파일·파이프 등)."""
    if sys.stdin is None:
        return "closed"
    try:
        return "tty" if sys.stdin.isatty() else "pipe"
    except (ValueError, OSError):  # 닫힌 파일
        return "closed"


def _no_model_message(d: Detected, argv) -> str:
    models = f" 고를 수 있는 모델(models_cache.json): {', '.join(d.codex_models)}." if d.codex_models else ""
    return ("채점 도구가 codex 인데 모델이 없습니다." + models + " 같은 명령 끝에 `--judge-model <이름>` 을 붙여 다시 "
            "실행하세요:\n"
            f"  python tools/setup.py install {_rerun_args(argv, 'posix')} --judge-model <이름>\n"
            f"  (PowerShell) python tools/setup.py install {_rerun_args(argv, 'powershell')} --judge-model <이름>\n"
            "  (install.sh 는 같은 옵션 뒤에 --judge-model <이름>, install.ps1 은 -JudgeModel <이름>)\n"
            "아무것도 바꾸지 않았습니다.")


# 출처: second-brain-kit tools/setup.py 의 main (찾기 → 묻기 → 계획 → 적용, 대화형·비대화형 처리)
def main(argv=None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    a = _parse(raw_argv)
    # ~ 는 셸이 펼치지 않을 때도(PowerShell·cmd·CODEX_HOME 값) 홈으로 읽는다. Codex 명령에 쓰므로 절대 경로로 둔다
    home = Path(os.path.abspath(Path(a.home).expanduser()))
    claude = Path(os.path.abspath(Path(a.claude_dir).expanduser())) if a.claude_dir else home / ".claude"
    codex_home = Path(os.path.abspath(Path(a.codex_home or os.environ.get("CODEX_HOME") or home / ".codex").expanduser()))
    if a.action == "remove":
        try:
            lines = remove(home, claude, codex_home)
        except SetupError as e:
            print(e, file=sys.stderr)
            return 2
        for line in lines:
            print(line)
        return 0
    d = detect(home, claude, codex_home, os.environ)
    if not d.vault_ok:  # 세컨드 브레인 킷이 먼저다. 아무것도 바꾸지 않는다
        print(_prereq_message(d))
        return 2
    try:
        defaults = _defaults(d, a)
    except ValueError as e:
        print(e)
        return 2
    stdin = _stdin_state()
    interactive = not a.yes and stdin == "tty"
    answers = None  # type: Optional[Answers]
    if not interactive:
        why = "--yes" if a.yes else ("입력(stdin)이 닫혀 있음" if stdin == "closed" else "입력이 터미널이 아님") \
            + " — 대화형 터미널에서 실행하면 질문이 나옵니다"
        print(f"묻지 않고 기본값으로 진행합니다({why}). "
              "기본값: 플래그 > 이전 ~/.rsi-kit/config.json > 세컨드 브레인 설정 > 찾은 값.")
    else:
        asked = []  # type: List[str]

        def reader(prompt: str) -> str:
            asked.append(prompt)
            return input(prompt)

        try:
            answers = ask(d, reader, defaults)
        except EOFError:
            print()
            if len(asked) > 1:  # 답을 받은 뒤 입력을 끝냈으면(Ctrl+Z·Ctrl+D) 기본값으로 설치하지 않는다
                print("입력이 끝나(EOF) 취소함. 아무것도 바꾸지 않았습니다.")
                return 0
            # 첫 질문부터 EOF: Windows 는 NUL(< NUL, Git Bash </dev/null, 에이전트 도구 셸)도 터미널로 본다
            print("입력을 읽을 수 없어(EOF) 묻지 않고 기본값으로 진행합니다 — 대화형 터미널에서 실행하면 질문이 나옵니다.")
            interactive = False
    if answers is None:
        answers = Answers(defaults["agents"], defaults["judge_backend"], defaults["judge_model"] or "")
    if answers.judge_backend == "codex" and not answers.judge_model:
        print(_no_model_message(d, raw_argv))
        return 2
    print("바뀔 것:")
    for line in plan(d, answers):
        print(f"  - {line}")
    if interactive:
        try:
            go = _yes(input("진행할까요? [Y/n]: "))
        except EOFError:  # 확인을 받지 못했으면 바꾸지 않는다
            print()
            go = False
        if not go:
            print("취소함. 아무것도 바꾸지 않았습니다.")
            return 0
    try:
        notes = apply(d, answers, a.python)
    except SetupError as e:
        print(e, file=sys.stderr)
        return 2
    failures = [n for n in notes if n.startswith(FAIL)]
    print("\n마무리 안내:")
    for note in failures + [n for n in notes if not n.startswith(FAIL)]:
        print(f"  * {note}")
    if failures:
        print(f"\n설치는 끝났지만 {len(failures)}건이 실패했습니다(위 '{FAIL.strip()}' 줄). 고친 뒤 다시 실행하세요.")
        return 3
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    sys.exit(main())
