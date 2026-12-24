import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hooks"))

import rsi_registry  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
VAULT = FIX / "vault"
MEM_NAME = "feedback-one-task-orchestrate-ask-as-you-go"


def rules_from_fixture():
    return rsi_registry.read_global_rules((FIX / "CLAUDE.md").read_text(encoding="utf-8"))


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"RSI_KIT_HOME": str(Path(self.tmp.name) / "kit")})
        p.start()
        self.addCleanup(p.stop)

    def test_read_global_rules(self):
        r = rules_from_fixture()
        self.assertEqual(sorted(r), ["L01", "L02", "L06", "L09", "L18", "L21"])
        self.assertNotIn("L99", r)
        self.assertNotIn("L98", r)
        self.assertNotIn("L10", r)
        self.assertTrue(r["L01"].startswith("작업을 끝내면"))

    def test_read_memory_rules(self):
        projects = Path(self.tmp.name) / "projects"
        mem = projects / "C--demo" / "memory"
        mem.mkdir(parents=True)
        (mem / "a.md").write_text(
            "---\nname: a\ndescription: 규칙 설명 A\nsource: dream\n---\n본문\n", encoding="utf-8")
        (mem / "b.md").write_text("---\nname: b\ndescription: 다른 것\ntype: user\n---\n", encoding="utf-8")
        (mem / "c.md").write_text(
            "---\nname: c\ndescription: \"따옴표 설명\"\nsource: dream\n---\n", encoding="utf-8")
        self.assertEqual(rsi_registry.read_memory_rules(projects),
                         {"C--demo/a.md": "규칙 설명 A", "C--demo/c.md": "따옴표 설명"})
        self.assertEqual(rsi_registry.read_memory_rules(projects / "none"), {})

    def test_adoption_records_shape(self):
        recs = rsi_registry.adoption_records(VAULT)
        self.assertEqual(len(recs), 4)
        by = {r["file"]: r for r in recs}
        b = by["2026-10-30 dream 규칙 정리 제안.md"]
        self.assertEqual(b["proposals"][1]["action"], "고치기")
        self.assertEqual(b["proposals"][2]["action"], "빼기")
        self.assertIn("직접 바꾼", b["proposals"][1]["rule"])
        self.assertEqual(b["results"][0]["direct"], {"L02": "edit", "L10": "delete"})
        self.assertEqual(b["results"][0]["adopted"], [1, 2])
        d = by["2026-11-12 dream 규칙 제안.md"]
        self.assertEqual([r["date"] for r in d["results"]], ["2026-11-12", "2026-11-17"])
        self.assertEqual(d["results"][0]["rejected"], [1])
        self.assertEqual(d["results"][0]["held"], [4])
        self.assertEqual(d["results"][1]["direct"], {"L21": "adopt"})
        self.assertEqual(rsi_registry.adoption_records(VAULT / "nope"), [])

    def test_result_line_variants(self):
        pr = rsi_registry._parse_result
        r = pr("- 반영: 1 → [L01], 2 → [L02], 4 → [L04](문구 수정: 'x' — 판단 방식 1번)"
               " · 거절: 없음 · 보류: 없음", {})
        self.assertEqual(r["adopted"], [1, 2, 4])
        self.assertEqual(r["direct"], {"L01": "adopt", "L02": "adopt", "L04": "edit"})
        r = pr("반영: 없음 · 거절: 1 · 보류: 없음", {})
        self.assertEqual((r["adopted"], r["rejected"], r["held"], r["direct"]), ([], [1], [], {}))
        r = pr("- 1 → [L11] · 2 → [L12] · 4 거절(이유 있음)", {})
        self.assertEqual((r["adopted"], r["rejected"]), ([1, 2], [4]))
        r = pr("- 2 → 데모 폴더 메모리 feedback-x · 3 → [L18] · 1 거절(...)", {2: "C--demo"})
        self.assertEqual(r["direct"], {"C--demo/feedback-x.md": "adopt", "L18": "adopt"})
        self.assertEqual(r["rejected"], [1])

    def test_adoption_variants(self):
        rules = rules_from_fixture()
        mid = "C--demo-proj/" + MEM_NAME + ".md"
        rules[mid] = "한 번에 한 작업만 맡긴다"
        m = rsi_registry.match_adoptions(rules, rsi_registry.adoption_records(VAULT))
        self.assertEqual(m["L01"], {"adopted": "2026-10-27", "origin": '"파일 목록도 알려줘" (2026-10-26)',
                                    "match": "direct", "edits": []})
        self.assertEqual(m["L09"]["match"], "direct")
        self.assertEqual(m["L09"]["adopted"], "2026-11-04")
        self.assertEqual(m["L21"]["adopted"], "2026-11-17")
        self.assertEqual(m["L21"]["match"], "direct")
        self.assertEqual(m["L18"]["match"], "text")
        self.assertEqual(m["L18"]["adopted"], "2026-11-12")
        self.assertEqual(m["L02"]["edits"], ["2026-10-30"])
        self.assertEqual(m["L02"]["adopted"], "2026-10-27")
        self.assertEqual(m["L06"]["edits"], ["2026-11-04"])
        self.assertEqual(m["L06"]["adopted"], "2026-10-27")
        self.assertEqual((m[mid]["match"], m[mid]["adopted"]), ("direct", "2026-11-04"))
        self.assertNotIn("L10", m)

    def test_origin_is_evidence_quote(self):
        m = rsi_registry.match_adoptions(rules_from_fixture(), rsi_registry.adoption_records(VAULT))
        self.assertEqual(m["L18"]["origin"], '"내가 할게" (2026-11-11)')  # text match
        self.assertEqual(m["L21"]["origin"], '"PC 느려" (2026-11-11)')    # N (..[L21]) form
        res = rsi_registry._parse_result("- [L77] 번호 없는 항목", {})
        rec = {"file": "f.md", "proposals": {}, "results": [dict(res, date="2026-11-01", direct={"L77": "adopt"})]}
        self.assertEqual(rsi_registry.match_adoptions({"L77": "x"}, [rec])["L77"]["origin"], "")

    def test_adoption_records_folders_and_encoding(self):
        v = Path(self.tmp.name) / "v"
        for folder in ("90_Archive", "00_Inbox", "99_System", "20_Projects/sub"):
            (v / folder).mkdir(parents=True)
        body = ("---\ntype: dream\n---\n## 1. 빼기 · 전역 · 대상 [L03]\n- 규칙: (뺌)\n"
                "- 근거: \"q\" (2026-11-01)\n")
        (v / "90_Archive" / "a dream.md").write_text(body, encoding="utf-8")
        (v / "00_Inbox" / "b dream.md").write_text(body, encoding="utf-8")  # 처리 결과 없음
        (v / "99_System" / "x dream.md").write_text(body, encoding="utf-8")
        (v / "20_Projects/sub" / "y dream.md").write_text(body, encoding="utf-8")
        (v / "90_Archive" / "bad dream.md").write_bytes(b"---\ntype: dream\n---\n\xff\xfe\x80 broken\n")
        # 지난달 파일을 년/월 폴더로 묶은 볼트. 링크 너머(볼트 밖)는 읽지 않는다
        (v / "90_Archive" / "2026" / "11").mkdir(parents=True)
        (v / "90_Archive" / "2026" / "11" / "c dream.md").write_text(body, encoding="utf-8")
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "z dream.md").write_text(body, encoding="utf-8")
        link = v / "90_Archive" / "linked"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(outside), str(link))
            self.addCleanup(os.rmdir, link)
        else:
            link.symlink_to(outside, target_is_directory=True)
        recs = rsi_registry.adoption_records(v)
        self.assertEqual(sorted(r["file"] for r in recs), ["a dream.md", "b dream.md", "bad dream.md", "c dream.md"])
        by = {r["file"]: r for r in recs}
        self.assertEqual(by["b dream.md"]["results"], [])
        self.assertEqual(by["a dream.md"]["proposals"][1]["action"], "빼기")

    def test_memory_reader_survives_bad_bytes(self):
        mem = Path(self.tmp.name) / "projects" / "S" / "memory"
        mem.mkdir(parents=True)
        (mem / "bad.md").write_bytes(b"---\nname: x\ndescription: d\xff\nsource: dream\n---\n")
        (mem / "ok.md").write_text("---\ndescription: fine\nsource: dream\n---\n", encoding="utf-8")
        r = rsi_registry.read_memory_rules(Path(self.tmp.name) / "projects")
        self.assertEqual(r["S/ok.md"], "fine")
        self.assertIn("S/bad.md", r)

    def test_unknown_and_only_present_ids(self):
        rules = {"L50": "아무 제안과도 닮지 않은 문구 xyz 123", "L01": "x"}
        m = rsi_registry.match_adoptions(rules, rsi_registry.adoption_records(VAULT))
        self.assertEqual(m["L50"], {"adopted": None, "origin": "", "match": "unknown", "edits": []})
        self.assertEqual(sorted(m), ["L01", "L50"])

    def test_memory_matched_by_file_name_alone(self):
        res = rsi_registry._parse_result("- 2 → 데모 폴더 메모리 feedback-x", {})
        self.assertEqual(res["direct"], {"feedback-x.md": "adopt"})
        res["date"] = "2026-11-01"
        rec = {"file": "f.md", "proposals": {}, "results": [res]}
        m = rsi_registry.match_adoptions({"ANY--slug/feedback-x.md": "t", "ANY--slug/other.md": "zzz"}, [rec])
        self.assertEqual(m["ANY--slug/feedback-x.md"]["match"], "direct")
        self.assertEqual(m["ANY--slug/other.md"]["match"], "unknown")

    def test_update_registry_text_change(self):
        reg = {"rules": {"L01": {"id": "L01", "text": "옛 문구", "adopted": "2026-10-27",
                                 "text_since": "2026-10-27", "origin": "o", "removed": None, "match": "direct"}}}
        changed = rsi_registry.update_registry(reg, {"L01": "새 문구"}, date(2026, 11, 20), {})
        self.assertEqual(changed, ["L01"])
        e = reg["rules"]["L01"]
        self.assertEqual((e["text"], e["text_since"], e["adopted"]), ("새 문구", "2026-11-20", "2026-10-27"))
        self.assertEqual(rsi_registry.update_registry(reg, {"L01": "새 문구"}, date(2026, 11, 21), {}), [])
        self.assertEqual(reg["rules"]["L01"]["text_since"], "2026-11-20")

    def test_update_registry_new_and_removed(self):
        reg = {"rules": {"L03": {"id": "L03", "text": "t", "adopted": "2026-10-01", "text_since": "2026-10-01",
                                 "origin": "", "removed": None, "match": "unknown"}}}
        adoptions = {"L22": {"adopted": "2026-11-18", "origin": "f.md", "match": "direct", "edits": ["2026-11-19"]},
                     "L23": {"adopted": None, "origin": "", "match": "unknown", "edits": []}}
        changed = rsi_registry.update_registry(reg, {"L22": "n", "L23": "m"}, date(2026, 11, 20), adoptions)
        self.assertEqual(sorted(changed), ["L03", "L22", "L23"])
        self.assertEqual(reg["rules"]["L03"]["removed"], "2026-11-20")
        n = reg["rules"]["L22"]
        self.assertEqual((n["adopted"], n["text_since"], n["origin"], n["match"], n["removed"]),
                         ("2026-11-18", "2026-11-19", "f.md", "direct", None))
        u = reg["rules"]["L23"]
        self.assertEqual((u["adopted"], u["text_since"], u["match"]), ("2026-11-20", "2026-11-20", "unknown"))
        # 이미 지워진 규칙은 다시 바뀐 것으로 치지 않는다
        self.assertEqual(rsi_registry.update_registry(
            reg, {"L22": "n", "L23": "m"}, date(2026, 11, 21), adoptions), [])

    def test_load_save_registry(self):
        self.assertEqual(rsi_registry.load_registry(), {"rules": {}, "updated": None})
        rsi_registry.save_registry({"rules": {"L01": {"id": "L01"}}, "updated": "x"})
        self.assertEqual(rsi_registry.load_registry()["rules"]["L01"]["id"], "L01")
        self.assertTrue((Path(os.environ["RSI_KIT_HOME"]) / "registry.json").exists())


SOURCE = """---
type: system
tags: []
created: 2026-11-27T11:20
---
# 배운 규칙 (dream)
<!-- dream-last-id: 3 -->
<!-- dream-last-pid: 3 -->

## 전역
- [L01] 보고에 바꾼 파일을 적는다.
  - 이유: 시험
  - 출처: 옮김 2026-11-27
- [L03] 브랜치를 지우기 전에 백업한다.

## 프로젝트 fe-cf
<!-- key: C--cubecore-fe-cf -->
- [P01] 파트별로 나눠 고친다.
  - 출처: 옮김 2026-11-27
  - file: feedback-fix-by-part.md
- [P02] 프로파일러를 부탁한다.
- [L09] 절과 맞지 않는 번호는 읽지 않는다

## 프로젝트 C--dev-Study
- [P03] key 주석이 없으면 프로젝트 이름을 key 로 쓴다.
"""


class SourceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.vault = root / "vault"
        (self.vault / "99_System").mkdir(parents=True)
        self.claude = root / "claude"
        self.codex = root / "codex"
        self.codex.mkdir()
        p = mock.patch.dict(os.environ, {"RSI_KIT_HOME": str(root / "kit"), "RSI_CLAUDE_DIR": str(self.claude),
                                         "RSI_CODEX_HOME": str(self.codex)})
        p.start()
        self.addCleanup(p.stop)

    def write_source(self, text, raw=False):
        path = self.vault / "99_System" / "배운 규칙.md"
        if raw:
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")

    def test_source_global_and_project_ids(self):
        self.write_source(SOURCE)
        self.assertEqual(rsi_registry.read_source_rules(self.vault), {
            "L01": "보고에 바꾼 파일을 적는다.",
            "L03": "브랜치를 지우기 전에 백업한다.",
            "C--cubecore-fe-cf/feedback-fix-by-part.md": "파트별로 나눠 고친다.",  # file: 이름 그대로(v1 id 와 같다)
            "C--cubecore-fe-cf/dream-P02.md": "프로파일러를 부탁한다.",  # file: 이 없으면 세컨드 브레인 메모리 이름
            "C--dev-Study/dream-P03.md": "key 주석이 없으면 프로젝트 이름을 key 로 쓴다.",
        })
        nums = {e["num"]: e["id"] for e in rsi_registry.read_source(self.vault)}
        self.assertEqual(nums["P01"], "C--cubecore-fe-cf/feedback-fix-by-part.md")
        self.assertNotIn("L09", nums)

    def test_source_tab_and_frontmatter_tolerated(self):
        text = SOURCE.replace("tags: []", "tags: []\nupdated: 2026-12-01\naliases: [규칙]") \
            .replace("  - file: feedback-fix-by-part.md", "\t- file: feedback-fix-by-part.md") \
            .replace("## 전역", "## 전역\n이건 사람이 적은 모르는 줄")
        self.write_source(b"\xef\xbb\xbf" + text.replace("\n", "\r\n").encode("utf-8"), raw=True)  # BOM·CRLF
        rules = rsi_registry.read_source_rules(self.vault)
        self.assertEqual(rules["C--cubecore-fe-cf/feedback-fix-by-part.md"], "파트별로 나눠 고친다.")
        self.assertEqual(rules["L01"], "보고에 바꾼 파일을 적는다.")
        self.assertEqual(len(rules), 5)

    def test_source_missing_returns_none(self):
        self.assertIsNone(rsi_registry.read_source_rules(None))
        self.assertIsNone(rsi_registry.read_source_rules(self.vault))  # 볼트는 있고 원본만 없음
        self.write_source("")
        self.assertEqual(rsi_registry.read_source_rules(self.vault), {})  # 빈 원본은 '규칙 0개'

    def test_codex_copy_strips_project_prefix(self):
        p_ids = {"P01": "C--cubecore-fe-cf/feedback-fix-by-part.md"}
        text = ("- [L07] 블록 밖 줄은 읽지 않는다\n<!-- brain:start -->\n<!-- brain:rules:start -->\n"
                "- [L01] 보고에 바꾼 파일을 적는다.\n\n## 프로젝트별 규칙\n"
                "- [P01] (fe-cf에서만) 파트별로 나눠 고친다.\n- [P09] (모름에서만) 원본에 없는 번호\n"
                "<!-- brain:rules:end -->\n<!-- brain:end -->\n")
        self.assertEqual(rsi_registry.read_codex_copy(text, p_ids), {
            "L01": "보고에 바꾼 파일을 적는다.", "C--cubecore-fe-cf/feedback-fix-by-part.md": "파트별로 나눠 고친다."})

    def test_agent_copy_rules_codex_prefers_override(self):
        block = "<!-- brain:start -->\n- [L01] %s\n<!-- brain:end -->\n"
        (self.codex / "AGENTS.md").write_text(block % "기본 파일", encoding="utf-8")
        self.assertEqual(rsi_registry.agent_copy_rules("codex", {}), {"L01": "기본 파일"})
        (self.codex / "AGENTS.override.md").write_text("", encoding="utf-8")  # 빈 override 는 없는 것과 같다(세컨드 브레인과 같게)
        self.assertEqual(rsi_registry.agent_copy_rules("codex", {}), {"L01": "기본 파일"})
        (self.codex / "AGENTS.override.md").write_text(block % "override", encoding="utf-8")
        self.assertEqual(rsi_registry.agent_copy_rules("codex", {}), {"L01": "override"})
        self.assertEqual(rsi_registry.agent_copy_rules("claude", {}), {})  # Claude 폴더 없음
        self.assertEqual(rsi_registry.agent_copy_rules("gemini", {}), {})

    def test_since_by_agent_first_seen(self):
        reg = {"rules": {}}
        rules = {"L01": "문구"}
        rsi_registry.update_registry(reg, rules, date(2026, 12, 1), {},
                                     {"claude": {"L01": "문구"}, "codex": {}})
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-12-01"})
        rsi_registry.update_registry(reg, rules, date(2026, 12, 2), {},
                                     {"claude": {"L01": "문구"}, "codex": {"L01": "옛 문구"}})  # 사본 문구가 다르면 아직
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-12-01"})
        rsi_registry.update_registry(reg, rules, date(2026, 12, 3), {},
                                     {"claude": {}, "codex": {"L01": "문구"}})  # Claude 사본에서 잠깐 빠져도 그대로
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-12-01", "codex": "2026-12-03"})

    def test_new_entry_claude_uses_adoption_date_codex_first_seen(self):
        reg = {"rules": {}}
        adoptions = {"L01": {"adopted": "2026-10-27", "origin": "", "match": "direct", "edits": []}}
        rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 2), adoptions,
                                     {"claude": {"L01": "문구"}, "codex": {"L01": "문구"}})
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-10-27", "codex": "2026-12-02"})
        reg = {"rules": {}}  # Claude 사본에 아직 없으면 나중에 처음 보인 날
        rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 2), adoptions, {"claude": {}})
        rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 3), adoptions, {"claude": {"L01": "문구"}})
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-12-03"})

    def test_text_change_resets_since_by_agent(self):
        reg = {"rules": {}}
        rsi_registry.update_registry(reg, {"L01": "옛"}, date(2026, 12, 1), {}, {"claude": {"L01": "옛"}})
        rsi_registry.update_registry(reg, {"L01": "새"}, date(2026, 12, 4), {}, {"claude": {"L01": "옛"}})
        e = reg["rules"]["L01"]
        self.assertEqual((e["text_since"], e["since_by_agent"]), ("2026-12-04", {}))  # 사본이 아직 옛 문구
        rsi_registry.update_registry(reg, {"L01": "새"}, date(2026, 12, 5), {}, {"claude": {"L01": "새"}})
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-12-05"})

    def test_existing_registry_backfills_claude_since(self):
        reg = {"rules": {"L01": {"id": "L01", "text": "문구", "adopted": "2026-10-27", "text_since": "2026-11-01",
                                 "origin": "", "removed": None, "match": "direct"}}}
        changed = rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 2), {},
                                               {"claude": {"L01": "문구"}, "codex": {"L01": "문구"}})
        self.assertEqual(changed, [])
        self.assertEqual(reg["rules"]["L01"]["since_by_agent"], {"claude": "2026-11-01", "codex": "2026-12-02"})
        reg2 = {"rules": {"L01": dict(reg["rules"]["L01"])}}
        del reg2["rules"]["L01"]["since_by_agent"]
        rsi_registry.update_registry(reg2, {"L01": "문구"}, date(2026, 12, 2), {})  # 사본을 안 주면 손대지 않는다
        self.assertNotIn("since_by_agent", reg2["rules"]["L01"])

    def test_hand_edited_source_still_parses(self):
        # 최종 검토 지적: 닫는 --- 를 지움, 제목 뒤 공백 → 규칙이 통째로 빠지지 않는다
        broken = SOURCE.replace("created: 2026-11-27T11:20\n---\n", "created: 2026-11-27T11:20\n") \
            .replace("## 전역\n", "## 전역  \n").replace("## 프로젝트 fe-cf\n", "## 프로젝트 fe-cf \n")
        self.write_source(broken)
        rules = rsi_registry.read_source_rules(self.vault)
        self.assertEqual(len(rules), 5)
        self.assertIn("L01", rules)
        self.assertIn("C--cubecore-fe-cf/feedback-fix-by-part.md", rules)

    def test_briefly_removed_rule_keeps_dates(self):
        reg = {"rules": {}}
        rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 11, 1), {}, {"claude": {"L01": "문구"},
                                                                               "codex": {"L01": "문구"}})
        before = dict(reg["rules"]["L01"])
        rsi_registry.update_registry(reg, {}, date(2026, 12, 3), {}, {"claude": {}, "codex": {}})  # 반쯤 쓴 원본
        self.assertEqual(reg["rules"]["L01"]["removed"], "2026-12-03")
        changed = rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 4), {},
                                               {"claude": {"L01": "문구"}, "codex": {"L01": "문구"}})
        self.assertEqual(changed, ["L01"])
        after = reg["rules"]["L01"]
        self.assertIsNone(after["removed"])
        self.assertEqual((after["text_since"], after["adopted"], after["since_by_agent"]),
                         (before["text_since"], before["adopted"], before["since_by_agent"]))  # 판정 기간이 이어진다
        # 오래 빠졌다 돌아오거나(RESTORE_DAYS 넘음) 문구가 다르면 새 규칙으로 센다
        rsi_registry.update_registry(reg, {}, date(2026, 12, 5), {})
        rsi_registry.update_registry(reg, {"L01": "문구"}, date(2026, 12, 20), {}, {"claude": {"L01": "문구"}})
        self.assertEqual(reg["rules"]["L01"]["text_since"], "2026-12-20")


if __name__ == "__main__":
    unittest.main()
