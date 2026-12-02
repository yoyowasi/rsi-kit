"""시험용 가짜 codex: `codex exec … -o <파일>` 처럼 동작한다. 실제 모델을 부르지 않는다.
FAKE_CODEX_MODE: ok(답 파일에 JSON) · auth(로그인 오류로 종료 1) · empty(답 없이 종료 0) · fail(종료 2)
FAKE_ARGV_OUT 가 있으면 받은 인자·stdin·작업 폴더를 JSON 으로 남긴다."""
import json
import os
import sys

args = sys.argv[1:]
stdin = sys.stdin.buffer.read().decode("utf-8")
record = os.environ.get("FAKE_ARGV_OUT")
if record:
    with open(record, "w", encoding="utf-8") as f:
        json.dump({"argv": args, "stdin": stdin, "cwd": os.getcwd(),
                   "env": {k: os.environ.get(k) for k in ("RSI_KIT", "BRAIN_JOURNAL")}}, f, ensure_ascii=False)
mode = os.environ.get("FAKE_CODEX_MODE", "ok")
if mode == "auth":
    sys.stderr.write("Error: Not logged in. Run `codex login`.\n")
    sys.exit(1)
if mode == "fail":
    sys.stderr.write("Error: something broke\n")
    sys.exit(2)
if mode == "ok":
    out = args[args.index("-o") + 1]
    with open(out, "w", encoding="utf-8") as f:
        f.write('{"items": []}')
sys.exit(0)
