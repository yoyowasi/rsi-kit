import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

import rsi_model  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"


def pid_alive(pid):
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/NH"], capture_output=True, text=True).stdout
        return str(pid) in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = str(Path(self.tmp.name) / "argv.json")
        self._saved = dict(os.environ)
        self.addCleanup(self._restore)
        os.environ["RSI_CLAUDE_EXE"] = json.dumps([sys.executable, str(FIX / "fake_claude.py")])
        os.environ["FAKE_ARGV_OUT"] = self.out
        os.environ["RSI_KIT_HOME"] = self.tmp.name
        os.environ["RSI_CLAUDE_DIR"] = self.tmp.name

    def _restore(self):
        os.environ.clear()
        os.environ.update(self._saved)

    def test_json_answer(self):
        os.environ["FAKE_MODE"] = "json"
        answer = rsi_model.ask_model("sys", "프롬프트")
        self.assertEqual(rsi_model.extract_json(answer)["items"], [])

    def test_auth_error(self):
        os.environ["FAKE_MODE"] = "auth"
        with self.assertRaises(rsi_model.AuthError):
            rsi_model.ask_model("sys", "p")

    def test_fail_is_transient(self):
        os.environ["FAKE_MODE"] = "fail"
        with self.assertRaises(rsi_model.TransientError) as cm:
            rsi_model.ask_model("sys", "p")
        self.assertNotIsInstance(cm.exception, rsi_model.ModelTimeout)

    def test_timeout(self):
        os.environ["FAKE_MODE"] = "sleep"
        start = time.time()
        with self.assertRaises(rsi_model.ModelTimeout) as cm:  # 판정은 시간 초과면 묶음을 나눈다
            rsi_model.ask_model("sys", "p", timeout=2)
        self.assertIsInstance(cm.exception, rsi_model.TransientError)
        self.assertLess(time.time() - start, 8)
        with open(self.out, encoding="utf-8") as f:
            pid = json.load(f)["pid"]
        deadline = time.time() + 3
        while pid_alive(pid) and time.time() < deadline:
            time.sleep(0.2)
        self.assertFalse(pid_alive(pid))

    def test_env_flags(self):
        os.environ["FAKE_MODE"] = "json"
        rsi_model.ask_model("나의 시스템", "p")
        with open(self.out, encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("--no-session-persistence", data["argv"])
        self.assertIn("--safe-mode", data["argv"])
        self.assertIn("나의 시스템", data["argv"])
        self.assertEqual(data["RSI_KIT"], "1")
        # 명령을 친 폴더가 아니라 빈 임시 폴더에서 부르고, 끝나면 지운다
        self.assertEqual((data["files"], os.path.exists(data["cwd"])), ([], False))
        self.assertNotEqual(os.path.realpath(data["cwd"]), os.path.realpath(os.getcwd()))

    def test_missing_exe(self):
        os.environ["RSI_CLAUDE_EXE"] = ""
        os.environ["PATH"] = self.tmp.name
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.tmp.name  # 실제 ~/.local/bin/claude 를 찾지 않게
        with self.assertRaises(rsi_model.TransientError):
            rsi_model.ask_model("sys", "p")

    def test_claude_found_in_local_bin(self):
        # 설치 질문처럼 PATH 에 없으면 ~/.local/bin 을 본다(설치는 통과했는데 판정 때 못 찾는 일이 없게)
        os.environ["RSI_CLAUDE_EXE"] = ""
        os.environ["PATH"] = self.tmp.name
        os.environ["HOME"] = os.environ["USERPROFILE"] = self.tmp.name
        local = Path(self.tmp.name) / ".local" / "bin" / "claude"
        local.parent.mkdir(parents=True)
        local.write_text("x", encoding="utf-8")
        self.assertEqual(rsi_model._find_claude(), str(local))

    @unittest.skipUnless(os.name == "nt", "현재 폴더를 먼저 찾는 것은 Windows 뿐")
    def test_programs_in_the_current_folder_are_not_picked(self):
        trap, real = Path(self.tmp.name) / "repo", Path(self.tmp.name) / "bin"
        for folder in (trap, trap / "bin", real):
            folder.mkdir()
            for name in ("claude", "codex"):
                (folder / (name + ".cmd")).write_text("@exit 0\n", encoding="utf-8")
        probe = ("import json, os, shutil, sys; sys.path[:0] = sys.argv[1:3]; import rsi_common, rsi_model, setup\n"
                 "from pathlib import Path; out = []\n"
                 "for first in ('', '.', 'bin', sys.argv[4]):\n"
                 "    os.environ['PATH'] = first + os.pathsep + sys.argv[3]; none = Path('none').resolve()\n"
                 "    out.append([shutil.which('claude'), rsi_model._find_claude(), setup._find_claude(none),\n"
                 "                rsi_common.codex_exe(), setup._find_codex({}, {})[0]])\n"
                 "print(json.dumps(out))")
        env = {k: v for k, v in os.environ.items() if k.lower() not in ("nodefaultcurrentdirectoryinexepath", "localappdata")}
        env.update(USERPROFILE=self.tmp.name, HOME=self.tmp.name)
        r = subprocess.run([sys.executable, "-c", probe, str(FIX.parents[1] / "hooks"), str(FIX.parents[1] / "tools"), str(real),
                            os.path.splitdrive(str(trap / "bin"))[1]], cwd=trap, env=env, capture_output=True, text=True)
        rows = json.loads(r.stdout or "[]")
        self.assertEqual(len(rows), 4, r.stderr)
        self.assertNotEqual(rows[0][0].lower(), str(real / "claude.cmd").lower())  # 이 자리에서 shutil.which 는 함정을 고른다
        want = [str(real / (n + ".cmd")).lower() for n in ("claude", "claude", "codex", "codex")]
        self.assertEqual([[x.lower() for x in row[1:]] for row in rows], [want] * 4)

    def test_extract_json_noise(self):
        self.assertEqual(rsi_model.extract_json('설명 {"a": {"b": 1}} 끝'), {"a": {"b": 1}})
        with self.assertRaises(ValueError):
            rsi_model.extract_json("없음")


class CodexModelTest(unittest.TestCase):
    """채점 도구 codex: 가짜 codex(fixtures/fake_codex.py)로 인자·stdin·오류 구분만 본다(실제 모델 호출 없음)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = str(Path(self.tmp.name) / "argv.json")
        self._saved = dict(os.environ)
        self.addCleanup(self._restore)
        os.environ["RSI_CODEX_EXE"] = json.dumps([sys.executable, str(FIX / "fake_codex.py")])
        os.environ["FAKE_ARGV_OUT"] = self.out
        os.environ["RSI_KIT_HOME"] = self.tmp.name
        os.environ.pop("FAKE_CODEX_MODE", None)

    def _restore(self):
        os.environ.clear()
        os.environ.update(self._saved)

    def test_ask_model_codex_argv_and_stdin(self):
        answer = rsi_model.ask_model("채점 지시", "발췌 본문", model="gpt-x", backend="codex")
        self.assertEqual(rsi_model.extract_json(answer), {"items": []})
        with open(self.out, encoding="utf-8") as f:
            data = json.load(f)
        argv = data["argv"]
        self.assertEqual(argv[:3], ["exec", "-m", "gpt-x"])
        for flag in ("--ephemeral", "--skip-git-repo-check", "--ignore-user-config", "--ignore-rules"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("-s") + 1], "read-only")
        self.assertEqual(data["stdin"], "채점 지시\n\n발췌 본문")  # 지시·본문은 인자가 아니라 stdin 으로만
        self.assertNotIn("발췌 본문", " ".join(argv))
        self.assertEqual(Path(data["cwd"]).resolve(), Path(argv[argv.index("-C") + 1]).resolve())
        self.assertEqual(data["env"], {"RSI_KIT": "1", "BRAIN_JOURNAL": "1"})
        self.assertFalse(Path(argv[argv.index("-o") + 1]).parent.exists())  # 임시 폴더는 지운다

    def test_codex_auth_error(self):
        os.environ["FAKE_CODEX_MODE"] = "auth"
        with self.assertRaises(rsi_model.AuthError):
            rsi_model.ask_model("s", "p", model="gpt-x", backend="codex")

    def test_codex_fail_and_empty_are_transient(self):
        for mode in ("fail", "empty"):
            os.environ["FAKE_CODEX_MODE"] = mode
            with self.assertRaises(rsi_model.TransientError) as cm:
                rsi_model.ask_model("s", "p", model="gpt-x", backend="codex")
            self.assertNotIsInstance(cm.exception, rsi_model.AuthError)

    def test_codex_without_model_or_exe(self):
        with self.assertRaises(rsi_model.TransientError):
            rsi_model.ask_model("s", "p", model=None, backend="codex")
        os.environ["RSI_CODEX_EXE"] = ""
        os.environ["PATH"] = self.tmp.name
        os.environ["LOCALAPPDATA"] = self.tmp.name
        with self.assertRaises(rsi_model.TransientError):
            rsi_model.ask_model("s", "p", model="gpt-x", backend="codex")


if __name__ == "__main__":
    unittest.main()
