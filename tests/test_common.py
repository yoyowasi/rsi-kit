import json
import os
import sys
import tempfile
import unittest
import warnings
from datetime import date, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

import rsi_common  # noqa: E402


class CommonTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.kit = root / "kit"
        self.claude = root / "claude"
        self.brain_dir = root / "brain"
        self.second = root / "second"
        self.sb_home = root / "sbhome"
        for p in (self.kit, self.claude, self.brain_dir, self.second, self.sb_home):
            p.mkdir()
        env = {
            "RSI_KIT_HOME": str(self.kit),
            "RSI_CLAUDE_DIR": str(self.claude),
            "BRAIN_DIR": str(self.brain_dir),
            "SECOND_BRAIN": str(self.second),
            "SECOND_BRAIN_HOME": str(self.sb_home),
        }
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_dirs_follow_env(self):
        self.assertEqual(rsi_common.kit_dir(), self.kit)
        self.assertEqual(rsi_common.claude_dir(), self.claude)

    def test_dirs_default_to_home(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("RSI_KIT_HOME")
            os.environ.pop("RSI_CLAUDE_DIR")
            self.assertEqual(rsi_common.kit_dir(), Path.home() / ".rsi-kit")
            self.assertEqual(rsi_common.claude_dir(), Path.home() / ".claude")

    def test_log_goes_to_kit_dir(self):
        rsi_common.log("어디에")
        self.assertTrue((self.kit / "rsi.log").is_file())
        self.assertFalse((self.claude / "hooks" / "rsi.log").exists())  # 옛 위치에는 쓰지 않는다

    def test_codex_home_env_order(self):  # RSI_CODEX_HOME > CODEX_HOME > ~/.codex
        with mock.patch.dict(os.environ, {"RSI_CODEX_HOME": str(self.kit / "a"), "CODEX_HOME": str(self.kit / "b")}):
            self.assertEqual(rsi_common.codex_home(), self.kit / "a")
            os.environ.pop("RSI_CODEX_HOME")
            self.assertEqual(rsi_common.codex_home(), self.kit / "b")
            os.environ.pop("CODEX_HOME")
            self.assertEqual(rsi_common.codex_home(), Path.home() / ".codex")
            # 설치가 --codex-home 으로 적어 둔 폴더(환경 변수가 없을 때)
            (self.kit / "config.json").write_text(json.dumps({"codex_home": str(self.kit / "c")}), encoding="utf-8")
            self.assertEqual(rsi_common.codex_home(), self.kit / "c")
            os.environ["CODEX_HOME"] = str(self.kit / "b")
            self.assertEqual(rsi_common.codex_home(), self.kit / "b")  # 환경 변수가 이긴다(Codex 와 같다)

    def test_config_defaults_and_bad_values(self):
        defaults = {"agents": ["claude"], "judge_backend": "claude", "judge_model": "haiku", "codex_exe": None}
        self.assertEqual(rsi_common.config(), defaults)  # 파일 없음
        cfg = self.kit / "config.json"
        cfg.write_text("[1, 2]", encoding="utf-8")  # 객체가 아님
        self.assertEqual(rsi_common.config(), defaults)
        cfg.write_text(json.dumps({"agents": ["codex", "gemini", "claude", "codex"], "judge_backend": "gpt",
                                   "judge_model": "  ", "codex_exe": 3, "other": 1}), encoding="utf-8")
        self.assertEqual(rsi_common.config(), dict(defaults, agents=["claude", "codex"]))  # 아는 이름만, 정한 순서
        cfg.write_text(json.dumps({"agents": "claude", "judge_backend": "codex"}), encoding="utf-8")
        self.assertEqual(rsi_common.config(), dict(defaults, judge_backend="codex", judge_model=None))  # codex 는 기본 모델 없음
        cfg.write_text(json.dumps({"agents": ["codex"], "judge_backend": "codex", "judge_model": " gpt-x ",
                                   "codex_exe": " C:/x/codex.exe "}), encoding="utf-8")
        self.assertEqual(rsi_common.config(), {"agents": ["codex"], "judge_backend": "codex", "judge_model": "gpt-x",
                                               "codex_exe": "C:/x/codex.exe"})

    def test_codex_exe_search_order(self):  # 설정 > PATH > (Windows) 앱 설치 폴더
        exe = self.kit / "my-codex.exe"
        exe.write_text("x", encoding="utf-8")
        (self.kit / "config.json").write_text(json.dumps({"codex_exe": str(exe)}), encoding="utf-8")
        on_path = os.path.abspath("/usr/bin/codex")
        with mock.patch.object(rsi_common.shutil, "which", return_value=on_path):
            self.assertEqual(rsi_common.codex_exe(), str(exe))
            exe.unlink()  # 설정한 파일이 없으면 PATH
            self.assertEqual(rsi_common.codex_exe(), on_path)
        app = self.kit / "local"
        with mock.patch.object(rsi_common.shutil, "which", return_value=None), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(app)}):
            self.assertIsNone(rsi_common.codex_exe())
            if os.name == "nt":  # 앱 설치 폴더는 Windows 에서만 본다. 가장 최근 버전을 고른다
                old, new = app / "OpenAI/Codex/bin/1/codex.exe", app / "OpenAI/Codex/bin/2/codex.exe"
                for i, p in enumerate((old, new)):
                    p.parent.mkdir(parents=True)
                    p.write_text("x", encoding="utf-8")
                    os.utime(p, (1000 + i, 1000 + i))
                self.assertEqual(rsi_common.codex_exe(), str(new))

    def test_vault_precedence(self):  # BRAIN_DIR > SECOND_BRAIN > config.json
        (self.sb_home / "config.json").write_text(
            json.dumps({"vault": str(self.sb_home / "cfgvault")}), encoding="utf-8")
        self.assertEqual(rsi_common.vault_dir(), Path(self.brain_dir))
        os.environ.pop("BRAIN_DIR")
        self.assertEqual(rsi_common.vault_dir(), self.second)
        os.environ.pop("SECOND_BRAIN")
        self.assertEqual(rsi_common.vault_dir(), self.sb_home / "cfgvault")

    def test_vault_none_when_unset(self):
        os.environ.pop("BRAIN_DIR")
        os.environ.pop("SECOND_BRAIN")
        self.assertIsNone(rsi_common.vault_dir())

    def test_journal_exclude(self):
        self.assertEqual(rsi_common.journal_exclude(), [])
        cfg = self.sb_home / "config.json"
        cfg.write_text(json.dumps({"journal_exclude": ["a", "b"]}), encoding="utf-8")
        self.assertEqual(rsi_common.journal_exclude(), ["a", "b"])
        cfg.write_text("{broken", encoding="utf-8")
        self.assertEqual(rsi_common.journal_exclude(), [])

    def test_now_today(self):
        self.assertIsNotNone(rsi_common.now().tzinfo)
        self.assertIsInstance(rsi_common.now(), datetime)
        self.assertIsInstance(rsi_common.today(), date)

    def test_atomic_write_utf8_lf(self):
        p = self.kit / "sub" / "a.txt"
        rsi_common.atomic_write(p, "가\n")
        self.assertEqual(p.read_bytes(), b"\xea\xb0\x80\n")
        rsi_common.atomic_write(p, "a\r\nb")
        self.assertEqual(p.read_bytes(), b"a\nb")
        self.assertEqual([x.name for x in p.parent.iterdir()], ["a.txt"])

    def test_json_roundtrip_and_default(self):
        p = self.kit / "s.json"
        self.assertEqual(rsi_common.load_json(p, {"d": 1}), {"d": 1})
        rsi_common.save_json(p, {"k": "가"})
        self.assertEqual(rsi_common.load_json(p, None), {"k": "가"})
        self.assertIn("가".encode("utf-8"), p.read_bytes())
        p.write_text("{x", encoding="utf-8")
        self.assertEqual(rsi_common.load_json(p, []), [])

    def test_read_jsonl_skips_broken(self):
        p = self.kit / "r.jsonl"
        p.write_text('{"a": 1}\n{broken\n{"a": 3}\n', encoding="utf-8")
        self.assertEqual(rsi_common.read_jsonl(p), [{"a": 1}, {"a": 3}])
        self.assertEqual(rsi_common.read_jsonl(self.kit / "none.jsonl"), [])

    def test_append_jsonl(self):
        p = self.kit / "x" / "r.jsonl"
        rsi_common.append_jsonl(p, [{"a": "가"}])
        rsi_common.append_jsonl(p, [{"a": 2}, {"a": 3}])
        self.assertEqual(rsi_common.read_jsonl(p), [{"a": "가"}, {"a": 2}, {"a": 3}])
        self.assertNotIn(b"\r", p.read_bytes())

    def test_scrub_masks(self):
        self.assertIn("[비밀정보 제거됨]", rsi_common.scrub("password=hunter22"))
        self.assertEqual(rsi_common.scrub("feedback-ask-profiler"), "feedback-ask-profiler")
        # 값 안에 , ; 따옴표가 있어도 조각을 남기지 않고, 접속 문자열의 다음 항목은 남긴다
        for text, left in (("비밀번호: P@ss;word1 로 접속", " 로 접속"), ("비밀번호=Tr0ub,dor&3", ""), ("password=\"P@ss'w0rd99\" 끝", "\" 끝"),
                           ("Password=Abcd;ef12;Database=x", ";Database=x"), ('{"password":"abcd1234","name":"kim"}', '","name":"kim"}'),
                           ("토큰: abcd1234, 그리고 다음", ", 그리고 다음")):
            self.assertEqual(rsi_common.scrub(text).split("[비밀정보 제거됨]")[-1], left, text)
        # 설명 글은 남긴다. 다 가리면 교정 근거가 사라진다
        for plain in ("비밀번호를 바꿨다", "암호를 SHA256 으로 저장해", "pw 는 나중에 정하자", "sa / 관리자 계정"):
            self.assertEqual(rsi_common.scrub(plain), plain)

    def test_log_format(self):
        rsi_common.log("안녕")
        text = (self.kit / "rsi.log").read_text(encoding="utf-8")
        self.assertRegex(text, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \[\d+\] 안녕\n$")

    def test_log_lone_surrogate_does_not_raise(self):
        rsi_common.log("깨진 \ud83d 글")
        text = (self.kit / "rsi.log").read_text(encoding="utf-8")
        self.assertIn("깨진 ? 글", text)

    def test_spawn_background_runs_script(self):
        import time
        out = self.kit / "out.txt"
        script = self.kit / "s.py"
        script.write_text(
            "import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(sys.argv[2])",
            encoding="utf-8")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", ResourceWarning)  # 떼어 낸 프로세스라 wait 하지 않는다
            rsi_common.spawn_background(script, str(out), "hi")
        for _ in range(100):
            if out.exists() and out.read_text() == "hi":
                break
            time.sleep(0.1)
        self.assertEqual(out.read_text(), "hi")


if __name__ == "__main__":
    unittest.main()
