"""RSI kit 공통 모듈: 경로, 원자적 쓰기, jsonl, 비밀정보 거르기, 로그, 분리 실행."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any, List, Optional

CREATE_NO_WINDOW = 0x08000000


# ---------------------------------------------------------------- 경로 (부를 때마다 환경 변수를 읽는다)

def kit_dir() -> Path:
    raw = os.environ.get("RSI_KIT_HOME")
    return Path(raw) if raw else Path.home() / ".rsi-kit"


def claude_dir() -> Path:
    raw = os.environ.get("RSI_CLAUDE_DIR")
    return Path(raw) if raw else Path.home() / ".claude"


def codex_home() -> Path:
    """RSI_CODEX_HOME > CODEX_HOME > 설치가 적은 codex_home(--codex-home) > ~/.codex."""
    raw = os.environ.get("RSI_CODEX_HOME") or os.environ.get("CODEX_HOME")
    if not raw:
        saved = load_json(kit_dir() / "config.json", {})
        raw = saved.get("codex_home") if isinstance(saved, dict) and isinstance(saved.get("codex_home"), str) else None
    return Path(raw).expanduser() if raw else Path.home() / ".codex"


# ---------------------------------------------------------------- 설정 (~/.rsi-kit/config.json, 설치가 쓴다)

AGENTS = ("claude", "codex")


def config() -> dict:
    """agents·judge_backend·judge_model·codex_exe. 없거나 잘못된 값은 기본값으로 읽는다.
    채점 모델 기본값은 claude 일 때만 haiku 다. codex 인데 모델이 없으면 None 이고, 부르는 쪽이 알린다."""
    raw = load_json(kit_dir() / "config.json", {})
    raw = raw if isinstance(raw, dict) else {}
    agents = raw.get("agents")
    picked = [a for a in AGENTS if isinstance(agents, list) and a in agents]  # 아는 이름만, 중복 없이, 정한 순서로
    backend = raw.get("judge_backend") if raw.get("judge_backend") in AGENTS else "claude"
    model = raw.get("judge_model")
    model = model.strip() if isinstance(model, str) and model.strip() else ("haiku" if backend == "claude" else None)
    exe = raw.get("codex_exe")
    return {"agents": picked or ["claude"], "judge_backend": backend, "judge_model": model,
            "codex_exe": exe.strip() if isinstance(exe, str) and exe.strip() else None}


# 출처: second-brain-kit hooks/brain_common.py 의 _which (그대로 복사)
def which(name: str) -> Optional[str]:
    """shutil.which 에서 드라이브까지 적힌 절대 경로만 받는다. Windows 는 현재 폴더와 상대 PATH 항목도 봐서, 명령을 친 저장소에 든
    claude.cmd 같은 파일이 실행될 수 있다."""
    def full(path):
        return os.path.isabs(path) and bool(os.path.splitdrive(path)[0])
    found = shutil.which(name)
    if os.name != "nt" or not found or full(found):
        return found
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        for ext in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep):
            path = os.path.join(folder.strip('"'), name + ext)
            if full(path) and os.path.isfile(path):
                return path
    return None


# 출처: second-brain-kit hooks/brain_common.py 의 codex_exe (설정을 이 킷 config 로 바꿈)
def codex_exe() -> Optional[str]:
    """codex 실행 파일: 설정 > PATH > Windows 앱 설치 폴더의 가장 최근 버전. 없으면 None."""
    configured = config()["codex_exe"]
    if configured and Path(configured).expanduser().is_file():
        return str(Path(configured).expanduser())
    found = which("codex")
    if found:
        return found
    local = os.environ.get("LOCALAPPDATA")
    if os.name == "nt" and local:
        builds = sorted((Path(local) / "OpenAI" / "Codex" / "bin").glob("*/codex.exe"),
                        key=lambda p: p.stat().st_mtime, reverse=True)
        if builds:
            return str(builds[0])
    return None


def _second_brain_config() -> dict:
    home = os.environ.get("SECOND_BRAIN_HOME")
    base = Path(home) if home else Path.home() / ".second-brain"
    cfg = load_json(base / "config.json", {})
    return cfg if isinstance(cfg, dict) else {}


def vault_dir() -> Optional[Path]:
    """BRAIN_DIR > SECOND_BRAIN > second-brain config.json 의 vault. 없으면 None."""
    raw = os.environ.get("BRAIN_DIR") or os.environ.get("SECOND_BRAIN") or _second_brain_config().get("vault")
    return Path(raw) if raw else None


def journal_exclude() -> List[str]:
    value = _second_brain_config().get("journal_exclude")
    return [str(v) for v in value] if isinstance(value, list) else []


# ---------------------------------------------------------------- 시간

def now() -> datetime:
    return datetime.now().astimezone()


def today() -> date:
    return now().date()


# ---------------------------------------------------------------- 파일 입출력

def atomic_write(path: Path, text: str) -> None:
    """UTF-8(BOM 없음)·LF 로 임시 파일에 쓴 뒤 os.replace 로 바꾼다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.replace("\r\n", "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, obj: Any) -> None:
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def read_jsonl(path: Path) -> List[dict]:
    try:
        # splitlines 는 U+2028 등 JSON 문자열 안의 글자에서도 끊으므로 \n 에서만 나눈다
        lines = Path(path).read_text(encoding="utf-8-sig").split("\n")
    except OSError:
        return []
    rows = []
    for line in lines:
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def append_jsonl(path: Path, rows: List[dict]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    with open(path, "ab") as f:
        f.write(data)


# 출처: second-brain-kit hooks/brain_common.py 의 find_files (그대로 복사)
def find_files(folder: Path, pattern: str) -> List[Path]:
    """folder 와 하위 폴더에서 이름이 pattern 인 파일(이름순). 링크를 거쳐 닿는 것은 뺀다: 볼트 밖 파일을 읽거나 고치지 않게."""
    def key(path):
        return os.path.normcase(os.path.realpath(path))
    root, out = os.path.realpath(folder), []
    try:
        for p in folder.rglob(pattern):
            if key(p) == os.path.normcase(os.path.join(root, os.path.relpath(p, folder))):
                out.append(p)
    except OSError:
        pass
    return sorted(out, key=lambda p: p.name)


# ---------------------------------------------------------------- 비밀정보 거르기
# 출처: second-brain-kit hooks/brain_common.py 의 _SECRET_VALUE, SECRET_EXTRA, SECRET (그대로 복사. 그쪽을 고치면 여기도 고친다)

# 설명 글("비밀번호를 바꿨다", "암호를 SHA256 으로")은 남기도록, 값은 영문+숫자·기호가 섞인 6자 이상이나 숫자 4자리 이상만 본다.
_SECRET_VALUE = (r"[\"'`]?(?:(?![$%<{\[(])"
                 r"(?!(?:hmac[-_]?)?(?:sha|aes|rsa|md|pbkdf|argon|utf|base)[-_]?\d+(?:id|[-_](?:gcm|cbc|ctr|ecb|\d+))*(?![0-9a-z!@#$%^&*_\-]))"
                 r"(?=[!-~]*[a-z])(?=[!-~]*[\d!@#$%^&*])[!-~]{6,}"
                 r"|\d{4,}(?![!-~]|\s*(?:자|년|월|일|개|건|번|회|차|분|초|명)))")
SECRET_EXTRA = (
    r"(?:비밀번호|비번|패스워드|암호)\s*(?:은|는|이|가|을|를)?\s*[:=]?\s*" + _SECRET_VALUE
    + r"|(?<![0-9a-z_])(?:password|passwd|passphrase|pwd|pw)[\"']?\s*(?:[:=]|\b(?:is|was)\b)\s*" + _SECRET_VALUE
    + r"|(?:app[_-]?key|app[_-]?secret|access[_-]?key|(?:access|refresh)[_-]?token|client[_-]?secret)[\"']?\s*[:=]\s*"
    + _SECRET_VALUE
    + r"|(?<![0-9a-z_/])sa\s*/\s*" + _SECRET_VALUE  # SQL Server 'sa / 비밀번호'
    + r"|\bbearer\s+(?=[0-9a-z._\-]*\d)[0-9a-z._\-]{16,}"
    r"|\b[a-z][a-z0-9+.\-]*://:[^\s@/]+@"  # 사용자 이름 없는 접속 주소(redis://:비밀번호@서버)
    r"|(?<![0-9a-z_])github_pat_[0-9a-z_]{20,}|(?-i:(?<![0-9A-Za-z_\-])AIza[0-9A-Za-z_\-]{30,})"
    r"|(?<!\d)\d{8,10}:[0-9a-z_\-]{30,}"  # Telegram 봇
)
SECRET = re.compile(
    # 값 안에 , ; 따옴표가 있어도 끝까지 지운다. 바로 뒤가 = 나 : 면 다음 항목(…;Database=x)이라 남긴다
    r"(?i)(password|passwd|pwd|비밀번호|비번|api[_-]?key|secret|token|토큰)[\"']?\s*[:=]\s*[\"']?[^\s\"',;]{4,}"
    r"(?:[,;'\"][^\s\"',;=:]{2,}(?=[\s\"',;]|$))*"
    r"|(?-i:\b[A-Z0-9_]*(?:PASS|PASSWORD|PWD|SECRET|TOKEN|API_?KEY)[A-Z0-9_]*\s*=\s*\S+)"
    r"|(?:비밀번호|비번|패스워드)\s*(?:은|는|이|가|:)?\s*\S{4,}"
    r"|(?-i:\s-P\s+\S+)"  # sqlcmd/mysql 의 -P <비밀번호>
    # gl*- 토큰은 인스턴스 접두어(회사-glpat-…)가 붙을 수 있어 경계 없이 잡는다
    r"|gl(?:pat|dt|rt|cbt|ptt)-[0-9A-Za-z_\-]{10,}"
    # 나머지 키 모양은 단어 중간(예: feedback-ask-...)의 sk- 를 지우지 않게 앞 글자가 영문·숫자·_·- 가 아닐 때만 잡는다.
    # 단 JSON 이스케이프(백슬래시 n·t·r, 백슬래시 u 네 자리)나 URL 인코딩(%3D) 바로 뒤는 붙여 넣은 JSON·URL 이라 잡는다.
    # (?-i: 는 대소문자 무시가 켈빈 기호(U+212A) 같은 비ASCII 글자를 영문으로 치지 않게 한다. sb.py 의 SECRET 과 같은 규칙
    r"|(?:(?-i:(?<![0-9A-Za-z_\-]))|(?<=\\[nrt])|(?<=\\u[0-9A-Fa-f]{4})|(?<=%[0-9A-Fa-f]{2}))"
    r"(?:gh[pousr]_[0-9A-Za-z]{20,}|sk-[0-9A-Za-z_\-]{20,}|AKIA[0-9A-Z]{16})"
    r"|eyJ[0-9A-Za-z_\-]{10,}\.[0-9A-Za-z_\-]{10,}\.[0-9A-Za-z_\-]*"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"
    r"|\b(?:server|data source|user id|uid|initial catalog)\s*=\s*[^;\s]+"
    r"|jdbc:[^\s'\"]+|bearer\s+[0-9A-Za-z._\-]{10,}|\b[a-z][a-z0-9+.\-]*://[^\s:/@]+:[^\s@/]+@"
    r"|\b\d{4}[- ]?\d{4,6}[- ]?\d{4,5}(?:[- ]?\d{4})?\b"  # 카드번호(15·16자리)
    r"|\b\d{6}-?[1-4]\d{6}\b|\b\d{3}-\d{2}-\d{5}\b|\b01[016789]-?\d{3,4}-?\d{4}\b"
    r"|" + SECRET_EXTRA
)


def scrub(text: str) -> str:
    return SECRET.sub("[비밀정보 제거됨]", text)


# ---------------------------------------------------------------- 로그

def log(message: str) -> None:
    try:
        path = kit_dir() / "rsi.log"  # hooks 폴더 밖: 잠금 hook 이 hooks/rsi* 를 지키므로 로그는 따로 둔다
        path.parent.mkdir(parents=True, exist_ok=True)
        line = "%s [%d] %s\n" % (now().strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), message)
        with open(path, "ab") as f:
            f.write(line.encode("utf-8", "replace"))  # 짝 없는 서로게이트는 ? 로(로그가 예외를 내지 않게)
    except OSError:
        pass


# ---------------------------------------------------------------- 분리 실행

def spawn_background(script: Path, *args: str) -> None:
    """호출한 쪽이 바로 끝나도록 일을 떼어 낸 프로세스에서 돌린다 (second-brain-kit 과 같은 플래그)."""
    cmd = [sys.executable, str(script), *args]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
              close_fds=True, cwd=tempfile.gettempdir())
    if os.name != "nt":
        subprocess.Popen(cmd, start_new_session=True, **kw)
        return
    flags = 0x00000008 | 0x00000200 | CREATE_NO_WINDOW  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    error = None
    for breakaway in (0x01000000, 0):  # CREATE_BREAKAWAY_FROM_JOB: 막혀 있으면 없이 재시도
        try:
            subprocess.Popen(cmd, creationflags=flags | breakaway, **kw)
            return
        except OSError as e:
            error = e
    raise error
