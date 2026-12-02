"""tools/setup.py(설치 질문·적용·빼기), install.ps1·install.sh 시험. 실제 홈은 건드리지 않는다:
HOME·USERPROFILE·CLAUDE_CONFIG_DIR·CODEX_HOME·SECOND_BRAIN_HOME 을 임시 폴더로 바꾸고, 실행 파일 찾기(shutil.which)는 가짜로 둔다."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import setup  # noqa: E402  (stdlib 에 setup 모듈은 없다)

POWERSHELL = shutil.which("powershell")  # 시험은 shutil.which 를 바꿔 두므로 미리 찾아 둔다
SH = shutil.which("sh")
BASH = shutil.which("bash")
SYSTEM32 = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32")

ORCA_SS = {"hooks": [{"type": "command", "command": "orca-hook session-start", "timeout": 5}]}
ORCA_PRE = {"matcher": "Bash", "hooks": [{"type": "command", "command": "orca-hook pre-tool", "timeout": 5}]}
ORCA_STOP = {"hooks": [{"type": "command", "command": "orca-hook stop"}]}
BRAIN_SS = {"hooks": [{"type": "command", "command": 'python "$HOME/.second-brain/hooks/brain-dream.py"', "timeout": 10}]}
DANGER_PRE = {"matcher": "Bash|PowerShell",
              "hooks": [{"type": "command", "command": 'python "$HOME/.claude/hooks/danger-guard.py"', "timeout": 5}]}
V1_SS = {"hooks": [{"type": "command", "command": 'python "$HOME/.claude/hooks/rsi.py" hook-session-start',
                    "timeout": 10}]}
V1_PRE = {"matcher": "Edit|Write|MultiEdit|NotebookEdit|Bash|PowerShell",
          "hooks": [{"type": "command", "command": 'python "$HOME/.claude/hooks/rsi-guard.py" || true', "timeout": 10}]}
CLAUDE_SS = 'python "$HOME/.rsi-kit/hooks/rsi.py" hook-session-start'
CLAUDE_PRE = 'python "$HOME/.rsi-kit/hooks/rsi-guard.py" || true'
AGENT_QUESTION = "어느 에이전트를 쓰나요? 1) Claude만 2) Codex만 3) 둘 다"


def ours(groups, needle):
    return [g for g in groups if any(needle in h.get("command", "") for h in g["hooks"])]


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="rsi-setup-test-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.claude = self.home / ".claude"
        self.codex = self.home / ".codex"
        self.sb_home = self.home / ".second-brain"
        self.kit = self.home / ".rsi-kit"
        self.vault = self.home / "vault"
        self.exes = {"claude": str(self.home / "bin" / "claude")}  # shutil.which 가 돌려줄 가짜 실행 파일
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), "SECOND_BRAIN_HOME": str(self.sb_home),
               "CLAUDE_CONFIG_DIR": str(self.claude), "CODEX_HOME": str(self.codex)}
        for p in (mock.patch.object(shutil, "which", lambda name, *a, **k: self.exes.get(name)),
                  mock.patch.dict(os.environ, env)):
            p.start()
            self.addCleanup(p.stop)
        for key in ("LOCALAPPDATA", "RSI_KIT_HOME", "RSI_CLAUDE_DIR", "RSI_CODEX_HOME"):
            os.environ.pop(key, None)  # 실제 Codex 앱 설치 폴더를 찾지 않게
        self.vault.mkdir()
        self.brain({"vault": str(self.vault)})
        self.prompts = []

    # ------------------------------------------------------------ 도우미
    def brain(self, data):
        self.write_json(self.sb_home / "config.json", data)

    def rules_source(self):
        src = self.vault / "99_System" / "배운 규칙.md"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text("# 배운 규칙\n\n## 전역\n- [L01] 규칙 하나\n", encoding="utf-8")

    @staticmethod
    def write_json(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    def settings(self):
        return self.read(self.claude / "settings.json")

    def hooks_json(self):
        return self.read(self.codex / "hooks.json")

    def config(self):
        return self.read(self.kit / "config.json")

    @staticmethod
    def baks(path):
        return sorted(path.parent.glob(path.name + ".bak-*"))

    def codex_cmd(self, name, arg="", python="python"):
        if name == "rsi-guard.py":  # 잠금 명령은 파일이 없어도 막지 않는 모양(setup.codex_guard_command)
            return setup.codex_guard_command(python, self.kit / "hooks")
        return f'{python} "{(self.kit / "hooks").as_posix()}/{name}"' + (f" {arg}" if arg else "")

    def main(self, *args, inputs=None, action="install", stdin="tty", python="python"):
        """setup.main 을 부른다. inputs 가 없으면(install) --yes 를 붙인다. inputs 가 있으면 대화형(가짜 input)."""
        argv = [action, "--home", str(self.home), "--python", python, *args]
        if action == "install" and inputs is None and stdin == "tty" and "--yes" not in args:
            argv.append("--yes")
        answers = list(inputs or [])
        self.prompts = []

        def fake_input(prompt=""):
            self.prompts.append(prompt)
            if not answers:
                raise EOFError
            value = answers.pop(0)
            if value is EOFError:
                raise EOFError
            return value

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(setup, "_stdin_state", return_value=stdin), \
                mock.patch("builtins.input", fake_input):
            code = setup.main(argv)
        return code, out.getvalue()


class InstallTests(Base):
    def test_install_claude_only(self):
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        s = self.settings()
        self.assertEqual(s["hooks"]["SessionStart"], [{"hooks": [{"type": "command", "command": CLAUDE_SS, "timeout": 10}]}])
        self.assertEqual(s["hooks"]["PreToolUse"], [{"matcher": setup.MATCHER,
                                                     "hooks": [{"type": "command", "command": CLAUDE_PRE, "timeout": 10}]}])
        self.assertFalse((self.codex / "hooks.json").exists())
        installed = sorted(p.name for p in (self.kit / "hooks").iterdir())
        self.assertEqual(installed, sorted(p.name for p in (REPO / "hooks").glob("rsi*.py")))
        self.assertIn("rsi-guard.py", installed)
        self.assertEqual(self.config(), {"agents": ["claude"], "judge_backend": "claude", "judge_model": "haiku"})
        self.assertNotIn("Codex hook 신뢰", out)
        self.assertIn(f'python "{self.kit / "hooks" / "rsi.py"}" init', out)  # 다음 단계: 새 경로의 rsi init
        self.assertIn("rules.draft.json", out)

    def test_install_codex_only(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        code, out = self.main("--agents", "codex", "--judge-backend", "codex", "--judge-model", "gpt-x")
        self.assertEqual(code, 0, out)
        h = self.hooks_json()
        self.assertEqual(h["hooks"]["SessionStart"], [{"hooks": [{
            "type": "command", "command": self.codex_cmd("rsi.py", "hook-session-start"), "timeout": 10}]}])
        self.assertEqual(h["hooks"]["PreToolUse"], [{"matcher": "^Bash$|apply_patch|Edit|Write|mcp__node_repl__js",
                                                     "hooks": [{"type": "command", "command": self.codex_cmd("rsi-guard.py"),
                                                                "timeout": 10}]}])
        path = h["hooks"]["PreToolUse"][0]["hooks"][0]["command"].split('"')[-2]  # 마지막 따옴표 안이 잠금 hook 경로
        self.assertTrue(Path(path).is_absolute())
        self.assertNotIn("\\", path)  # 슬래시로
        self.assertTrue((self.kit / "hooks" / "rsi-guard.py").is_file())
        self.assertFalse((self.claude / "settings.json").exists())
        self.assertEqual(self.config(), {"agents": ["codex"], "judge_backend": "codex", "judge_model": "gpt-x"})
        self.assertIn("설정 > Hooks", out)
        self.assertIn("hook 2개", out)

    def test_install_both(self):
        code, out = self.main("--agents", "codex,claude")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(ours(self.settings()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)
        self.assertEqual(len(ours(self.hooks_json()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)
        self.assertEqual(len(ours(self.hooks_json()["hooks"]["SessionStart"], 'rsi.py" hook-session-start')), 1)
        self.assertEqual(self.config()["agents"], ["claude", "codex"])
        self.assertIn("설정 > Hooks", out)

    def test_install_idempotent_and_backup_only_when_changed(self):
        self.write_json(self.claude / "settings.json", {"theme": "dark", "hooks": {"SessionStart": [BRAIN_SS]}})
        self.write_json(self.codex / "hooks.json", {"hooks": {"SessionStart": [ORCA_SS]}})
        self.main("--agents", "claude,codex")
        files = (self.claude / "settings.json", self.codex / "hooks.json", self.kit / "config.json")
        before = [p.read_bytes() for p in files]
        self.assertEqual([len(self.baks(p)) for p in files], [1, 1, 0])  # config.json 은 새로 만들었다
        code, out = self.main("--agents", "claude,codex")
        self.assertEqual(code, 0, out)
        self.assertEqual([p.read_bytes() for p in files], before)
        self.assertEqual([len(self.baks(p)) for p in files], [1, 1, 0])
        self.assertIn("settings.json: 변경 없음", out)
        self.assertIn("hooks.json: 변경 없음", out)
        self.assertIn("config.json: 변경 없음", out)

    def test_upgrade_from_v1_rewrites_in_place(self):
        self.write_json(self.claude / "settings.json", {"theme": "dark", "hooks": {
            "SessionStart": [ORCA_SS, V1_SS, BRAIN_SS], "PreToolUse": [DANGER_PRE, V1_PRE, ORCA_PRE]}})
        (self.claude / "hooks").mkdir()
        (self.claude / "hooks" / "rsi.py").write_text("# v1", encoding="utf-8")
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        s = self.settings()
        self.assertEqual(s["theme"], "dark")
        ss, pre = s["hooks"]["SessionStart"], s["hooks"]["PreToolUse"]
        self.assertEqual([ss[0], ss[2]], [ORCA_SS, BRAIN_SS])
        self.assertEqual(ss[1], {"hooks": [{"type": "command", "command": CLAUDE_SS, "timeout": 10}]})
        self.assertEqual([pre[0], pre[2]], [DANGER_PRE, ORCA_PRE])
        self.assertEqual(pre[1]["hooks"][0]["command"], CLAUDE_PRE)
        self.assertEqual((len(ss), len(pre)), (3, 3))
        self.assertIn("옛 v1 등록", out)  # 계획에 보인다
        self.assertIn("rsi*.py(1개)는 더 쓰지 않는다", out)
        self.assertTrue((self.claude / "hooks" / "rsi.py").exists())  # 옛 파일은 지우지 않는다
        self.assertEqual(len(self.baks(self.claude / "settings.json")), 1)
        before = (self.claude / "settings.json").read_bytes()
        self.main("--agents", "claude")
        self.assertEqual((self.claude / "settings.json").read_bytes(), before)
        self.assertEqual(len(self.baks(self.claude / "settings.json")), 1)

    def test_orca_groups_kept(self):
        settings = {"hooks": {"SessionStart": [ORCA_SS, BRAIN_SS], "PreToolUse": [ORCA_PRE, DANGER_PRE],
                              "Stop": [ORCA_STOP]}}
        hooks = {"hooks": {"SessionStart": [ORCA_SS, BRAIN_SS], "PreToolUse": [ORCA_PRE], "Stop": [ORCA_STOP]}}
        self.write_json(self.claude / "settings.json", settings)
        self.write_json(self.codex / "hooks.json", hooks)
        code, out = self.main("--agents", "claude,codex")
        self.assertEqual(code, 0, out)
        for got, want in ((self.settings(), settings), (self.hooks_json(), hooks)):
            for event, groups in want["hooks"].items():
                self.assertEqual(got["hooks"][event][:len(groups)], groups, event)  # 다른 그룹은 자리·내용 그대로
            self.assertEqual(len(got["hooks"]["SessionStart"]), len(want["hooks"]["SessionStart"]) + 1)
            self.assertEqual(len(got["hooks"]["PreToolUse"]), len(want["hooks"]["PreToolUse"]) + 1)
            self.assertEqual(got["hooks"]["Stop"], [ORCA_STOP])
        h = self.hooks_json()["hooks"]
        self.assertIn("rsi.py", h["SessionStart"][-1]["hooks"][0]["command"])  # Codex 는 맨 뒤에 붙인다
        self.assertIn("rsi-guard.py", h["PreToolUse"][-1]["hooks"][0]["command"])

    def test_codex_guard_command_has_no_or_true(self):
        code, out = self.main("--agents", "claude,codex")
        self.assertEqual(code, 0, out)
        codex = self.hooks_json()["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.assertNotIn("||", codex)
        self.assertTrue(codex.endswith('rsi-guard.py"'))
        claude = self.settings()["hooks"]["PreToolUse"][-1]["hooks"][0]["command"]
        self.assertTrue(claude.endswith('rsi-guard.py" || true'))  # Claude 는 셸로 돌아 파일이 없어도 막지 않게
        self.assertNotIn("|| true", self.settings()["hooks"]["SessionStart"][-1]["hooks"][0]["command"])
        self.assertIn(setup.GUARD_SHIM, codex)  # Codex 는 Python 안에서 파일이 있을 때만 돌린다

    def test_codex_guard_shim_never_blocks_when_file_missing(self):
        # Codex 는 PreToolUse 종료 코드 2 를 '막기'로 읽는다. `python 없는파일.py` 는 2 로 끝나므로, 파일이 없으면 그냥 0
        missing = self.home / "gone" / "rsi-guard.py"
        r = subprocess.run([sys.executable, "-c", setup.GUARD_SHIM, str(missing)], input=b"{}", capture_output=True,
                           timeout=30)
        self.assertEqual((r.returncode, r.stdout), (0, b""))
        # 파일이 있으면 그대로 돌아 막을 것은 막는다(deny JSON, 종료 0)
        guard = REPO / "hooks" / "rsi-guard.py"
        req = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm -rf ~/.rsi-kit"}}).encode("utf-8")
        r = subprocess.run([sys.executable, "-c", setup.GUARD_SHIM, str(guard)], input=req, capture_output=True,
                           timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_codex_command_changed_rewritten_in_place_with_retrust_note(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        self.main("--agents", "codex", "--judge-backend", "claude")
        later_ss = {"hooks": [{"type": "command", "command": "later-tool start"}]}
        later_pre = {"matcher": "Bash", "hooks": [{"type": "command", "command": "later-tool pre"}]}
        h = self.hooks_json()
        h["hooks"]["SessionStart"].append(later_ss)  # 다른 도구가 우리 뒤에 붙였다
        h["hooks"]["PreToolUse"].append(later_pre)
        self.write_json(self.codex / "hooks.json", h)
        code, out = self.main("--agents", "codex", "--judge-backend", "claude", python="python3")
        self.assertEqual(code, 0, out)
        h = self.hooks_json()["hooks"]
        self.assertEqual(h["SessionStart"][0]["hooks"][0]["command"],
                         self.codex_cmd("rsi.py", "hook-session-start", python="python3"))
        self.assertEqual(h["PreToolUse"][0]["hooks"][0]["command"], self.codex_cmd("rsi-guard.py", python="python3"))
        self.assertEqual(h["SessionStart"][1:], [later_ss])
        self.assertEqual(h["PreToolUse"][1:], [later_pre])
        self.assertIn("다시 신뢰", out)
        baks = len(self.baks(self.codex / "hooks.json"))
        code, out = self.main("--agents", "codex", "--judge-backend", "claude", python="python3")
        self.assertEqual(code, 0, out)
        self.assertNotIn("다시 신뢰", out)
        self.assertEqual(len(self.baks(self.codex / "hooks.json")), baks)

    def test_codex_crlf_and_bom_kept(self):
        raw = ("\ufeff" + json.dumps({"hooks": {"SessionStart": [ORCA_SS]}}, indent=2).replace("\n", "\r\n") + "\r\n")
        self.codex.mkdir()
        (self.codex / "hooks.json").write_bytes(raw.encode("utf-8"))
        self.main("--agents", "codex", "--judge-backend", "claude")
        data = (self.codex / "hooks.json").read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_mixed_group_keeps_other_hook_and_matcher(self):
        mixed = {"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep-me"},
                                              {"type": "command", "command": 'python "$HOME/.claude/hooks/rsi-guard.py"'}]}
        self.write_json(self.claude / "settings.json", {"hooks": {"PreToolUse": [mixed]}})
        self.main("--agents", "claude")
        pre = self.settings()["hooks"]["PreToolUse"]
        self.assertEqual(len(ours(pre, 'rsi-guard.py"')), 1)
        keep = [g for g in pre if any(h["command"] == "echo keep-me" for h in g["hooks"])]
        self.assertEqual(keep, [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep-me"}]}])
        before = (self.claude / "settings.json").read_bytes()
        self.main("--agents", "claude")
        self.assertEqual((self.claude / "settings.json").read_bytes(), before)
        self.main(action="remove")
        self.assertEqual(self.settings()["hooks"]["PreToolUse"],
                         [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo keep-me"}]}])

    def test_python_change_updates_in_place(self):
        self.write_json(self.claude / "settings.json", {"hooks": {"SessionStart": [BRAIN_SS]}})
        self.main("--agents", "claude")
        s = self.settings()
        s["hooks"]["SessionStart"].append({"hooks": [{"type": "command", "command": "echo z"}]})
        self.write_json(self.claude / "settings.json", s)
        self.main("--agents", "claude", python="py -3")
        ss = self.settings()["hooks"]["SessionStart"]
        self.assertEqual(len(ss), 3)
        self.assertEqual(ss[0], BRAIN_SS)
        self.assertEqual(ss[1]["hooks"][0]["command"], 'py -3 "$HOME/.rsi-kit/hooks/rsi.py" hook-session-start')
        self.assertEqual(ss[2]["hooks"][0]["command"], "echo z")

    def test_missing_settings_created_without_bom(self):
        self.main("--agents", "claude")
        raw = (self.claude / "settings.json").read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(set(self.settings()["hooks"]), {"SessionStart", "PreToolUse"})
        self.assertEqual(self.baks(self.claude / "settings.json"), [])

    def test_no_trailing_newline_is_noop(self):
        self.write_json(self.claude / "settings.json", {"hooks": {"SessionStart": [BRAIN_SS]}})
        path = self.claude / "settings.json"
        self.main("--agents", "claude")
        path.write_bytes(path.read_bytes().rstrip(b"\n"))  # Claude Code 는 끝 줄바꿈 없이 쓴다
        before = path.read_bytes()
        self.main("--agents", "claude")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(len(self.baks(path)), 1)

    def test_config_merge_keeps_other_keys(self):
        self.write_json(self.kit / "config.json", {"custom": 1, "agents": ["claude"], "judge_backend": "claude",
                                                   "judge_model": "haiku"})
        code, out = self.main("--agents", "claude,codex")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config(), {"custom": 1, "agents": ["claude", "codex"], "judge_backend": "claude",
                                         "judge_model": "haiku"})
        self.assertEqual(len(self.baks(self.kit / "config.json")), 1)
        self.main("--agents", "claude,codex")
        self.assertEqual(len(self.baks(self.kit / "config.json")), 1)

    def test_deselected_agent_hooks_left_and_told(self):
        self.main("--agents", "claude,codex")
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(ours(self.hooks_json()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)  # 자동으로 빼지 않는다
        self.assertIn("Codex 를 이번에 고르지 않았지만", out)
        self.assertIn("install.sh --remove", out)
        self.assertEqual(self.config()["agents"], ["claude"])
        self.assertNotIn("Claude Code 를 이번에 고르지 않았지만", out)

    def test_no_rsi_spec_rules_json_means_init_step(self):
        (self.kit / "spec").mkdir(parents=True)
        (self.kit / "spec" / "rules.json").write_text("{}", encoding="utf-8")
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertNotIn("rules.draft.json", out)  # 이미 확정한 기준이 있으면 init 안내를 하지 않는다

    def test_home_warning_when_not_real_home(self):
        other = self.home / "elsewhere"
        other.mkdir()
        with mock.patch.dict(os.environ, {"HOME": str(other), "USERPROFILE": str(other)}):
            code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertIn("--home", out)
        self.assertIn("$HOME/.rsi-kit/hooks", out)
        code, out = self.main("--agents", "claude")
        self.assertNotIn("주의: hook 파일은", out)

    @unittest.skipUnless(os.name == "nt", "Codex 앱 설치 폴더는 Windows 에서만 찾는다")
    def test_codex_exe_from_app_bundle_written_to_config(self):
        exe = self.home / "appdata" / "OpenAI" / "Codex" / "bin" / "1.2.3" / "codex.exe"
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.home / "appdata")}):
            code, out = self.main("--agents", "codex", "--judge-backend", "codex", "--judge-model", "m")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config()["codex_exe"], str(exe))
        self.exes["codex"] = str(self.home / "bin" / "codex")  # PATH 에서 찾으면 적지 않는다
        self.write_json(self.kit / "config.json", {})
        self.main("--agents", "codex", "--judge-backend", "codex", "--judge-model", "m")
        self.assertNotIn("codex_exe", self.config())


class PrerequisiteAndDefaultTests(Base):
    def test_no_second_brain_exit_2(self):
        (self.sb_home / "config.json").unlink()
        code, out = self.main("--agents", "claude,codex")
        self.assertEqual(code, 2, out)
        self.assertIn("https://github.com/yoyowasi/second-brain-kit", out)
        self.assertIn("설치 순서", out)
        self.assertIn("아무것도 바꾸지 않았습니다", out)
        for path in (self.kit, self.claude / "settings.json", self.codex / "hooks.json"):
            self.assertFalse(path.exists(), path)
        self.brain({"vault": str(self.home / "no-such-vault")})  # 볼트 폴더가 없어도 같다
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 2, out)
        self.assertIn("no-such-vault", out)
        self.assertFalse(self.kit.exists())

    def test_source_missing_warns_but_installs(self):
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertIn("첫 규칙이 생기면 판정 시작", out)
        self.assertTrue((self.claude / "settings.json").exists())
        self.rules_source()
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertNotIn("첫 규칙이 생기면 판정 시작", out)

    def test_config_defaults_from_second_brain(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        self.brain({"vault": str(self.vault), "agents": ["codex"], "model_backend": "codex", "model": "gpt-sb"})
        code, out = self.main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config(), {"agents": ["codex"], "judge_backend": "codex", "judge_model": "gpt-sb"})
        self.assertTrue((self.codex / "hooks.json").exists())
        self.assertFalse((self.claude / "settings.json").exists())
        (self.kit / "config.json").unlink()
        self.brain({"vault": str(self.vault), "agents": ["claude", "codex"], "model_backend": "claude"})
        self.main()
        self.assertEqual(self.config(), {"agents": ["claude", "codex"], "judge_backend": "claude", "judge_model": "haiku"})

    def test_agents_default_detected_without_second_brain_agents(self):
        self.exes = {"claude": str(self.home / "bin" / "claude")}
        self.main()
        self.assertEqual(self.config()["agents"], ["claude"])  # codex 실행 파일·폴더가 없다
        (self.kit / "config.json").unlink()
        self.codex.mkdir()
        self.main()
        self.assertEqual(self.config()["agents"], ["claude", "codex"])

    def test_reinstall_keeps_own_judge_choice(self):
        # 설치한 뒤로는 세컨드 브레인과 따로 간다: 요약 모델을 바꿔도 채점 모델이 말없이 바뀌지 않는다
        self.main("--agents", "claude", "--judge-model", "sonnet")
        self.brain({"vault": str(self.vault), "agents": ["claude"], "model_backend": "codex", "model": "gpt-sb"})
        code, out = self.main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.config(), {"agents": ["claude"], "judge_backend": "claude", "judge_model": "sonnet"})

    def test_judge_backend_missing_exit_3(self):
        self.exes = {}
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 3, out)
        self.assertIn("실패: 채점 도구가 claude 인데 claude CLI", out)
        self.assertTrue((self.kit / "hooks" / "rsi.py").exists())  # 설치는 끝났다
        self.assertEqual(len(ours(self.settings()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)
        code, out = self.main("--agents", "claude", "--judge-backend", "codex", "--judge-model", "m")
        self.assertEqual(code, 3, out)
        self.assertIn("실패: 채점 도구가 codex 인데", out)
        local = self.home / ".local" / "bin" / "claude"  # PATH 에 없어도 ~/.local/bin 에 있으면 된다
        local.parent.mkdir(parents=True)
        local.write_bytes(b"")
        code, out = self.main("--agents", "claude", "--judge-backend", "claude")
        self.assertEqual(code, 0, out)

    def test_codex_without_model_noninteractive_exit_2(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        code, out = self.main("--agents", "codex", "--judge-backend", "codex")
        self.assertEqual(code, 2, out)
        self.assertIn("--judge-model <이름>", out)
        self.assertIn("--agents codex --judge-backend codex", out)
        self.assertFalse(self.kit.exists())

    def test_unknown_agent_exit_2(self):
        code, out = self.main("--agents", "claude,gemini")
        self.assertEqual(code, 2, out)
        self.assertIn("gemini", out)
        self.assertFalse(self.kit.exists())

    # ------------------------------------------------------------ 최종 검토 지적 반영
    def test_v1_upgrade_keeps_claude_haiku_judge(self):
        # v1 은 claude/haiku 로 채점했다. 이전 config 없이 판정 캐시만 있으면 세컨드 브레인 요약 모델을 따라가지 않는다
        self.brain({"vault": str(self.vault), "model_backend": "codex", "model": "gpt-x"})
        (self.kit).mkdir()
        (self.kit / "judgments.jsonl").write_text("{}\n", encoding="utf-8")
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertEqual((self.config()["judge_backend"], self.config()["judge_model"]), ("claude", "haiku"))

    def test_codex_home_saved_for_hooks(self):
        other = self.home / "other-codex"
        self.exes["codex"] = str(self.home / "bin" / "codex")
        code, out = self.main("--agents", "codex", "--judge-backend", "claude", "--codex-home", str(other))
        self.assertEqual(code, 0, out)
        self.assertEqual(Path(self.config()["codex_home"]), other)  # hook 은 CODEX_HOME 없이도 이 폴더를 본다
        self.assertTrue((other / "hooks.json").is_file())

    def test_detected_but_unchosen_agent_is_warned_unlocked(self):
        # 이 PC 처럼 Codex 가 있는데 Claude 만 고르면 Codex 세션은 잠기지 않는다는 것을 계획·마무리에 알린다
        self.codex.mkdir()
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 0, out)
        self.assertEqual(out.count("Codex 세션에는 잠금 hook 이 걸리지 않는다"), 2, out)  # 바뀔 것 + 마무리 안내
        self.assertFalse((self.codex / "hooks.json").exists())  # 고르지 않은 에이전트는 건드리지 않는다


class InteractiveTests(Base):
    def test_first_question_agents_asked_even_with_default(self):
        self.brain({"vault": str(self.vault), "agents": ["claude"], "model_backend": "claude", "model": "sonnet"})
        code, out = self.main(inputs=["", "", "", "y"])
        self.assertEqual(code, 0, out)
        self.assertTrue(self.prompts[0].startswith(AGENT_QUESTION), self.prompts)
        self.assertIn("[1]", self.prompts[0])  # 기본값(세컨드 브레인 agents)을 보여 주되 묻는다
        self.assertEqual(self.config(), {"agents": ["claude"], "judge_backend": "claude", "judge_model": "sonnet"})
        self.assertIn("바뀔 것:", out)
        self.assertEqual(self.prompts[-1], "진행할까요? [Y/n]: ")
        code, out = self.main(inputs=["3", "", "", "y"])  # 이전 설정이 있어도 첫 질문은 그대로
        self.assertEqual(code, 0, out)
        self.assertTrue(self.prompts[0].startswith(AGENT_QUESTION))
        self.assertEqual(self.config()["agents"], ["claude", "codex"])
        self.assertTrue((self.codex / "hooks.json").exists())
        code, out = self.main("--agents", "claude", inputs=["", "", "y"])  # --agents 면 건너뛴다
        self.assertEqual(code, 0, out)
        self.assertFalse(any(p.startswith(AGENT_QUESTION) for p in self.prompts), self.prompts)
        self.assertIn("--agents 로 정함", out)

    def test_agents_question_accepts_names_and_reasks(self):
        code, out = self.main(inputs=["4", "codex", "1", "my-model", "y"])
        self.assertEqual(code, 0, out)
        self.assertEqual(sum(p.startswith(AGENT_QUESTION) for p in self.prompts), 2)
        self.assertEqual(self.config(), {"agents": ["codex"], "judge_backend": "claude", "judge_model": "my-model"})

    def test_codex_models_listed_and_picked_by_number(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        self.write_json(self.codex / "models_cache.json", {"models": [{"slug": "gpt-a"}, {"slug": "gpt-b"}]})
        code, out = self.main(inputs=["2", "2", "2", "y"])
        self.assertEqual(code, 0, out)
        self.assertIn("  1. gpt-a", out)
        self.assertIn("  2. gpt-b", out)
        self.assertIn("번호", self.prompts[2])
        self.assertEqual(self.config(), {"agents": ["codex"], "judge_backend": "codex", "judge_model": "gpt-b"})

    def test_codex_model_name_asked_without_cache(self):
        self.exes["codex"] = str(self.home / "bin" / "codex")
        code, out = self.main(inputs=["2", "codex", "my-codex-model", "y"])
        self.assertEqual(code, 0, out)
        self.assertEqual(self.prompts[2], "codex 채점 모델 이름: ")
        self.assertEqual(self.config()["judge_model"], "my-codex-model")

    def test_judge_flags_skip_questions(self):
        code, out = self.main("--judge-backend", "claude", "--judge-model", "opus", inputs=["1", "y"])
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.prompts), 2)  # 에이전트, 진행 확인
        self.assertEqual(self.config()["judge_model"], "opus")

    def test_cancel_changes_nothing(self):
        code, out = self.main(inputs=["1", "", "", "n"])
        self.assertEqual(code, 0, out)
        self.assertIn("바뀔 것:", out)
        self.assertIn("취소함", out)
        self.assertFalse(self.kit.exists())
        self.assertFalse((self.claude / "settings.json").exists())

    def test_eof_at_first_question_uses_defaults_and_after_answer_cancels(self):
        code, out = self.main(inputs=[EOFError])
        self.assertEqual(code, 0, out)
        self.assertIn("EOF", out)
        self.assertEqual(self.config()["agents"], ["claude"])
        (self.kit / "config.json").unlink()
        code, out = self.main(inputs=["1", EOFError])
        self.assertEqual(code, 0, out)
        self.assertIn("취소함", out)
        self.assertFalse((self.kit / "config.json").exists())

    def test_noninteractive_says_why(self):
        code, out = self.main("--agents", "claude", stdin="pipe")
        self.assertEqual(code, 0, out)
        self.assertIn("입력이 터미널이 아님", out)
        self.assertEqual(self.prompts, [])
        code, out = self.main("--agents", "claude", stdin="closed")
        self.assertIn("입력(stdin)이 닫혀 있음", out)
        code, out = self.main("--agents", "claude")
        self.assertIn("--yes", out)


class RemoveAndErrorTests(Base):
    def test_remove_both(self):
        settings = {"theme": "dark", "hooks": {"SessionStart": [ORCA_SS, BRAIN_SS], "PreToolUse": [DANGER_PRE]}}
        hooks = {"hooks": {"SessionStart": [ORCA_SS], "PreToolUse": [ORCA_PRE]}}
        self.write_json(self.claude / "settings.json", settings)
        self.write_json(self.codex / "hooks.json", hooks)
        self.main("--agents", "claude,codex")
        code, out = self.main(action="remove")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.settings(), settings)
        self.assertEqual(self.hooks_json(), hooks)
        self.assertEqual(len(self.baks(self.claude / "settings.json")), 2)
        self.assertEqual(len(self.baks(self.codex / "hooks.json")), 2)
        self.assertTrue((self.kit / "hooks" / "rsi-guard.py").exists())  # 파일·~/.rsi-kit 은 남긴다
        self.assertTrue((self.kit / "config.json").exists())
        self.assertIn("남긴 것", out)
        code, out = self.main(action="remove")
        self.assertEqual(code, 0, out)
        self.assertIn("settings.json: 변경 없음", out)
        self.assertIn("hooks.json: 변경 없음", out)
        self.assertEqual(len(self.baks(self.claude / "settings.json")), 2)

    def test_remove_cleans_empty_event_and_warns_shift(self):
        self.main("--agents", "claude,codex")
        h = self.hooks_json()
        h["hooks"]["PreToolUse"].append(ORCA_PRE)  # 우리 뒤에 다른 도구 그룹
        self.write_json(self.codex / "hooks.json", h)
        code, out = self.main(action="remove")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.settings()["hooks"], {})
        self.assertEqual(self.hooks_json()["hooks"], {"PreToolUse": [ORCA_PRE]})
        self.assertIn("번호가 당겨졌다", out)

    def test_invalid_json_left_untouched(self):
        cases = [(self.claude / "settings.json", "claude", raw) for raw in (b"{nope", b'{"hooks": {"SessionStart": {}}}', b"[]")]
        cases += [(self.codex / "hooks.json", "codex", raw) for raw in (b"{nope", b'{"hooks": {"PreToolUse": 1}}')]
        cases += [(self.kit / "config.json", "claude", raw) for raw in (b"{nope", b"[]")]
        for path, agents, raw in cases:
            with self.subTest(path=path.name, raw=raw):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                code, out = self.main("--agents", agents, "--judge-backend", "claude")
                self.assertEqual(code, 2, out)
                self.assertIn("고치지 않았습니다", out)
                self.assertEqual(path.read_bytes(), raw)
                self.assertEqual(self.baks(path), [])
                self.assertFalse((self.kit / "hooks").exists())  # 아무것도 쓰기 전에 멈춘다
                for other in (self.claude / "settings.json", self.codex / "hooks.json", self.kit / "config.json"):
                    if other != path:
                        self.assertFalse(other.exists(), other)
                if path.name != "config.json":  # remove 도 두 파일을 먼저 다 읽고, 하나라도 틀리면 멈춘다
                    code, out = self.main(action="remove")
                    self.assertEqual(code, 2, out)
                    self.assertEqual(path.read_bytes(), raw)
                path.unlink()

    def test_non_string_command_rejected_before_copy(self):
        raw = b'{"hooks": {"PreToolUse": [{"hooks": [{"type": "command", "command": null}]}]}}'
        self.claude.mkdir()
        (self.claude / "settings.json").write_bytes(raw)
        code, out = self.main("--agents", "claude")
        self.assertEqual(code, 2, out)
        self.assertIn("문자열이 아님", out)
        self.assertEqual((self.claude / "settings.json").read_bytes(), raw)
        self.assertFalse((self.kit / "hooks").exists())


class ShellTests(Base):
    @unittest.skipUnless(SH, "POSIX sh only")
    def test_guard_command_never_blocks_when_file_missing(self):
        # Claude: 파일이 없으면 python 이 exit 2 → PreToolUse 가 모든 도구를 막는다. || true 로 0 을 돌려준다
        py = sys.executable.replace("\\", "/")
        self.main("--agents", "claude,codex", python=py)
        claude = self.settings()["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        codex = self.hooks_json()["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        env = dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home), RSI_KIT_HOME=str(self.kit))
        deny = json.dumps({"tool_name": "Write", "tool_input": {"file_path": "~/.rsi-kit/spec/rules.json"}})
        for cmd in (claude, codex):
            with self.subTest(cmd=cmd):
                r = subprocess.run([SH, "-c", cmd], input=deny, env=env, capture_output=True, text=True,
                                   encoding="utf-8")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('"permissionDecision": "deny"', r.stdout)
        (self.kit / "hooks" / "rsi-guard.py").unlink()
        r = subprocess.run([SH, "-c", claude], input=deny, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "")

    def test_cli_subprocess(self):
        local = self.home / ".local" / "bin" / "claude"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"")
        env = {k: v for k, v in os.environ.items() if k != "LOCALAPPDATA"}
        env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, "-B", str(REPO / "tools" / "setup.py"), "install", "--yes", "--agents", "claude",
                            "--home", str(self.home), "--python", "py -3"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(len(ours(self.settings()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)
        r = subprocess.run([sys.executable, "-B", str(REPO / "tools" / "setup.py"), "remove", "--home", str(self.home)],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.settings()["hooks"], {})

    def test_install_sh_accepts_equals_style_and_passes_exit_code(self):
        text = (REPO / "install.sh").read_text(encoding="utf-8")
        for opt in ("--agents", "--judge-backend", "--judge-model"):
            self.assertIn(opt + "=*", text)
        self.assertIn('exit "$code"', text)

    def test_install_ps1_is_ascii_with_options(self):
        raw = (REPO / "install.ps1").read_bytes()
        self.assertTrue(all(b < 128 for b in raw))  # Windows PowerShell 5.1 은 BOM 없는 UTF-8 을 ANSI 로 읽는다
        for name in ("PositionalBinding=$false", "[switch]$Yes", "[switch]$Remove", "[string[]]$Agents",
                     "[string]$JudgeBackend", "[string]$JudgeModel", "exit $code"):
            self.assertIn(name.encode("ascii"), raw)

    @unittest.skipUnless(os.name != "nt" and BASH, "install.sh 실행은 macOS·Linux 에서만(Windows 의 bash 는 WSL 일 수 있다)")
    def test_install_sh_runs_with_fake_home(self):
        local = self.home / ".local" / "bin" / "claude"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"#!/bin/sh\nexit 0\n")
        env = {k: v for k, v in os.environ.items() if k != "LOCALAPPDATA"}
        env.pop("CODEX_HOME", None)
        r = subprocess.run([BASH, str(REPO / "install.sh"), "--yes", "--agents=claude,codex", "--judge-backend", "claude"],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertTrue((self.kit / "hooks" / "rsi.py").exists())
        self.assertEqual(len(ours(self.hooks_json()["hooks"]["PreToolUse"], 'rsi-guard.py"')), 1)
        (self.sb_home / "config.json").unlink()
        r = subprocess.run([BASH, str(REPO / "install.sh"), "--yes"], stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=120)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


@unittest.skipUnless(os.name == "nt" and POWERSHELL, "install.ps1 은 Windows PowerShell 에서만 시험한다")
class InstallPs1Tests(Base):
    def ps(self, command, extra_env=None):
        # PATH 를 System32 로만 두어 진짜 python 은 찾지 못한다. python 은 시험이 정의한 함수뿐이라 실제 설치는 돌지 않는다
        env = dict(os.environ, PATH=SYSTEM32, **(extra_env or {}))
        return subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=120, env=env)

    def script(self):
        return str(REPO / "install.ps1").replace("'", "''")

    def forwarded(self, switches, fail=False):
        r = self.ps("function python { $args | ForEach-Object { 'ARG ' + $_ }; $global:LASTEXITCODE = 0 }; "
                    f"& '{self.script()}' {switches}")
        if fail:
            self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
            return []
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        args = [line[4:] for line in r.stdout.splitlines() if line.startswith("ARG ")]
        setup_at = next(i for i, a in enumerate(args) if a.endswith("setup.py"))
        return args[setup_at:]

    def test_install_ps1_forwards_options(self):
        args = self.forwarded("-Agents claude,codex -JudgeBackend codex -JudgeModel gpt-x -Yes")
        self.assertEqual(args[1], "install")
        for name, value in (("--agents", "claude,codex"), ("--judge-backend", "codex"), ("--judge-model", "gpt-x"),
                            ("--python", "python")):
            self.assertEqual(args[args.index(name) + 1], value)
        self.assertIn("--yes", args)
        self.assertIn("--home", args)
        self.assertTrue(args[args.index("--claude-dir") + 1].endswith(".claude"))
        args = self.forwarded("-Remove")
        self.assertEqual(args[1], "remove")
        self.assertNotIn("--yes", args)
        self.forwarded("-Agents claude codex", fail=True)  # 'codex' 가 다른 매개변수에 조용히 묶이지 않는다

    def test_install_ps1_exit_code_passthrough(self):
        # setup.py 가 stderr 에 쓰고 끝나도, 호출한 쪽이 2>&1 로 받아도 오류 블록 없이 종료 코드를 그대로 넘긴다
        fake = self.home / "fake_setup.py"
        fake.write_text("import os, sys\nsys.stderr.write('setup.py: error: bad choice\\n')\n"
                        "sys.exit(int(os.environ['FAKE_EXIT']))\n", encoding="utf-8")
        py = sys.executable.replace("'", "''")
        command = (f"function python {{ if ($args[0] -eq '-c') {{ $global:LASTEXITCODE = 0; return }}; "
                   f"& '{py}' '{str(fake).replace(chr(39), chr(39) * 2)}' @args }}; "
                   f"try {{ $out = & '{self.script()}' -Yes 2>&1; 'RC=' + $LASTEXITCODE }} "
                   f"catch {{ 'CAUGHT ' + $_.Exception.Message }}; $out | ForEach-Object {{ 'OUT ' + $_ }}")
        for code in ("0", "2", "3", "1"):
            with self.subTest(exit=code):
                r = self.ps(command, {"FAKE_EXIT": code})
                out = r.stdout + r.stderr
                self.assertIn(f"RC={code}", out)
                self.assertNotIn("CAUGHT", out)
                self.assertIn("OUT setup.py: error: bad choice", out)


if __name__ == "__main__":
    unittest.main()
