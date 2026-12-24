"""RSI kit 규칙 사실 목록: 현재 규칙 문구, 채택일(dream 제안 파일), 매일 갱신."""
from __future__ import annotations

import difflib
import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

import rsi_common

BLOCK = re.compile(r"<!--\s*brain:start\s*-->(.*?)<!--\s*brain:end\s*-->", re.S)
RULE_LINE = re.compile(r"^- \[L(\d+)\] (.+)$", re.M)
SOURCE_DREAM = re.compile(r"^\s*source:\s*dream\s*$", re.M)
DESC_LINE = re.compile(r"^description:\s*(.*?)\s*$", re.M)
TYPE_DREAM = re.compile(r"^type:\s*dream\s*$", re.M)
PROPOSAL_HEAD = re.compile(r"^## (\d+)\. (추가|고치기|빼기) · (.+?)(?: · 대상 (.+))?$")
RESULT_HEAD = re.compile(r"^## 처리 결과 \((\d{4}-\d{2}-\d{2})\)")
MEM_SLUG = re.compile(r"memory:\s*([^\s)]+)")
MATCH_THRESHOLD = 0.6


# ---------------------------------------------------------------- 현재 규칙 문구

def read_global_rules(text: str) -> Dict[str, str]:
    """전역 CLAUDE.md 의 brain 블록 안 `- [Lnn] 문구` 줄만."""
    rules: Dict[str, str] = {}
    for block in BLOCK.findall(text.replace("\r\n", "\n")):
        for m in RULE_LINE.finditer(block):
            rules["L" + m.group(1)] = m.group(2).strip()
    return rules


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def read_memory_rules(projects: Path) -> Dict[str, str]:
    """`<projects>/<slug>/memory/*.md` 중 source: dream 인 것. id `<slug>/<file>.md`, 값은 description."""
    rules: Dict[str, str] = {}
    for path in sorted(Path(projects).glob("*/memory/*.md")):
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        head = text[:1500]
        if not SOURCE_DREAM.search(head):
            continue
        m = DESC_LINE.search(head)
        desc = _unquote(m.group(1)) if m else ""
        rules["%s/%s" % (path.parent.parent.name, path.name)] = desc
    return rules


# ---------------------------------------------------------------- 볼트 원본 (99_System/배운 규칙.md)

SOURCE_REL = ("99_System", "배운 규칙.md")
# 출처: second-brain-kit skills/second-brain/scripts/sb_rules.py 의 RULE_RE·SUB_RE·KEY_RE (줄 모양만 읽는다)
_SRC_RULE = re.compile(r"^- \[([LP])(\d{2,})\] (.*)$")
_SRC_SUB = re.compile(r"^(?:\t| {2,})- (이유|적용|출처|file): ?(.*)$")
_SRC_KEY = re.compile(r"^<!-- key: (.+?) -->$")
# Codex 사본: 전역은 `- [L01] 문구`, 프로젝트는 `- [P01] (fe-cf에서만) 문구` (sb_rules.render_codex_region)
_COPY_RULE = re.compile(r"^- \[([LP])(\d{2,})\] (?:\((.+?)에서만\) )?(.*)$")


def source_path(vault: Optional[Path]) -> Optional[Path]:
    return Path(vault).joinpath(*SOURCE_REL) if vault is not None else None


def read_source(vault: Optional[Path]) -> Optional[List[dict]]:
    """원본 규칙 [{"num": "L01"|"P01", "id": rsi id, "text": 문구}]. 원본이 없으면 None.
    id 는 v1 과 같다: 전역 `L01`, 프로젝트 `<key>/<file>` (file 이 없으면 세컨드 브레인 메모리 이름 `dream-P01.md`).
    채점자는 원본을 고치지 않으므로 모르는 줄·frontmatter·형식이 깨진 줄은 건너뛰고 규칙 줄만 읽는다."""
    path = source_path(vault)
    try:
        lines = path.read_bytes().decode("utf-8-sig", errors="replace").splitlines() if path else None
    except OSError:
        lines = None
    if lines is None:
        return None
    i = 0
    if lines and lines[0].strip() == "---":
        # 닫는 --- 가 없으면(Obsidian 에서 지움) frontmatter 를 건너뛰지 않고 처음부터 읽는다: 규칙을 통째로 놓치지 않게
        i = next((n + 1 for n in range(1, len(lines)) if lines[n].strip() == "---"), 0)
    section, key, label = "", "", ""
    found: List[dict] = []
    for line in lines[i:]:
        head = line.strip()  # 제목 뒤에 공백이 붙어도(손으로 고침) 같은 절로 읽는다
        if head == "## 전역":
            section, key, label = "global", "", ""
            continue
        if head.startswith("## 프로젝트 "):
            section, key, label = "project", "", head[len("## 프로젝트 "):].strip()
            continue
        m = _SRC_KEY.match(line)
        if m and section == "project":
            key = m.group(1).strip()
            continue
        m = _SRC_RULE.match(line)
        if m:
            kind = m.group(1)
            if (kind == "L") != (section == "global"):  # 절과 맞지 않는 번호는 읽지 않는다
                found.append({})
                continue
            found.append({"num": kind + m.group(2), "text": m.group(3).strip(), "key": key or label, "file": ""})
            continue
        m = _SRC_SUB.match(line)
        if m and m.group(1) == "file" and found and found[-1]:
            found[-1]["file"] = m.group(2).strip()
    out: List[dict] = []
    for r in found:
        if not r or not r["text"]:
            continue
        if r["num"].startswith("L"):
            rid = r["num"]
        elif r["key"]:
            rid = "%s/%s" % (r["key"], r["file"] or "dream-%s.md" % r["num"])
        else:
            continue  # 프로젝트 이름도 key 도 없으면 어느 메모리인지 모른다
        out.append({"num": r["num"], "id": rid, "text": r["text"]})
    return out


def read_source_rules(vault: Optional[Path]) -> Optional[Dict[str, str]]:
    """{rsi id: 문구}. 원본이 없으면 None."""
    entries = read_source(vault)
    return None if entries is None else {e["id"]: e["text"] for e in entries}


def read_codex_copy(text: str, p_ids: Dict[str, str]) -> Dict[str, str]:
    """Codex AGENTS.md 의 brain 블록 안 규칙 줄. 프로젝트 규칙은 `(…에서만) ` 앞말을 떼고 원본 번호로 rsi id 를 찾는다."""
    rules: Dict[str, str] = {}
    for block in BLOCK.findall(text.replace("\r\n", "\n")):
        for line in block.split("\n"):
            m = _COPY_RULE.match(line)
            if not m:
                continue
            num = m.group(1) + m.group(2)
            rid = num if m.group(1) == "L" else p_ids.get(num)
            if rid:
                rules[rid] = m.group(4).strip()
    return rules


def agent_copy_rules(agent: str, p_ids: Dict[str, str]) -> Dict[str, str]:
    """그 에이전트가 지금 읽는 규칙 사본 {rsi id: 문구}. 파일이 없으면 빈 dict."""
    if agent == "claude":
        try:
            text = (rsi_common.claude_dir() / "CLAUDE.md").read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            text = ""
        rules = read_global_rules(text)
        rules.update(read_memory_rules(rsi_common.claude_dir() / "projects"))
        return rules
    if agent == "codex":
        home = rsi_common.codex_home()
        # 세컨드 브레인이 사본을 쓰는 파일과 같은 파일을 본다: AGENTS.override.md 는 내용이 있을 때만, 없거나 비면 AGENTS.md
        # (출처: second-brain-kit sb_rules.py·codex_setup.py 의 같은 조건)
        override = home / "AGENTS.override.md"
        try:
            path = override if override.is_file() and override.stat().st_size > 0 else home / "AGENTS.md"
            return read_codex_copy(path.read_text(encoding="utf-8-sig", errors="replace"), p_ids)
        except OSError:
            return {}
    return {}


# ---------------------------------------------------------------- dream 제안 파일

def _numbers(segment: str) -> List[int]:
    return [int(n) for n in re.findall(r"(?<![\w\[])(\d+)(?=\s*(?:→|,|\(|$))", segment.strip())]


def _item_info(text: str, slug: Optional[str], key_default: Optional[str] = None) -> Dict[str, str]:
    """항목 하나의 글에서 {직접 id: 동작} 을 만든다."""
    text = text.split(" · ")[0]
    if "삭제" in text:
        action = "delete"
    elif "문구" in text or "수정" in text:
        action = "edit"
    else:
        action = "adopt"
    out: Dict[str, str] = {}
    for n in re.findall(r"\[L(\d+)\]", text):
        out["L" + n] = action
    m = re.search(r"메모리\s+([^\s,·()]+)", text)
    if m:
        name = m.group(1).rstrip(".,")
        if name.endswith(".md"):
            name = name[:-3]
        s = None
        sm = MEM_SLUG.search(text)
        if sm:
            s = sm.group(1)
        s = s or slug
        out[("%s/%s.md" % (s, name)) if s else name + ".md"] = action
    return out


def _parse_result(body: str, slugs: Dict[int, str]) -> dict:
    """처리 결과 절 본문 → {"adopted","rejected","held","direct"} (날짜는 호출한 쪽이 붙인다)."""
    body = body.replace("\r\n", "\n")
    adopted: List[int] = []
    rejected: List[int] = []
    held: List[int] = []
    direct: Dict[str, str] = {}
    direct_n: Dict[str, int] = {}

    for kw, bucket in (("반영", adopted), ("거절", rejected), ("보류", held)):
        for m in re.finditer(kw + r":\s*([^·\n]*)", body):
            seg = m.group(1)
            bucket.extend(_numbers(seg))
            for pm in re.finditer(r"(?<![\w\[])(\d+)\s*\(([^)]*)\)", seg):
                info = _item_info(pm.group(2), slugs.get(int(pm.group(1))))
                direct.update(info)
                direct_n.update({k: int(pm.group(1)) for k in info})

    marks = list(re.finditer(r"(?<![\w\[])(\d+)\s*(→|거절)", body))
    for i, m in enumerate(marks):
        n = int(m.group(1))
        end = marks[i + 1].start() if i + 1 < len(marks) else len(body)
        chunk = body[m.end():end].split("\n")[0]
        if m.group(2) == "거절":
            rejected.append(n)
            continue
        adopted.append(n)
        info = _item_info(chunk, slugs.get(n))
        direct.update(info)
        direct_n.update({k: n for k in info})

    def uniq(values: List[int]) -> List[int]:
        return sorted(set(values))

    return {"adopted": uniq(adopted), "rejected": uniq(rejected), "held": uniq(held), "direct": direct,
            "direct_n": direct_n}


def _parse_dream(text: str, name: str) -> dict:
    proposals: Dict[int, dict] = {}
    slugs: Dict[int, str] = {}
    sections: List[tuple] = []  # (date, body)
    current = None
    cur_kind = None
    body_lines: List[str] = []

    def flush():
        if cur_kind == "result" and current is not None:
            sections.append((current, "\n".join(body_lines)))

    for line in text.replace("\r\n", "\n").split("\n"):
        if line.startswith("## "):
            flush()
            body_lines = []
            cur_kind = None
            current = None
            rm = RESULT_HEAD.match(line)
            pm = PROPOSAL_HEAD.match(line)
            if rm:
                cur_kind, current = "result", rm.group(1)
            elif pm:
                n = int(pm.group(1))
                scope = pm.group(3).strip()
                sm = MEM_SLUG.search(scope)
                if sm:
                    slugs[n] = sm.group(1)
                proposals[n] = {"action": pm.group(2), "target": (pm.group(4) or scope).strip(),
                                "rule": "", "evidence": ""}
                cur_kind, current = "proposal", n
            continue
        if cur_kind == "proposal":
            prop = proposals[current]
            if line.startswith("- 규칙:"):
                prop["rule"] = line[len("- 규칙:"):].strip()
            elif line.startswith("- 근거:"):
                prop["evidence"] = line[len("- 근거:"):].strip()
        elif cur_kind == "result":
            body_lines.append(line)
    flush()

    results = []
    for day, body in sections:
        r = _parse_result(body, slugs)
        r["date"] = day
        results.append(r)
    return {"file": name, "proposals": proposals, "results": results}


def adoption_records(vault: Path) -> List[dict]:
    """볼트 90_Archive·00_Inbox(년/월로 묶어 둔 하위 폴더도)의 `type: dream` 파일마다 제안·처리 결과를 읽는다."""
    records: List[dict] = []
    if vault is None or not Path(vault).is_dir():
        return records
    files: List[Path] = []
    for folder in ("90_Archive", "00_Inbox"):
        files.extend(rsi_common.find_files(Path(vault) / folder, "*dream*.md"))
    for path in files:
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if not TYPE_DREAM.search(text[:600]):
            continue
        records.append(_parse_dream(text, path.name))
    return records


# ---------------------------------------------------------------- 맞추기

def _direct_key_matches(key: str, rid: str) -> bool:
    if key == rid:
        return True
    return "/" in rid and "/" not in key and rid.endswith("/" + key)


def match_adoptions(rules: Dict[str, str], records: List[dict]) -> Dict[str, dict]:
    events = []  # (date, file, key, action)
    for rec in records:
        for res in rec["results"]:
            for key, action in res["direct"].items():
                n = res.get("direct_n", {}).get(key)
                evidence = (rec["proposals"].get(n) or {}).get("evidence", "") if n is not None else ""
                events.append((res["date"], evidence, key, action))
    events.sort(key=lambda e: e[0])

    candidates = []  # (date, file, rule text)
    for rec in records:
        for res in rec["results"]:
            for n in res["adopted"]:
                prop = rec["proposals"].get(n)
                if prop and prop["action"] in ("추가", "고치기") and prop["rule"] and prop["rule"] != "(뺌)":
                    candidates.append((res["date"], prop.get("evidence", ""), prop["rule"]))

    out: Dict[str, dict] = {}
    for rid, text in rules.items():
        evs = [e for e in events if _direct_key_matches(e[2], rid)]
        live = [e for e in evs if e[3] != "delete"]
        if live:
            out[rid] = {"adopted": live[0][0], "origin": live[0][1], "match": "direct",
                        "edits": sorted({e[0] for e in live if e[3] == "edit"})}
            continue
        best, best_ratio = None, 0.0
        for cand in candidates:
            ratio = difflib.SequenceMatcher(None, cand[2], text).ratio()
            if ratio >= MATCH_THRESHOLD and ratio > best_ratio:
                best, best_ratio = cand, ratio
        if best:
            out[rid] = {"adopted": best[0], "origin": best[1], "match": "text", "edits": []}
        else:
            out[rid] = {"adopted": None, "origin": "", "match": "unknown", "edits": []}
    return out


# ---------------------------------------------------------------- 사실 목록 갱신

def _text_since(adoption: dict, default: str) -> str:
    edits = adoption.get("edits") or []
    return edits[-1] if edits else (adoption.get("adopted") or default)


RESTORE_DAYS = 7  # 이 기간 안에 같은 문구로 돌아온 규칙은 '잠깐 사라짐'으로 보고 날짜를 이어 쓴다


def _recent(removed: str, day: date) -> bool:
    try:
        return (day - date.fromisoformat(str(removed)[:10])).days <= RESTORE_DAYS
    except ValueError:
        return False


def _mark_agents(entry: dict, copies: Optional[Dict[str, Dict[str, str]]], iso: str, created: bool = False) -> None:
    """since_by_agent[에이전트] = 그 에이전트 사본에 원본과 같은 문구가 처음 보인 날. 한 번 적으면 문구가 바뀔 때까지 둔다.
    사본에서 잠깐 빠져도 지우지 않는다(동기화 전 하루쯤 어긋나는 일로 판정 기간을 다시 시작하지 않게).
    처음 만든 항목이고 Claude 사본에 이미 그 문구가 있으면 Claude 는 문구 적용일(text_since)부터 센다: CLAUDE.md 는 v1 때부터
    채택한 날 바로 바뀌어 왔다(v1 과 같은 기간). Codex 사본은 그런 이력이 없어 처음 보인 날부터 센다."""
    if copies is None:
        return
    since = entry.setdefault("since_by_agent", {})
    for agent, copy in copies.items():
        if agent not in since and copy.get(entry["id"]) == entry["text"]:
            since[agent] = (entry.get("text_since") or iso) if created and agent == "claude" else iso


def update_registry(reg: dict, rules: Dict[str, str], day: date, adoptions: dict,
                    copies: Optional[Dict[str, Dict[str, str]]] = None) -> List[str]:
    """reg["rules"] 를 현재 rules(원본 문구)에 맞춘다. 새로 생기거나 문구가 바뀌거나 사라진 id 를 돌려준다.
    copies({에이전트: {id: 사본 문구}})를 주면 에이전트별 적용일(since_by_agent)도 적는다."""
    iso = day.isoformat()
    entries = reg.setdefault("rules", {})
    changed: List[str] = []
    for rid, text in rules.items():
        ad = adoptions.get(rid) or {}
        entry = entries.get(rid)
        if entry is not None and entry.get("removed") and entry.get("text") == text and _recent(entry["removed"], day):
            # 잠깐 사라졌다 같은 문구로 돌아옴(원본을 손으로 고치다 형식이 깨짐·동기화 중 반쯤 쓴 파일): 날짜를 이어 쓴다.
            # 그러지 않으면 판정 기간이 처음부터 다시 시작해 몇 주씩 '판단 불가'가 된다
            entry["removed"] = None
            changed.append(rid)
        if entry is None or entry.get("removed"):
            entries[rid] = entry = {
                "id": rid, "text": text, "adopted": ad.get("adopted") or iso,
                "text_since": _text_since(ad, iso), "origin": ad.get("origin", ""),
                "removed": None, "match": ad.get("match", "unknown"), "since_by_agent": {},
            }
            changed.append(rid)
            _mark_agents(entry, copies, iso, created=True)
            continue
        if "since_by_agent" not in entry and copies is not None:
            # 범용화 전(v1) 항목: Claude 는 지금까지처럼 문구 적용일부터 센다. 다른 에이전트는 처음 보인 날부터
            entry["since_by_agent"] = {"claude": entry.get("text_since") or iso} if "claude" in copies else {}
        if entry.get("text") != text:
            entry["text"] = text
            entry["text_since"] = iso
            entry["since_by_agent"] = {}  # 새 문구는 사본마다 다시 처음 보인 날부터
            changed.append(rid)
        _mark_agents(entry, copies, iso)
        if ad.get("adopted") and (entry.get("match") == "unknown" or not entry.get("adopted")):
            entry["adopted"] = ad["adopted"]
            entry["origin"] = ad.get("origin", "")
            entry["match"] = ad.get("match", entry.get("match"))
    for rid, entry in entries.items():
        if rid not in rules and not entry.get("removed"):
            entry["removed"] = iso
            changed.append(rid)
    reg["updated"] = rsi_common.now().isoformat(timespec="seconds")
    return changed


def _registry_path() -> Path:
    return rsi_common.kit_dir() / "registry.json"


def load_registry() -> dict:
    reg = rsi_common.load_json(_registry_path(), None)
    if not isinstance(reg, dict) or not isinstance(reg.get("rules"), dict):
        return {"rules": {}, "updated": None}
    reg.setdefault("updated", None)
    return reg


def save_registry(reg: dict) -> None:
    rsi_common.save_json(_registry_path(), reg)
