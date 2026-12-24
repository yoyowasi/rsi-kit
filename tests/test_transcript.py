import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

import rsi_judge  # noqa: E402
import rsi_transcript  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"


def sha1(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def jl(*objs):
    return "".join((o if isinstance(o, str) else json.dumps(o, ensure_ascii=False)) + "\n" for o in objs)


def user(ts, content, cwd="C:\\dev\\Study", **kw):
    d = {"type": "user", "timestamp": ts, "cwd": cwd, "message": {"role": "user", "content": content}}
    d.update(kw)
    return d


def asst(ts, blocks, cwd="C:\\dev\\Study"):
    return {"type": "assistant", "timestamp": ts, "cwd": cwd, "message": {"role": "assistant", "content": blocks}}


class TranscriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.kit, self.claude, self.sb = root / "kit", root / "claude", root / "sb"
        for p in (self.kit, self.claude, self.sb):
            p.mkdir()
        patcher = mock.patch.dict(os.environ, {
            "RSI_KIT_HOME": str(self.kit), "RSI_CLAUDE_DIR": str(self.claude),
            "SECOND_BRAIN_HOME": str(self.sb)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def put_session(self, project, name, text):
        path = self.claude / "projects" / project / (name + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_parse_basic(self):
        ex, cwd = rsi_transcript.parse_transcript(FIX / "session_a.jsonl")
        self.assertEqual([e["u"][:4] for e in ex], ["첫 질문", "아니 그", ""])
        self.assertEqual(ex[1]["tools"], [{"name": "Bash", "arg": "gh pr merge 12"}])
        self.assertTrue(ex[1]["a_tail"].endswith("머지했어요."))
        self.assertEqual(cwd, "C:\\dev\\Study")
        self.assertEqual(ex[0]["project"], "Study")
        self.assertEqual(ex[0]["session"], "session_a")
        self.assertNotIn("system-reminder", ex[0]["u"])
        self.assertEqual(ex[0]["tools"], [])
        self.assertRegex(ex[2]["id"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z:end:[0-9a-f]{8}$")
        self.assertEqual(ex[2]["tools"], [{"name": "Edit", "arg": "C:/dev/Study/a.py"},
                                          {"name": "Read", "arg": ""}])
        expected = datetime.fromisoformat("2026-11-23T04:24:41+00:00").astimezone().isoformat()
        self.assertEqual(ex[1]["ts"], expected)
        # id 는 세션과 시간대에 기대지 않는다: 원래 UTC 시각 + 사람 말 해시
        self.assertEqual(ex[1]["id"], "2026-11-23T04:24:41Z:" + sha1(ex[1]["u"]))

    def test_ids_ignore_session_so_copies_dedupe(self):
        # 재개·포크한 세션은 같은 사람 말(같은 시각·글)을 새 세션 파일에 다시 담는다. 발췌는 하나만 남는다.
        same = user("2026-11-20T01:00:30.123Z", "체크 안 보고 병합했네")
        self.put_session("C--dev-Study", "aaaaaaaa", jl(user("2026-11-20T01:00:00Z", "PR 병합해줘"), same))
        self.put_session("C--dev-Study", "bbbbbbbb", jl(user("2026-11-20T01:00:00Z", "PR 병합해줘"), same,
                                                         user("2026-11-21T02:00:00Z", "새 말")))
        rows = rsi_transcript.collect(0)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rsi_transcript.store_excerpts(rows), 3)
        self.assertEqual(rsi_transcript.store_excerpts(rows), 0)
        stored = rsi_transcript.load_excerpts(date(2000, 1, 1))
        dup = [e for e in stored if e["u"] == "체크 안 보고 병합했네"]
        self.assertEqual(len(dup), 1)
        self.assertEqual(dup[0]["session"], "aaaaaaaa")  # 먼저 본 것을 남긴다
        self.assertEqual(dup[0]["id"], "2026-11-20T01:00:30.123000Z:" + sha1("체크 안 보고 병합했네"))
        # 모델이 그 말을 교정으로 보면: 세션 1개 → 관찰(재발 아님)
        js = [{"excerpt": e["id"], "rule": "L06", "opportunity": "yes", "correction": "yes", "quote": "",
               "judge_hash": "h"} for e in stored if e["u"] == "체크 안 보고 병합했네"]
        rule = {"type": "restraint", "no_exceptions": True, "enforce": "pretooluse",
                "opportunity": {"kind": "llm", "when": "병합"}, "correction": "c", "enforced_by": None}
        th = {"recur_sessions": 2, "kept_opportunity_sessions": 5}
        v = rsi_judge.rule_verdict("L06", rule, {"text_since": "2026-11-01"}, js, stored, th)
        self.assertEqual((v["correction_sessions"], v["verdict"]), (1, "관찰"))

    def test_injected_blocks_stripped(self):
        text = jl(
            user("2026-11-23T04:00:00Z", "<side-sessions-event>세션 a 끝남</side-sessions-event>"),
            user("2026-11-23T04:00:01Z", "<task-notification>\n<task-id>1</task-id>\n</task-notification>"),
            user("2026-11-23T04:00:02Z", '<cross-session-message from="s2" kind="peer">안녕</cross-session-message>'),
            user("2026-11-23T04:00:03Z", [{"type": "text", "text":
                                           "<artifact-view-context>\n보는 중\n</artifact-view-context>진짜 말"}]),
            user("2026-11-23T04:00:04Z", "<ci-monitor-event>ci 실패</ci-monitor-event>\n끝 말"),
        )
        ex, _ = rsi_transcript.parse_transcript(self.put_session("p", "s8", text))
        self.assertEqual([e["u"] for e in ex], ["진짜 말", "끝 말"])

    def test_collect_skips_scratchpad_cwd(self):
        pad = "C:\\Users\\u\\AppData\\Local\\Temp\\claude\\x\\scratchpad\\work"
        self.put_session("C--dev-Study", "s1", jl(user("2026-11-23T04:00:00Z", "질문", cwd=pad)))
        self.assertEqual(rsi_transcript.collect(0), [])
        self.put_session("C--dev-Study", "s2", jl(user("2026-11-23T04:00:00Z", "질문 둘")))
        self.assertEqual([r["u"] for r in rsi_transcript.collect(0)], ["질문 둘"])

    def test_non_human_skipped(self):
        # 사이드체인 도구(rm -rf)·isMeta·origin 알림·tool_result 줄은 발췌가 아니고 tools 에도 없다.
        ex, _ = rsi_transcript.parse_transcript(FIX / "session_a.jsonl")
        self.assertEqual(len(ex), 3)
        joined = json.dumps(ex, ensure_ascii=False)
        for bad in ("메타 줄", "task-notification", "rm -rf"):
            self.assertNotIn(bad, joined)

    def test_midturn_words_are_human_words(self):
        # 작업 중에 끼어들어 친 말은 user 줄이 아니라 attachment(queued_command)로만 남는다. 교정이 많이 나오는 자리다.
        def queued(prompt, kind="human", mode="prompt", meta=False, **extra):
            a = {"type": "queued_command", "prompt": prompt, "commandMode": mode, "isMeta": meta}
            a.update({"origin": {"kind": kind}} if kind else {})
            return dict({"type": "attachment", "attachment": a, "timestamp": "2026-12-01T00:02:00Z", "cwd": "C:\\dev\\Study"}, **extra)
        edit = {"type": "tool_use", "name": "Edit", "input": {"file_path": "a.md"}}
        path = self.put_session("C--dev-Study", "mid", jl(
            user("2026-12-01T00:00:00Z", "표를 만들어줘"),
            asst("2026-12-01T00:01:00Z", [{"type": "text", "text": "표로 만들고 있습니다."}, edit]),
            queued("끝났다", "task-notification", "task-notification"), queued("다른 세션 말", "peer"),
            queued("<ci-monitor-event>자동</ci-monitor-event>", None), queued("하위 에이전트", isSidechain=True),
            queued("ls -al", mode="bash"), queued("앱이 붙인 글", meta=True),
            queued([{"type": "text", "text": "아니 표 말고 목록으로"}]),
            asst("2026-12-01T00:03:00Z", [{"type": "text", "text": "바꿨습니다."}])))
        ex, _ = rsi_transcript.parse_transcript(path)
        self.assertEqual([e["u"] for e in ex], ["표를 만들어줘", "아니 표 말고 목록으로"])
        self.assertEqual(ex[1]["a_tail"], "표로 만들고 있습니다.")
        self.assertEqual(ex[1]["tools"], [{"name": "Edit", "arg": "a.md"}])
        self.assertEqual(ex[1]["id"], "2026-12-01T00:02:00Z:" + sha1("아니 표 말고 목록으로"))

    def test_secrets_cut_in_the_middle_are_masked(self):
        # 끝 300자(말은 앞 1500자, 명령은 앞 200자) 경계가 값 가운데에 걸려도 조각이 남지 않는다
        key = "sk-ant-oat01-" + "Zq9x" * 24
        jwt = "eyJ" + "hbGc" * 12 + "." + "eyJz" * 20 + "." + "Zq9x" * 12
        run = {"type": "tool_use", "name": "Bash", "input": {"command": "x" * 150 + " " + jwt}}
        path = self.put_session("C--dev-Study", "cut", jl(
            user("2026-12-01T00:00:00Z", "가" * 1400 + " " + jwt),
            asst("2026-12-01T00:01:00Z", [{"type": "text", "text": "키는 " + key + " " + "나" * 250}, run]),
            user("2026-12-01T00:02:00Z", "확인"),
            asst("2026-12-01T00:03:00Z", [{"type": "text", "text": "비밀번호는 Abcd1234!xyz " + "다" * 290}]),
            user("2026-12-01T00:04:00Z", "끝")))
        ex, _ = rsi_transcript.parse_transcript(path)
        stored = json.dumps(ex, ensure_ascii=False)
        for piece in ("Zq9x", "eyJz", "hbGc", "1234!xyz", "!xyz"):
            self.assertNotIn(piece, stored)
        self.assertEqual([len(e["u"]) <= 1500 and len(e["a_tail"]) <= 300 for e in ex], [True] * 3)
        self.assertTrue(ex[1]["a_tail"].endswith("나" * 250))

    def test_broken_lines_skipped(self):
        text = jl(
            "{깨진",
            user("2026-11-23T04:00:00Z", "앞 질문"),
            user("2026-11-23T04:00:01Z", [{"type": "tool_result", "content": "y" * 200000}]),
            '{"type":"user","timestamp":"2026-11-23T04:00:02Z","message":{"content":"\\ud83d 서로게이트"}}',
            "[1, 2]",
            user("2026-11-23T04:00:03Z", "뒤 질문"),
        )
        path = self.put_session("p", "s1", text)
        ex, _ = rsi_transcript.parse_transcript(path)
        self.assertEqual([e["u"][-2:] for e in ex], ["질문", "이트", "질문"])
        json.dumps(ex, ensure_ascii=False).encode("utf-8")  # 서로게이트가 남았으면 여기서 예외

    def test_unicode_line_separators_kept(self):
        sep = chr(0x2028) + chr(0x85) + chr(0x0b)
        text = jl(user("2026-11-23T04:00:00Z", "앞" + sep + "뒤"))
        path = self.put_session("p", "s5", text)
        ex, _ = rsi_transcript.parse_transcript(path)
        self.assertEqual([e["u"] for e in ex], ["앞" + sep + "뒤"])
        self.assertEqual(rsi_transcript.store_excerpts(ex), 1)
        self.assertEqual(rsi_transcript.store_excerpts(ex), 0)

    def test_surrogate_in_tool_name_and_cwd(self):
        bs = chr(92)  # JSON 이스케이프용 백슬래시
        lone = bs + "ud83d"
        text = ('{"type":"assistant","timestamp":"2026-11-23T04:00:00Z","cwd":"C:' + bs + bs + 'd' + bs + bs + lone
                + '","message":{"content":[{"type":"tool_use","name":"X' + lone + '","input":{}}]}}\n')
        ex, cwd = rsi_transcript.parse_transcript(self.put_session("p", "s6", text))
        json.dumps(ex, ensure_ascii=False).encode("utf-8")
        cwd.encode("utf-8")
        self.assertEqual(rsi_transcript.store_excerpts(ex), 1)

    def test_deeply_nested_line_skipped(self):
        deep = "[" * 100000 + "]" * 100000
        text = deep + "\n" + jl(user("2026-11-23T04:00:00Z", "질문"))
        ex, _ = rsi_transcript.parse_transcript(self.put_session("p", "s7", text))
        self.assertEqual([e["u"] for e in ex], ["질문"])
        self.assertEqual(len(rsi_transcript.collect(0)), 1)

    def test_limits_and_project_fallback(self):
        long_u = "가" * 3000
        text = jl({"type": "assistant", "timestamp": "2026-11-23T04:00:00Z",
                   "message": {"content": [{"type": "text", "text": "나" * 500}]}},
                  {"type": "user", "timestamp": "2026-11-23T04:00:01Z", "message": {"content": long_u}},
                  asst("2026-11-23T04:00:02Z", [{"type": "tool_use", "name": "PowerShell",
                                                  "input": {"command": "x" * 500}}]))
        ex, cwd = rsi_transcript.parse_transcript(self.put_session("p", "s2", text))
        self.assertEqual(len(ex[0]["u"]), 1500)
        self.assertEqual(len(ex[0]["a_tail"]), 300)
        self.assertEqual(len(ex[1]["tools"][0]["arg"]), 200)

    def test_project_name_without_cwd(self):
        text = jl({"type": "user", "timestamp": "2026-11-23T04:00:01Z", "message": {"content": "질문"}})
        ex, cwd = rsi_transcript.parse_transcript(self.put_session("p", "s3", text))
        self.assertIsNone(cwd)
        self.assertEqual(ex[0]["project"], "폴더 없음")

    def test_collect_skips_excluded(self):
        excluded = self.sb / "excluded"
        (self.sb / "config.json").write_text(json.dumps({"journal_exclude": [str(excluded)]}), encoding="utf-8")
        ok = jl(user("2026-11-23T04:00:00Z", "정상 질문"))
        self.put_session("scratchpad-x", "s1", ok)
        self.put_session("p1", "s2", jl(user("2026-11-23T04:00:00Z", "질문", cwd=str(excluded / "sub"))))
        self.put_session("p2", "s3", jl(user("2026-11-23T04:00:00Z",
                                             "This is an automated run of a scheduled task")))
        self.assertEqual(rsi_transcript.collect(0), [])
        self.put_session("p3", "s4", ok)
        rows = rsi_transcript.collect(0)
        self.assertEqual([r["u"] for r in rows], ["정상 질문"])

    def test_collect_respects_since(self):
        self.put_session("p", "s1", jl(user("2026-11-23T04:00:00Z", "질문")))
        self.assertEqual(rsi_transcript.collect(10 ** 11), [])

    def test_store_dedupes(self):
        ex, _ = rsi_transcript.parse_transcript(FIX / "session_a.jsonl")
        self.assertEqual(rsi_transcript.store_excerpts(ex), 3)
        self.assertEqual(rsi_transcript.store_excerpts(ex), 0)
        files = list((self.kit / "excerpts").glob("*.jsonl"))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].stem, ex[0]["ts"][:7])

    def test_store_keeps_existing_lines(self):
        ex, _ = rsi_transcript.parse_transcript(FIX / "session_a.jsonl")
        rsi_transcript.store_excerpts(ex[:1])
        path = next((self.kit / "excerpts").glob("*.jsonl"))
        before = path.read_bytes()
        self.assertEqual(rsi_transcript.store_excerpts(ex), 2)
        self.assertTrue(path.read_bytes().startswith(before))

    def test_scrubbed_before_store(self):
        self.put_session("p", "s1", jl(user("2026-11-23T04:00:00Z", "이거 token=abcd1234 로 해줘")))
        rows = rsi_transcript.collect(0)
        rsi_transcript.store_excerpts(rows)
        stored = "".join(p.read_text(encoding="utf-8") for p in (self.kit / "excerpts").glob("*.jsonl"))
        self.assertNotIn("abcd1234", stored)
        self.assertIn("비밀정보 제거됨", stored)

    def test_load_excerpts(self):
        def row(ts):
            return {"id": "x:" + ts, "ts": ts, "project": "p", "session": "s", "u": "u", "a_tail": "", "tools": []}
        rsi_transcript.store_excerpts([row("2026-11-30T10:00:00+09:00"), row("2026-10-31T23:00:00+09:00"),
                                       row("2026-12-02T09:00:00+09:00"), row("2026-09-01T09:00:00+09:00")])
        got = rsi_transcript.load_excerpts(date(2026, 10, 31))
        self.assertEqual([r["ts"] for r in got],
                         ["2026-10-31T23:00:00+09:00", "2026-11-30T10:00:00+09:00", "2026-12-02T09:00:00+09:00"])
        self.assertEqual(len(rsi_transcript.load_excerpts(date(2026, 11, 1))), 2)

    def test_old_excerpt_rows_read_as_claude(self):
        path = self.kit / "excerpts" / "2026-11.jsonl"
        path.parent.mkdir()
        path.write_text(json.dumps({"id": "x", "ts": "2026-11-30T10:00:00+09:00", "u": "u", "tools": []}) + "\n",
                        encoding="utf-8")
        self.assertEqual(rsi_transcript.load_excerpts(date(2026, 11, 1))[0]["agent"], "claude")
        self.put_session("C--dev-Study", "s1", jl(user("2026-11-20T01:00:00.000Z", "안녕")))
        self.assertEqual({r["agent"] for r in rsi_transcript.collect(0)}, {"claude"})


# ---------------------------------------------------------------- Codex

def meta(ts, cwd="C:\\dev\\Study"):
    return {"timestamp": ts, "type": "session_meta", "payload": {"id": "t", "cwd": cwd}}


def cmsg(ts, role, text):
    kind = "input_text" if role == "user" else "output_text"
    return {"timestamp": ts, "type": "response_item",
            "payload": {"type": "message", "role": role, "content": [{"type": kind, "text": text}]}}


def ccall(ts, **payload):
    return {"timestamp": ts, "type": "response_item", "payload": payload}


# 데스크톱 앱 코드 모드 JS(2026-12-01 실측 모양). \n·\\ 는 JS 글자열 안의 이스케이프 글자 그대로다
CODE_MODE = (r'const r=await tools.exec_command({cmd:"gh pr merge 3 --squash", workdir:"C:\\dev"});' "\n"
             r'text(await tools.apply_patch("*** Begin Patch\n*** Update File: C:/x/a.py\n@@\n-a\n+b\n'
             r'*** Add File: C:\\x\\new.txt\n+hi\n*** End Patch"));' "\n"
             r'await tools.web__run({q:"x"});')


class CodexTranscriptTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.kit, self.claude, self.codex, self.sb = root / "kit", root / "claude", root / "codex", root / "sb"
        for p in (self.kit, self.claude, self.codex, self.sb):
            p.mkdir()
        patcher = mock.patch.dict(os.environ, {
            "RSI_KIT_HOME": str(self.kit), "RSI_CLAUDE_DIR": str(self.claude), "RSI_CODEX_HOME": str(self.codex),
            "SECOND_BRAIN_HOME": str(self.sb)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def rollout(self, name, *objs):
        path = self.codex / "sessions" / (name + ".jsonl")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(jl(*objs), encoding="utf-8")
        return path

    def db(self, rows):
        import sqlite3
        con = sqlite3.connect(str(self.codex / "state_5.sqlite"))
        con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT, cwd TEXT, updated_at INTEGER, source TEXT, "
                    "agent_role TEXT)")
        con.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?)", rows)
        con.commit()
        con.close()

    def use_agents(self, *agents):
        (self.kit / "config.json").write_text(json.dumps({"agents": list(agents)}), encoding="utf-8")

    def test_code_mode_no_phantom_calls(self):
        # 최종 검토 지적: cmd 가 변수면 뒤 호출의 command 를 가져오거나, 글자열 안의 "tools.apply_patch(" 를 호출로 셌다
        code = ('await tools.exec_command({cmd: c, workdir: "C:/x"});\n'
                'const note = "다음엔 tools.apply_patch( 를 쓴다";\n'
                'await tools.web__run({query: "x", command: "rm -rf build"});')
        self.assertEqual(rsi_transcript._code_mode_tools(code),
                         [{"name": "Bash", "arg": ""}, {"name": "web__run", "arg": ""}])
        nested = 'await tools.exec_command({cmd: ["a", "b"].join(" ") + "(" , timeout: f(1)}); await tools.wait({ms: 1});'
        self.assertEqual([t["name"] for t in rsi_transcript._code_mode_tools(nested)], ["Bash", "wait"])

    def test_codex_code_mode_tools_normalized(self):
        path = self.rollout("r1", meta("2026-12-01T07:00:00.000Z"),
                            cmsg("2026-12-01T07:00:01.000Z", "user", "PR 머지해줘"),
                            ccall("2026-12-01T07:00:05.000Z", type="custom_tool_call", name="exec", input=CODE_MODE),
                            cmsg("2026-12-01T07:00:09.000Z", "assistant", "머지했습니다."),
                            cmsg("2026-12-01T07:00:30.000Z", "user", "체크 확인 안 했잖아"))
        rows, cwd = rsi_transcript.parse_codex_rollout(path, "thread-1")
        self.assertEqual(cwd, "C:\\dev\\Study")
        self.assertEqual([r["u"] for r in rows], ["PR 머지해줘", "체크 확인 안 했잖아"])
        second = rows[1]
        self.assertEqual(second["tools"], [{"name": "Bash", "arg": "gh pr merge 3 --squash"},
                                           {"name": "Edit", "arg": "C:/x/a.py"},
                                           {"name": "Edit", "arg": "C:\\x\\new.txt"},  # \new 에서 끊기지 않는다
                                           {"name": "web__run", "arg": ""}])
        self.assertEqual((second["a_tail"], second["agent"], second["session"], second["project"]),
                         ("머지했습니다.", "codex", "thread-1", "Study"))
        self.assertTrue(second["id"].startswith("2026-12-01T07:00:30Z:"))

    def test_codex_function_call_tools_normalized(self):
        patch = "*** Begin Patch\n*** Update File: C:\\work\\notes.md\n@@\n-a\n+b\n*** End Patch"
        path = self.rollout("r2", cmsg("2026-12-01T07:00:01.000Z", "user", "고쳐줘"),
                            ccall("2026-12-01T07:00:02.000Z", type="function_call", name="shell",
                                  arguments=json.dumps({"command": ["bash", "-lc", "rm -rf build"]})),
                            ccall("2026-12-01T07:00:03.000Z", type="function_call", name="apply_patch",
                                  arguments=json.dumps({"input": patch})),
                            ccall("2026-12-01T07:00:04.000Z", type="custom_tool_call", name="apply_patch", input=patch),
                            ccall("2026-12-01T07:00:05.000Z", type="local_shell_call",
                                  action={"type": "exec", "command": ["git", "status"]}))
        rows, _ = rsi_transcript.parse_codex_rollout(path, "t")
        self.assertEqual(len(rows), 2)  # 사람 말 하나 + 끝에 남은 도구 묶음
        self.assertEqual(rows[1]["u"], "")
        self.assertEqual(rows[1]["tools"], [{"name": "Bash", "arg": "bash -lc rm -rf build"},
                                            {"name": "Edit", "arg": "C:\\work\\notes.md"},
                                            {"name": "Edit", "arg": "C:\\work\\notes.md"},
                                            {"name": "Bash", "arg": "git status"}])

    def test_code_mode_command_forms(self):
        code = (r'await tools.exec_command({cmd:String.raw`dir C:\temp\new`, workdir:"C:/x"});'
                r"await tools.exec_command({cmd:'git status'});"
                r'await tools.exec_command({cmd:command, workdir:"C:/x"});'
                r'await tools.exec_command({"command":"ls -la"});')
        self.assertEqual(rsi_transcript._code_mode_tools(code), [
            {"name": "Bash", "arg": "dir C:\\temp\\new"},  # String.raw 는 \t·\n 을 풀지 않는다
            {"name": "Bash", "arg": "git status"},
            {"name": "Bash", "arg": ""},  # 변수: 호출은 있었지만 명령은 모른다
            {"name": "Bash", "arg": "ls -la"}])

    def test_unparsed_exec_creates_no_tool(self):
        path = self.rollout("r3", cmsg("2026-12-01T07:00:01.000Z", "user", "봐줘"),
                            ccall("2026-12-01T07:00:02.000Z", type="custom_tool_call", name="exec",
                                  input="const x = 1 + 2; text(String(x));"),
                            ccall("2026-12-01T07:00:03.000Z", type="custom_tool_call", name="exec", input=None))
        rows, _ = rsi_transcript.parse_codex_rollout(path, "t")
        self.assertEqual([r["u"] for r in rows], ["봐줘"])  # 읽지 못한 코드에서 도구 호출을 만들어 내지 않는다

    def test_codex_context_blocks_removed(self):
        injected = ("# AGENTS.md instructions for C:\\dev\n<INSTRUCTIONS>\n규칙\n</INSTRUCTIONS>\n"
                    "<environment_context>\n<cwd>C:\\dev</cwd>\n</environment_context>")
        path = self.rollout("r4", cmsg("2026-12-01T07:00:01.000Z", "user", injected),
                            cmsg("2026-12-01T07:00:02.000Z", "user",
                                 "<environment_context>x</environment_context>\n## My request for Codex:\n진짜 요청"),
                            cmsg("2026-12-01T07:00:03.000Z", "developer", "지침"))
        rows, _ = rsi_transcript.parse_codex_rollout(path, "t")
        self.assertEqual([r["u"] for r in rows], ["진짜 요청"])

    def test_codex_threads_filters_source_and_excludes(self):
        keep = self.rollout("keep", cmsg("2026-12-01T07:00:01.000Z", "user", "남는 말"))
        other = self.rollout("other", cmsg("2026-12-01T07:00:01.000Z", "user", "빠지는 말"))
        private = Path(self.tmp.name) / "private"  # 어느 OS 에서나 경로로 읽히게 임시 폴더 아래
        (self.sb / "config.json").write_text(json.dumps({"journal_exclude": [str(private)]}), encoding="utf-8")
        self.db([("a", str(keep), "C:\\dev\\Study", 200, "vscode", None),
                 ("b", str(other), "C:\\dev\\Study", 200, "exec", None),            # codex exec(채점 등)
                 ("c", str(other), "C:\\dev\\Study", 200, "vscode", "worker"),      # 하위 에이전트
                 ("d", str(other), str(private / "x"), 200, "cli", None),           # 제외 폴더
                 ("e", str(other), "C:\\dev\\Study", 50, "cli", None),              # since 전
                 ("f", str(other) + ".zst", "C:\\dev\\Study", 200, "cli", None)])   # 압축된 옛 대화
        self.use_agents("codex")
        self.assertEqual([t["id"] for t in rsi_transcript.codex_threads(100)], ["a", "d", "f"])
        rows = rsi_transcript.collect(100)
        self.assertEqual([(r["u"], r["agent"], r["session"]) for r in rows], [("남는 말", "codex", "a")])

    def test_codex_missing_db_is_empty(self):
        self.assertEqual(rsi_transcript.codex_threads(0), [])
        (self.codex / "state_5.sqlite").write_text("not a database", encoding="utf-8")
        self.assertEqual(rsi_transcript.codex_threads(0), [])  # 깨진 DB 도 멈추지 않는다

    def test_collect_only_configured_agents_and_dedupes(self):
        claude_path = self.claude / "projects" / "C--dev-Study" / "s1.jsonl"
        claude_path.parent.mkdir(parents=True)
        claude_path.write_text(jl(user("2026-12-01T01:00:00.000Z", "클로드 말")), encoding="utf-8")
        r = self.rollout("r", cmsg("2026-12-01T07:00:01.000Z", "user", "코덱스 말"))
        self.db([("a", str(r), "C:\\dev\\Study", 200, "vscode", None)])
        self.assertEqual([x["u"] for x in rsi_transcript.collect(0)], ["클로드 말"])  # 기본은 Claude 만
        self.use_agents("claude", "codex")
        rows = rsi_transcript.collect(0)
        self.assertEqual(sorted((x["agent"], x["u"]) for x in rows), [("claude", "클로드 말"), ("codex", "코덱스 말")])
        self.assertEqual(rsi_transcript.store_excerpts(rows), 2)
        self.assertEqual(rsi_transcript.store_excerpts(rsi_transcript.collect(0)), 0)  # 다시 읽어도 겹치지 않는다


if __name__ == "__main__":
    unittest.main()
