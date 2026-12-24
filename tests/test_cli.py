import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
FIX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(REPO / "hooks"))

import rsi  # noqa: E402

CLAUDE_MD = """# 개인 규칙

# 배운 규칙 (dream)
<!-- brain:start -->
- [L01] 작업을 끝내면 보고에 바꾼 파일을 모두 적는다.
- [L06] 병합은 검사가 모두 통과한 뒤에만 한다.
<!-- brain:end -->
"""

# 볼트 원본(세컨드 브레인 킷 형식). 판정할 규칙은 여기서 읽고, CLAUDE_MD 는 Claude 사본이다
SOURCE = """---
type: system
tags: []
created: 2026-11-27T11:20
---
# 배운 규칙 (dream)
<!-- dream-last-id: 6 -->

## 전역
- [L01] 작업을 끝내면 보고에 바꾼 파일을 모두 적는다.
  - 출처: 옮김 2026-11-27
- [L06] 병합은 검사가 모두 통과한 뒤에만 한다.
  - 출처: 옮김 2026-11-27
"""

DREAM = """---
type: dream
tags: []
created: 2026-10-27T08:00
---
# 2026-10-27 dream 규칙 제안

## 1. 추가 · 전역
- 규칙: 작업을 끝내면 보고에 바꾼 파일을 모두 적는다.
- 이유: 시험
- 근거: "파일 목록도 알려줘" (2026-10-26)

## 2. 추가 · 전역
- 규칙: 병합은 검사가 통과한 뒤에만 한다.
- 이유: 시험
- 근거: "체크 확인했어?" (2026-10-26)

## 처리 결과 (2026-10-27)

반영: 1, 2 · 거절: 없음 · 보류: 없음
- 1 → [L01] · 2 → [L06]
"""


def transcript(session, day, second_text):
    sid = session * 8
    rows = [
        {"cwd": "C:\\dev\\Study", "sessionId": sid, "isSidechain": False, "type": "user",
         "timestamp": "%sT01:00:00.000Z" % day, "message": {"role": "user", "content": "PR 병합해줘"}},
        {"cwd": "C:\\dev\\Study", "sessionId": sid, "isSidechain": False, "type": "assistant",
         "timestamp": "%sT01:00:05.000Z" % day,
         "message": {"role": "assistant", "content": [
             {"type": "text", "text": "병합합니다."},
             {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "gh pr merge 12"}}]}},
        {"cwd": "C:\\dev\\Study", "sessionId": sid, "isSidechain": False, "type": "user",
         "timestamp": "%sT01:00:30.000Z" % day, "message": {"role": "user", "content": second_text}},
    ]
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


class CliBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.kit = root / "kit"
        self.claude = root / "claude"
        self.vault = root / "vault"
        self.home = root / "sbhome"
        for d in (self.kit, self.claude, self.home, self.vault / "00_Inbox", self.vault / "90_Archive"):
            d.mkdir(parents=True)
        (self.claude / "CLAUDE.md").write_text(CLAUDE_MD, encoding="utf-8")
        proj = self.claude / "projects" / "C--dev-Study"
        proj.mkdir(parents=True)
        (proj / "aaaaaaaa.jsonl").write_text(transcript("a", "2026-11-20", "체크 확인 안 했네"), encoding="utf-8")
        (proj / "bbbbbbbb.jsonl").write_text(transcript("b", "2026-11-21", "체크 안 보고 병합했네"), encoding="utf-8")
        (self.vault / "90_Archive" / "2026-10-27 dream 규칙 제안.md").write_text(DREAM, encoding="utf-8")
        (self.vault / "99_System").mkdir()
        (self.vault / "99_System" / "배운 규칙.md").write_text(SOURCE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def put_spec(self, drop=()):
        spec = self.kit / "spec"
        spec.mkdir(parents=True, exist_ok=True)
        data = json.loads((FIX / "rules.json").read_text(encoding="utf-8"))
        for rid in drop:
            del data["rules"][rid]
        (spec / "rules.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def env(self, **extra):
        env = dict(os.environ)
        env.pop("RSI_KIT", None)
        env.pop("SECOND_BRAIN", None)
        env.update({
            "RSI_KIT_HOME": str(self.kit), "RSI_CLAUDE_DIR": str(self.claude),
            "BRAIN_DIR": str(self.vault), "SECOND_BRAIN_HOME": str(self.home),
            "RSI_CLAUDE_EXE": json.dumps([sys.executable, str(FIX / "fake_claude.py")]),
            "FAKE_MODE": "match", "FAKE_RULE": "병합은", "FAKE_MATCH": "체크",
            "PYTHONIOENCODING": "utf-8", "RSI_NO_SPAWN": "1",
        })
        env.update(extra)
        return env

    def run_cmd(self, cmd, **extra):
        return subprocess.run([sys.executable, str(REPO / "hooks" / "rsi.py"), cmd], env=self.env(**extra),
                              input="{}", capture_output=True, text=True, encoding="utf-8", timeout=120)

    def inbox_files(self):
        return sorted((self.vault / "00_Inbox").glob("*dream 규칙 효과 판정*.md"))

    def excerpt_count(self):
        n = 0
        for f in (self.kit / "excerpts").glob("*.jsonl"):
            n += len([l for l in f.read_text(encoding="utf-8").split("\n") if l.strip()])
        return n

    def log_text(self):
        p = self.kit / "rsi.log"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def state(self):
        return json.loads((self.kit / "state.json").read_text(encoding="utf-8"))


class CliTests(CliBase):
    def test_init_writes_draft_only(self):
        r = self.run_cmd("init")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.kit / "spec" / "rules.draft.json").exists())
        self.assertFalse((self.kit / "spec" / "rules.json").exists())
        self.assertIn("rules.draft.json", r.stdout)

    def test_judge_without_spec(self):
        r = self.run_cmd("judge")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("판정 기준 없음", r.stdout)
        self.assertEqual(self.inbox_files(), [])

    def test_end_to_end(self):
        self.put_spec()
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        r = self.run_cmd("judge")
        self.assertEqual(r.returncode, 0, r.stderr + self.log_text())
        files = self.inbox_files()
        self.assertEqual(len(files), 1)
        text = files[0].read_text(encoding="utf-8")
        self.assertIn("## hook 후보", text)
        self.assertIn("[L06]", text.split("## hook 후보")[1].split("##")[0])
        self.assertNotIn("빼기", text)
        self.assertEqual(self.state()["last_judge"], rsi.today().isoformat())

    def test_judge_creates_run_review_after_first_file_finished(self):
        self.put_spec()
        (self.kit / "spec" / "thresholds.json").write_text('{"review_size": 1}', encoding="utf-8")
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        self.assertEqual(self.run_cmd("judge").returncode, 0)
        rdir = self.kit / "spec" / "review"
        first = sorted(rdir.glob("*.md"))
        self.assertEqual(len(first), 1)
        self.assertIn("- 규칙: ", first[0].read_text(encoding="utf-8"))
        # 끝나지 않은 동안에는 새로 만들지 않는다
        self.assertEqual(self.run_cmd("judge").returncode, 0)
        self.assertEqual(sorted(rdir.glob("*.md")), first)
        first[0].write_text(first[0].read_text(encoding="utf-8").replace("- [ ] 맞음", "- [x] 맞음"), encoding="utf-8")
        r = self.run_cmd("judge")
        self.assertEqual(r.returncode, 0, r.stderr + self.log_text())
        files = sorted(rdir.glob("*.md"))
        self.assertEqual(len(files), 2)
        new = [f for f in files if f not in first][0]
        text = new.read_text(encoding="utf-8")
        self.assertEqual(text.count("### R"), 1)
        self.assertNotEqual(text.split("- 발췌: ")[1].splitlines()[0],
                            first[0].read_text(encoding="utf-8").split("- 발췌: ")[1].splitlines()[0])
        s = self.run_cmd("status")
        self.assertIn("교정 판정 정확도 100% (1건), 놓친 교정 비율 - (0건)", s.stdout)

    def test_lock_fresh_blocks_worker(self):
        self.put_spec()
        lock = self.kit / "worker.lock"
        lock.write_text("x", encoding="utf-8")
        r = self.run_cmd("worker")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(lock.exists())
        self.assertFalse((self.kit / "state.json").exists())
        self.assertIn("잠금", self.log_text())

    def test_lock_stale_is_replaced(self):
        self.put_spec()
        lock = self.kit / "worker.lock"
        lock.write_text("x", encoding="utf-8")
        old = time.time() - 3 * 3600
        os.utime(str(lock), (old, old))
        r = self.run_cmd("worker")
        self.assertEqual(r.returncode, 0, r.stderr + self.log_text())
        self.assertFalse(lock.exists())
        self.assertEqual(self.state()["last_collect"], rsi.today().isoformat())
        self.assertEqual(len(self.inbox_files()), 1)

    def test_manual_commands_respect_lock(self):
        self.put_spec()
        lock = self.kit / "worker.lock"
        lock.write_text("x", encoding="utf-8")
        for cmd in ("init", "collect", "judge"):
            r = self.run_cmd(cmd)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("다른 작업자가 실행 중", r.stdout)
        self.assertTrue(lock.exists())
        self.assertFalse((self.kit / "state.json").exists())
        self.assertFalse((self.kit / "excerpts").exists())
        self.assertFalse((self.kit / "spec" / "rules.draft.json").exists())
        self.assertEqual(self.inbox_files(), [])

    def test_status_lists_rules_missing_from_spec(self):
        self.put_spec(drop=("L01",))
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        s = self.run_cmd("status")
        self.assertEqual(s.returncode, 0, s.stderr)
        self.assertIn("L01: 대장에 없음", s.stdout)
        self.assertNotIn("L06: 대장에 없음", s.stdout)

    def test_worker_logs_broken_spec_once(self):
        spec = self.kit / "spec"
        spec.mkdir(parents=True)
        (spec / "rules.json").write_text("{깨진", encoding="utf-8")
        r = self.run_cmd("worker")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len([l for l in self.log_text().splitlines() if "판정 기준 오류" in l]), 1)
        self.assertEqual(self.state()["last_collect"], rsi.today().isoformat())

    def test_worker_missing_spec_is_quiet(self):
        r = self.run_cmd("worker")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("판정 기준 오류", self.log_text())

    def test_rerun_same_day_no_duplicates(self):
        self.put_spec()
        self.run_cmd("collect")
        first = self.excerpt_count()
        self.assertGreater(first, 0)
        self.run_cmd("collect")
        self.assertEqual(self.excerpt_count(), first)
        self.run_cmd("judge")
        self.run_cmd("judge")
        self.assertEqual(len(self.inbox_files()), 1)

    def test_newer_excerpt_rule_rereads_old_transcripts_once(self):
        # 끼어든 말을 못 읽던 버전으로 모은 상태에서 올리면, 그 뒤 바뀌지 않은 기록도 한 번은 처음부터 다시 읽는다
        def row(second, **obj):
            return dict({"timestamp": "2026-11-20T01:00:%02d.000Z" % second, "cwd": "C:\\dev\\Study"}, **obj)

        def edit(second, name):
            return row(second, type="assistant", message={"role": "assistant", "content": [
                {"type": "tool_use", "name": "Edit", "input": {"file_path": name}}]})

        def ids():
            return [json.loads(line)["id"] for f in sorted((self.kit / "excerpts").glob("*.jsonl"))
                    for line in f.read_text(encoding="utf-8").split("\n") if line.strip()]
        self.run_cmd("collect")
        first = ids()
        path = self.claude / "projects" / "C--dev-Study" / "aaaaaaaa.jsonl"
        said = {"type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"}, "prompt": "아니 아직 병합하지 마"}
        with open(path, "a", encoding="utf-8") as f:
            for obj in (edit(10, "a.md"), row(20, type="attachment", attachment=said), edit(30, "b.md")):
                f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        os.utime(path, (1, 1))  # 마지막 수집보다 오래된 기록
        self.run_cmd("collect")
        self.assertEqual(ids(), first)
        state = self.state()
        rule = state["excerpt_rule"]
        for old in (None, rule - 1):  # 올리기 전 상태에는 이 키가 없다. 다음에 판을 또 올리면 옛 값이 적혀 있다
            for f in (self.kit / "excerpts").glob("*.jsonl"):
                f.unlink()
            state.pop("excerpt_rule", None)
            state.update({} if old is None else {"excerpt_rule": old})
            (self.kit / "state.json").write_text(json.dumps(state), encoding="utf-8")
            self.run_cmd("collect")
            added = [i for i in ids() if i not in first]
            self.assertEqual([i[:20] for i in added], ["2026-11-20T01:00:20Z", "2026-11-20T01:00:30Z"])
            self.assertIn(":end:", added[1])  # 끼어든 말 뒤에 남은 도구 묶음
            self.assertEqual((sorted(ids()), self.state()["excerpt_rule"]), (sorted(first + added), rule))
        before = ids()
        self.run_cmd("collect")
        self.assertEqual(ids(), before)

    def test_secrets_typed_mid_turn_are_not_stored(self):
        secrets = ("Abcd1234!", "github_pat_" + "a1B2" * 8, "AIza" + "Sy12" * 9, "Redis#Pass99", "Sql@2026pw")
        words = ("아니 그 계정 말고 pw: %s 로 접속해", "토큰은 %s 야", "키는 %s 로 바꿔", "redis://:%s@cache 로 붙어", "sa / %s 로 해")
        path = self.claude / "projects" / "C--dev-Study" / "aaaaaaaa.jsonl"
        with open(path, "a", encoding="utf-8") as f:
            for i, (word, secret) in enumerate(zip(words, secrets)):
                f.write(json.dumps({"type": "attachment", "timestamp": "2026-11-20T02:00:%02d.000Z" % i, "cwd": "C:\\dev\\Study",
                                    "attachment": {"type": "queued_command", "commandMode": "prompt", "origin": {"kind": "human"},
                                                   "prompt": word % secret}}, ensure_ascii=False) + "\n")
        self.run_cmd("collect")
        stored = "".join(f.read_text(encoding="utf-8") for f in (self.kit / "excerpts").glob("*.jsonl"))
        self.assertEqual(stored.count("[비밀정보 제거됨]"), 5, stored[-1500:])
        for secret in secrets:
            self.assertNotIn(secret, stored)

    def test_status_shows_auth(self):
        self.put_spec()
        self.run_cmd("collect")
        r = self.run_cmd("judge", FAKE_MODE="auth")
        self.assertEqual(r.returncode, 0, r.stderr)
        s = self.run_cmd("status")
        self.assertEqual(s.returncode, 0, s.stderr)
        self.assertIn("claude auth login", s.stdout)

    def test_recursion_guard(self):
        for cmd in ("init", "collect", "judge", "worker"):
            r = self.run_cmd(cmd, RSI_KIT="1")
            self.assertEqual(r.returncode, 0)
        self.assertEqual(list(self.kit.iterdir()), [])

    def test_hook_returns_zero_without_spawn(self):
        r = self.run_cmd("hook-session-start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.kit.iterdir()), [])
        self.assertEqual(r.stdout, "")  # 원본이 있으면 세션 맥락에 아무것도 넣지 않는다

    def remove_source(self):
        (self.vault / "99_System" / "배운 규칙.md").unlink()

    def test_status_says_source_missing_and_registry_kept(self):
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        rules = json.loads((self.kit / "registry.json").read_text(encoding="utf-8"))["rules"]
        self.assertEqual(sorted(rules), ["L01", "L06"])
        self.assertEqual(rules["L01"]["since_by_agent"], {"claude": rules["L01"]["text_since"]})
        self.remove_source()
        r = self.run_cmd("collect")
        self.assertIn("규칙 원본", r.stdout)
        after = json.loads((self.kit / "registry.json").read_text(encoding="utf-8"))["rules"]
        self.assertEqual(after, rules)  # 원본이 잠깐 없어도 규칙을 '사라짐'으로 찍지 않는다
        self.assertIn("규칙 원본", self.run_cmd("status").stdout)
        self.assertIn("second-brain-kit", self.run_cmd("status").stdout)

    def test_empty_source_keeps_registry_and_status_says_so(self):
        # 원본 파일은 있는데 규칙이 하나도 안 읽힘(비었거나 반쯤 쓴 파일): 대장을 건드리지 않고 status 에 알린다
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        rules = json.loads((self.kit / "registry.json").read_text(encoding="utf-8"))["rules"]
        (self.vault / "99_System" / "배운 규칙.md").write_text("", encoding="utf-8")
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        self.assertEqual(json.loads((self.kit / "registry.json").read_text(encoding="utf-8"))["rules"], rules)
        self.assertIn("규칙을 하나도 읽지 못해", self.run_cmd("status").stdout)

    def test_init_without_source_exits_1(self):
        self.remove_source()
        r = self.run_cmd("init")
        self.assertEqual(r.returncode, 1)
        self.assertIn("규칙 원본", r.stdout)
        self.assertFalse((self.kit / "spec" / "rules.draft.json").exists())

    def test_hook_notice_source_missing_once_a_day(self):
        self.remove_source()
        first = self.run_cmd("hook-session-start")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("[rsi] 규칙 원본", first.stdout)
        second = self.run_cmd("hook-session-start")
        self.assertEqual(second.stdout, "")  # 같은 날 두 번째 세션에는 다시 알리지 않는다


class JudgeAttemptTests(CliBase):
    """모델을 부른 뒤 난 AuthError 가 아닌 실패도 판정 시도일(last_judge)을 남긴다(세션마다 다시 돌지 않게)."""

    def setUp(self):
        super().setUp()
        env = {k: v for k, v in self.env().items() if k.startswith(("RSI_", "BRAIN_", "SECOND_", "FAKE_"))}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        for k in ("RSI_KIT", "SECOND_BRAIN"):
            os.environ.pop(k, None)
        self.put_spec()

    def test_failure_after_model_calls_records_attempt(self):
        out = io.StringIO()
        with mock.patch("rsi.judge_pending", return_value=(0, 0)) as jp, \
                mock.patch("rsi_inbox.publish", side_effect=OSError("볼트 쓰기 실패")), \
                contextlib.redirect_stdout(out):
            self.assertEqual(rsi.main(["judge"]), 1)
        self.assertTrue(jp.called)
        self.assertEqual(self.state()["last_judge"], rsi.today().isoformat())
        self.assertIn("볼트 쓰기 실패", self.log_text())
        self.assertFalse((self.kit / "worker.lock").exists())

    def test_auth_error_does_not_record_attempt(self):
        with mock.patch("rsi.judge_pending", side_effect=rsi.AuthError("로그인")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rsi.main(["judge"]), 0)
        self.assertIsNone(self.state()["last_judge"])
        self.assertTrue(self.state()["auth"])

    def test_failure_before_model_calls_does_not_record(self):
        with mock.patch("rsi.load_excerpts", side_effect=OSError("읽기 실패")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rsi.main(["judge"]), 1)
        self.assertIsNone(self.state()["last_judge"])


class DueTests(unittest.TestCase):
    def test_due(self):
        d = date(2026, 11, 23)
        self.assertEqual(rsi._due({"last_collect": None, "last_judge": None}, d, True, 7), (True, True))
        self.assertEqual(rsi._due({"last_collect": None, "last_judge": None}, d, False, 7), (True, False))
        st = {"last_collect": "2026-11-23", "last_judge": "2026-11-17"}
        self.assertEqual(rsi._due(st, d, True, 7), (False, False))
        st = {"last_collect": "2026-11-22", "last_judge": "2026-11-16"}
        self.assertEqual(rsi._due(st, d, True, 7), (True, True))

    def test_status_shows_agent_counts(self):
        rec = {"verdict": "재발", "correction_sessions": 2, "opportunity_sessions": 12, "rate": 2 / 12,
               "by_agent": {"claude": {"correction_sessions": 1, "opportunity_sessions": 9},
                            "codex": {"correction_sessions": 1, "opportunity_sessions": 3}}}
        self.assertTrue(rsi._status_rule(rec).endswith(" · Claude 1/9 · Codex 1/3"))
        rec["by_agent"] = {"claude": rec["by_agent"]["claude"]}
        self.assertNotIn("Claude", rsi._status_rule(rec))  # 에이전트 하나면 합친 수와 같아 붙이지 않는다


class JudgeBackendTests(CliBase):
    def test_codex_without_model_stops_before_model_call(self):
        self.put_spec()
        (self.kit / "config.json").write_text(json.dumps({"judge_backend": "codex"}), encoding="utf-8")
        self.assertEqual(self.run_cmd("collect").returncode, 0)
        r = self.run_cmd("judge", RSI_CODEX_EXE=json.dumps([sys.executable, "-c", "raise SystemExit(9)"]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("채점 모델이 없습니다", r.stdout)
        self.assertIsNone(self.state().get("last_judge"))  # 시도로 치지 않는다(설정을 고치면 바로 다시)
        self.assertFalse((self.kit / "judgments.jsonl").exists())

    def test_login_hint_follows_backend(self):
        state = self.kit / "state.json"
        state.write_text(json.dumps({"auth": "2026-12-02T09:00"}), encoding="utf-8")
        self.assertIn("claude auth login", self.run_cmd("status").stdout)
        (self.kit / "config.json").write_text(json.dumps({"judge_backend": "codex", "judge_model": "gpt-x"}),
                                              encoding="utf-8")
        self.assertIn("codex login", self.run_cmd("status").stdout)


if __name__ == "__main__":
    unittest.main()
