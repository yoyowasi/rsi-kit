# RSI 킷 범용화 작업 계획

**목표:** Claude만, Codex만, 둘 다 쓰는 경우 모두, 그리고 Windows·맥·Linux 어디서나 RSI 킷이 설치되고 판정까지 돈다. 규칙은 볼트 원본에서 읽고 Codex 대화도 판정한다. 판정은 규칙마다 하나만 내고, 에이전트별 교정 수를 같이 보여 준다.

**설계:** `docs/universal-design.md` (2026-12-01 승인). 이 계획에 없는 결정은 설계를 따른다.

**기반:** 브랜치 `feat/universal`. 아직 push하지 않은 1·2순위 커밋 `8160858` 위에서 시작한다. 지금 시험은 199개다.

## 모든 작업에 걸리는 약속

- Python 3.9+ 표준 라이브러리만 쓴다. `write_text(newline=)`·`match`·실행 중 `X | Y` 타입은 쓰지 않는다. `install.ps1`은 ASCII 문자만 쓴다.
- 시험은 실제 홈을 건드리지 않는다. 시험할 때 다음 환경 변수를 임시 폴더로 바꾼다.
  - 지금 있는 것: `RSI_KIT_HOME`, `RSI_CLAUDE_DIR`, `SECOND_BRAIN_HOME`, `BRAIN_DIR`
  - 새로 만드는 것: `RSI_CODEX_HOME`
  - 실제 `claude -p`·`codex exec` 호출은 하지 않는다. 가짜 실행 파일을 쓴다.
- **잠금:** 사람이 소유하는 채점 기준(`~/.rsi-kit/spec/`)은 형식을 바꾸지 않는다.
  - `spec/rules.json`의 `opportunity.tools`는 Claude 도구 이름 그대로 둔다. Codex 쪽 이름을 거기에 맞춘다.
- **이어 쓰기:** 작성자의 `~/.rsi-kit/` 기록이 그대로 이어져야 한다.
  - 지금 registry id(`L06`, `<key>/<file>.md`)
  - 발췌 파일 형식
  - 기본 채점 모델(claude/haiku)일 때의 `judge_hash`
- 다른 도구의 hook 그룹(Orca, 세컨드 브레인)은 그대로 둔다.
  - 설정 파일은 바뀔 때만 `<파일>.bak-<날짜시각>`으로 백업한 뒤 원자적으로 쓴다.
  - 원래 줄바꿈과 BOM을 지킨다.
- 베껴 오는 코드에는 `# 출처: second-brain-kit <파일> 의 <이름>` 주석을 단다. v1과 같은 방식이다.
- **커밋·push는 사용자가 요청할 때만 한다**(판단 방식 10번).
  - 작업 하나가 끝나면 바꾼 파일만 `git add`해 체크포인트를 남긴다.
  - `git add -A`는 쓰지 않는다.
- 작업마다 끝에 `python -B -m unittest discover -s tests`가 모두 통과해야 한다.

## 검토할 때 볼 것

1. **작성자 기록 이어 쓰기**
   - 업그레이드 뒤 `rsi status`의 규칙 수와 판정이 같아야 한다. 에이전트 열만 늘어난다.
   - `judgments.jsonl` 캐시를 다시 만들지 않아야 한다.
2. **사람이 Obsidian에서 고친 원본**
   - 탭 들여쓰기, `updated:` 같은 frontmatter 키, 모르는 줄이 있어도 규칙 줄만 읽는다.
   - 읽다가 멈추지 않는다.
3. **Codex 코드 모드 읽기**
   - 정규식으로 못 읽는 호출은 기회를 덜 세는 쪽으로만 틀려야 한다.
   - 없는 도구 호출을 만들어 내면 안 된다.
4. **잠금 hook이 고장 났을 때**
   - 막지 않는다(v1 원칙).
   - 모르는 Codex 입력 모양에서도 예외로 멈추지 않는다.

---

### 작업 1: 실측 (사용자 승인과 조작 필요, 코드 없음)

**하는 일**
1. **Codex 데스크톱 앱 코드 모드에서 PreToolUse가 도는지 본다.**
   - 먼저 `~/.codex/hooks.json`을 백업한다.
   - 그다음 PreToolUse 그룹 하나를 맨 뒤에 붙인다. 이 hook은 받은 입력의 `tool_name`과 `tool_input` 키 이름, 앞 80자만 임시 파일에 적고, 막지 않는다.
   - 사용자가 **설정 > Hooks**에서 신뢰하고, Codex에게 셸 명령 하나와 파일 편집 하나를 시킨다.
   - 기록을 읽은 뒤 `hooks.json`을 바이트 그대로 되돌리고 시험 파일을 지운다.
2. **채점용 `codex exec`를 한 번 부른다.**
   - 플래그는 설계 3절대로 격리한다.
   - 개인 정보가 없는 고정 입력 하나를 넣고, 모델은 `models_cache.json`의 첫 모델을 쓴다.
   - 볼 것: 종료 코드, `-o` 파일, 로그인을 다시 쓰는지, 걸린 시간.

**결과:** 설계 3절에 실측 결과를 적는다.
- 코드 모드에서 도구마다 PreToolUse가 돌지 않으면, 5.5의 README 문구를 "Codex에서는 일부만 잠긴다"로 정한다.
- `codex exec`가 실패하면 설치 질문에서 codex 채점에 "실측 실패" 주의를 붙인다.

**완료(2026-12-01):**
- PreToolUse는 코드 모드 안쪽 도구마다 돈다. 셸은 `Bash`, 편집은 `apply_patch`(패치 본문)로 넘어오고, `mcp__node_repl__js`도 hook에 잡힌다.
- `codex exec` 채점은 성공했다(5초, 로그인 그대로, 호출 한 번에 약 1만 7천 토큰).
- `hooks.json`은 바이트 그대로 되돌렸다(sha 앞자리 `9e5119339cff7c8b`).
- `config.toml`에는 Codex가 쓴 시험 hook 신뢰 항목이 남는다. 다른 hash라 해가 없다.
- 자세한 결과는 설계 3절에 있다.

---

### 작업 2: 위치와 설정 (`hooks/rsi_common.py`)

**파일:** `hooks/rsi_common.py`, `tests/test_common.py`

**하는 일**
- `hooks_dir()`를 둔다. 값은 `kit_dir()/"hooks"`다.
- `log()`가 쓰는 곳을 `kit_dir()/"rsi.log"`로 바꾼다.
- `codex_home()`을 둔다. 찾는 순서는 `RSI_CODEX_HOME` → `CODEX_HOME` → `~/.codex`다.
- `config()`를 둔다.
  - `kit_dir()/"config.json"`을 읽는다.
  - 기본값: `agents=["claude"]`, `judge_backend="claude"`, `judge_model="haiku"`, `codex_exe=None`
  - 잘못된 값은 기본값으로 읽는다.
- `codex_exe()`를 둔다. 찾는 순서는 config → PATH → `%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe`다(세컨드 브레인 `codex_exe`를 베낀다).

**시험**
- `test_log_goes_to_kit_dir`
- `test_config_defaults_and_bad_values`
- `test_codex_home_env_order`
- `test_codex_exe_search_order`

**완료(2026-12-02):**
- `rsi_common`에 `hooks_dir`·`codex_home`·`config`·`codex_exe`를 넣었고, 로그는 `~/.rsi-kit/rsi.log`로 옮겼다.
- codex 채점에서 모델이 없으면 `config()`는 `judge_model=None`을 돌려준다. 이것을 사용자에게 알리는 일은 부르는 쪽(작업 5)이 한다.
- 시험 5개를 더했고(`test_hooks_dir_is_under_kit` 포함), 로그 경로를 보던 시험 6곳도 새 위치로 옮겼다. 전체 204개 통과.

---

### 작업 3: 규칙 원본 읽기와 에이전트별 적용일 (`hooks/rsi_registry.py`, `hooks/rsi.py`)

**파일:** `hooks/rsi_registry.py`, `hooks/rsi.py`(`_current_rules`·`_update_registry`·`cmd_status`), `tests/test_registry.py`, `tests/fixtures/source/배운 규칙.md`(새 파일)

**하는 일**
- `read_source_rules(vault) -> Optional[Dict[id, 문구]]`
  - `## 전역`의 `- [Lnn] 문구`를 읽는다.
  - `## 프로젝트 …`의 `<!-- key: K -->`와 `- [Pnn] 문구`, 하위 줄 `file: F`를 읽는다.
  - 하위 줄 들여쓰기는 두 칸 이상이나 탭이다.
  - id는 `Lnn`, `K/F`이고, `file:`이 없으면 `K/dream-Pnn.md`다.
  - 원본 파일이 없으면 None을 돌려준다.
  - 모르는 줄과 frontmatter는 건너뛴다.
- `p_ids(vault) -> Dict["Pnn", id]`: Codex 사본의 `[Pnn]`을 rsi id로 바꾸는 표다.
- `agent_copy_rules(agent) -> Dict[id, 문구]`
  - claude: 지금의 `read_global_rules(CLAUDE.md)`와 `read_memory_rules(projects)`를 쓴다.
  - codex: `AGENTS.override.md`가 있으면 그것을, 없으면 `AGENTS.md`를 읽는다.
    - `brain:rules` 구역의 `- [Lnn] 문구`와 `- [Pnn] (…에서만) 문구`를 읽는다.
    - `(…에서만) ` 앞말은 떼고, `p_ids`로 rsi id에 맞춘다.
- `update_registry`
  - 사실(문구, 채택일, 삭제일)은 원본에서 따라간다. v1이 CLAUDE.md에서 하던 일을 원본으로 바꾼다.
  - `since_by_agent[agent]`는 config의 에이전트마다 적는다. 그 사본에 **원본 문구와 같은 줄**이 처음 보인 날이다.
  - 원본 문구가 바뀌면 `since_by_agent`를 비운다.
  - 기존 항목에 `since_by_agent`가 없으면 `claude`는 `text_since`로 채운다.
- `rsi.py`
  - 원본이 없으면 수집 단계에서 registry를 건드리지 않는다.
  - `rsi status`와 세션 시작 알림에 "규칙 원본 없음 — 세컨드 브레인 킷 설치·`sb rules import`" 한 줄을 낸다(하루 한 번).

**시험**
- `test_source_global_and_project_ids`
- `test_source_tab_and_frontmatter_tolerated`
- `test_source_missing_returns_none`
- `test_codex_copy_strips_project_prefix`
- `test_since_by_agent_first_seen`
- `test_text_change_resets_since_by_agent`
- `test_existing_registry_backfills_claude_since`
- `test_status_says_source_missing`

**완료(2026-12-02):**
- `rsi_registry`에 다음을 넣었다: `read_source`·`read_source_rules`, `read_codex_copy`, `agent_copy_rules`, `update_registry(copies=)`의 `since_by_agent`.
- `rsi.py`는 규칙을 원본에서 읽는다. 원본이 없으면 registry를 건드리지 않고, `status`·`collect`·`init`(종료 코드 1)과 세션 시작(하루 한 번)에 `[rsi] 규칙 원본…`을 알린다.
- 새 항목의 Claude 적용일은 `text_since`(v1과 같은 기간)다. 설계 5.2에 적었다.
- 시험 12개를 더했다. registry 9개, CLI 3개다.
  - CLI 시험은 볼트 원본에서 규칙을 읽게 바꿨다.
  - 전체 216개가 통과했다.
- **실데이터 확인(읽기만):** 이 PC의 원본, `~/.rsi-kit/registry.json`, v1 방식 읽기가 모두 같은 33개 규칙이고, id와 문구가 하나도 다르지 않다. 업그레이드해도 판정 기간이 다시 시작되지 않는다.

---

### 작업 4: Codex 대화 모으기 (`hooks/rsi_transcript.py`)

**파일:** `hooks/rsi_transcript.py`, `tests/test_transcript.py`, `tests/fixtures/codex/`(rollout 두 모양)

**하는 일**
- `codex_threads(since)`
  - `codex_home()/state_5.sqlite`를 `file:…?mode=ro`로 연다.
  - `source IN ('vscode','cli')`인 스레드만 고르고, 제외 폴더는 뺀다.
  - DB가 없거나 잠겨 있으면 빈 목록을 돌려주고 로그에 남긴다.
- `parse_codex_rollout(path, start) -> (발췌 줄들, 전체 줄 수, cwd)`
  - 읽는 기록:
    - `response_item/message`: role user·assistant
    - `function_call`: `shell`·`apply_patch`
    - `custom_tool_call`: `exec`
  - 사람 말에서는 맥락 태그 블록을 뺀다. 세컨드 브레인 `codex_user_text`와 `_TAGS`를 베낀다.
  - 도구 이름 맞추기는 설계 5.3대로 한다.
    - 코드 모드는 `tools\.(\w+)\(`로 찾는다.
    - `exec_command`는 `cmd`나 `command` 문자열 리터럴을 인자로 뽑는다.
    - `apply_patch`는 패치의 `*** (Update|Add|Delete) File: 경로`를 뽑는다.
  - 발췌 줄 모양은 Claude 줄과 같게 하고 `agent: "codex"`를 단다.
- `collect(since)`
  - config의 에이전트마다 모은다.
  - Codex 상태 키는 `codex:<스레드 id>`로, 이어 읽을 줄 번호를 `state.json`에 둔다.
  - Claude 줄에는 `agent: "claude"`를 단다.
  - `load_excerpts`는 `agent`가 없는 옛 줄을 claude로 읽는다.

**시험**
- `test_codex_code_mode_tools_normalized`
- `test_codex_function_call_tools_normalized`
- `test_codex_context_blocks_removed`
- `test_codex_incremental_read`
- `test_codex_threads_filters_source_and_excludes`
- `test_codex_missing_db_is_empty`
- `test_old_excerpt_rows_read_as_claude`
- `test_unparsed_exec_creates_no_tool`(검토할 것 3)

**완료(2026-12-02):**
- `rsi_transcript`에 다음을 넣었다: `parse_codex_rollout`, `codex_threads`, `codex_user_text`(복사), 코드 모드·function_call·local_shell 도구 이름 맞추기.
  - 패치 경로는 JS 글자열 안과 실제 줄바꿈 글을 따로 읽는다. `C:\\x\\new`의 `\n`에서 끊기지 않게 하기 위해서다.
- `collect`는 config의 에이전트 것만 모은다. 발췌에 `agent`를 달고, 옛 발췌는 claude로 읽는다.
- **계획과 다른 점:** 스레드별 "이어 읽을 줄 번호"를 두지 않았다. 바뀐 스레드는 통째로 다시 읽고 id로 겹침을 뺀다(Claude와 같은 방식, 설계 5.3에 적음).
- 시험 9개를 더했다(`test_code_mode_command_forms`, `test_collect_only_configured_agents_and_dedupes` 포함). 전체 225개 통과.
- **실데이터(읽기만):** 최근 14일 Codex 스레드 14개를 모두 읽었다(압축 0). 발췌는 18개, 그중 사람 말이 있는 것이 15개다. Bash·Edit 118건 중 8건(`cmd:변수`)만 인자를 못 뽑았다.

---

### 작업 5: 판정 합치기, 에이전트 열, 채점 모델 (`rsi_judge`, `rsi_inbox`, `rsi_model`, `rsi_spec`, `rsi.py`)

**파일:** 위 네 모듈과 `hooks/rsi.py`, `tests/test_judge.py`, `tests/test_inbox.py`, `tests/test_model.py`, `tests/test_spec.py`, `tests/test_cli.py`

**하는 일**
- **판정 기간**
  - 발췌의 `agent`에 해당하는 `since_by_agent` 날짜부터 센다. 날짜가 없으면 그 규칙에서 뺀다.
  - 지금 `window_start`·`tool_opportunity_sessions`·`_sessions`가 발췌마다 에이전트를 본다.
- **판정은 하나다.**
  - `rule_verdict`는 합친 수로 v1 판정을 낸다.
  - 결과에 `by_agent: {"claude": {"corr", "opp"}, "codex": {...}}`를 더한다.
- **표시**
  - `rsi_inbox` 표에 설치한 에이전트마다 `Claude 교정/기회` 열을 둔다(Codex도 같다).
  - `rsi status` 규칙 줄에 `(Claude 1/12 · Codex 0/3)`을 붙인다.
  - `enforce: pretooluse`인 hook 후보에는 "Claude·Codex 둘 다에 걸어야 함"을 붙인다.
- **채점 모델**
  - `rsi_model.ask_model(system, prompt, backend, model, timeout)`로 바꾼다. claude 경로는 지금 그대로 둔다.
  - codex 경로는 세컨드 브레인 `_ask_codex`를 베낀다.
    - 플래그는 설계 3절대로 쓴다.
    - 작업 폴더는 `mkdtemp`로 만들고 `rmtree(ignore_errors=True)`로 지운다.
    - 로그인 오류는 `AuthError`로 구분한다.
    - 호출 한 번의 기본 비용이 크므로(약 1만 7천 토큰, 작업 1), codex 채점은 한 번에 묶는 발췌 크기를 claude보다 크게 잡는다.
- **`judge_hash`**
  - `(backend, model) != ("claude", "haiku")`일 때만 hash 글에 `backend/model`을 더한다.
  - 그래서 기본값이면 hash가 지금과 같다.
- 로그인 안내도 채점 도구에 맞춘다(`claude auth login` / `codex login`).

**시험**
- `test_window_per_agent`
- `test_excerpt_before_agent_since_ignored`
- `test_single_verdict_with_by_agent_counts`
- `test_inbox_table_agent_columns`(에이전트 하나, 둘)
- `test_status_shows_agent_counts`
- `test_judge_hash_unchanged_for_default_model`
- `test_judge_hash_changes_for_codex_backend`
- `test_ask_model_codex_argv_and_stdin`(가짜 codex)
- `test_codex_auth_error`
- `test_pretooluse_candidate_mentions_both_agents`

**완료(2026-12-02):**
- **판정 기간:** `rsi_judge`에 `agent_start`·`in_window`를 넣어 에이전트별로 판정 기간을 센다. `_pending`도 에이전트별로 가장 이른 날부터 발췌를 보낸다. `rule_verdict`는 판정을 하나만 내고 `by_agent`에 에이전트별 수를 남긴다.
- **채점 모델:**
  - `rsi_model.ask_model(…, backend=)`에 codex 경로를 넣었다. 격리 플래그를 쓰고, 지시·본문은 stdin으로만 넘기고, 임시 폴더는 지운다. 로그인 오류는 따로 구분한다. 시험용으로 `RSI_CODEX_EXE`를 받는다.
  - `rsi_spec.load_spec`이 config의 채점 도구·모델을 싣는다.
  - `judge_hash`는 claude/haiku일 때 v1 공식 그대로다(시험으로 v1 공식과 같은지 확인).
- **표시:**
  - 인박스 판정표와 `rsi status`에 에이전트별 수를 보여 준다.
  - pretooluse 후보에는 "둘 다에 걸어야 함"을 붙인다.
  - 로그인 안내는 채점 도구에 맞춘다.
  - codex인데 모델이 없으면 판정 전에 멈춘다(시도로 치지 않는다).
- **계획과 다른 점:**
  - 에이전트 열은 에이전트가 둘 이상일 때만 둔다(설계 5.4에 적음).
  - codex 묶음 크기는 claude와 같게 뒀다. 기본 120KB 묶음에서 호출 한 번의 기본 비용(약 1만 7천 토큰)이 차지하는 몫이 이미 작고, 더 키우면 시간 초과 위험이 커진다.
- 시험 14개를 더했다(judge 4, model 4, spec 1, inbox 2, cli 3). 전체 239개 통과.
- **실데이터 판정 비교는 하지 않았다.** 판정 기준(`~/.rsi-kit/spec`)은 잠금 대상이라 에이전트가 읽어 복사하지 않는다. 업그레이드 전후 비교는 작업 10에서 허용된 `rsi.py status` 출력으로 한다.

---

### 작업 6: 잠금 hook의 Codex 입력 (`hooks/rsi-guard.py`)

**파일:** `hooks/rsi-guard.py`, `tests/test_guard.py`

**하는 일**
- **지키는 경로**
  - `.rsi-kit/spec`
  - `.rsi-kit/hooks/rsi`(`rsi.log`는 이제 hooks 밖에 있다)
  - 옛 `.claude/hooks/rsi`(`rsi.log` 제외)
- **허용하는 CLI 명령**
  - 새 경로의 `rsi.py init|collect|judge|status`도 허용한다.
  - `py -3`, `python`, `python3` 뒤에 두 경로 중 하나가 오면 허용한다.
- **Codex `apply_patch`**
  - `tool_input.command`의 패치 본문에서 `*** (Update|Add|Delete) File:` 경로와 `*** Move to:` 경로를 찾는다.
  - 찾은 경로는 편집 도구와 같은 검사로 본다. `rules.draft.json`은 허용한다.
- `tool_name: Bash`의 Codex 입력은 지금 셸 검사로 그대로 덮인다. 모르는 모양이면 막지 않는다.
- `mcp__node_repl__js`의 `tool_input.code`는 셸 명령과 같은 검사로 본다(작업 1 실측).
- 막을 때 내는 JSON은 v1 그대로다.

**시험**
- `test_codex_apply_patch_spec_blocked`
- `test_codex_apply_patch_draft_allowed`
- `test_codex_apply_patch_move_into_hooks_blocked`
- `test_codex_bash_new_hooks_path_blocked`
- `test_cli_allowed_for_new_path`
- `test_codex_node_repl_spec_write_blocked`
- `test_legacy_path_still_guarded`
- `test_unknown_codex_input_not_blocked`

**완료(2026-12-02):**
- `rsi-guard`가 지키는 곳:
  - `~/.rsi-kit/spec`
  - `~/.rsi-kit/hooks`(폴더째)
  - 옛 `~/.claude/hooks/rsi*`
- Codex 입력도 검사한다.
  - `apply_patch`는 패치 본문의 `*** Update/Add/Delete File:`·`*** Move to:` 경로를 보고, 상대 경로는 hook 입력의 `cwd` 기준으로 본다.
  - `mcp__node_repl__js`는 `code`를 셸 명령처럼 본다.
- 허용하는 CLI 명령은 새 경로 `rsi.py init|collect|judge|status`를 포함한다.
- **v1부터 있던 빈틈도 같이 막았다:** `~/.rsi-kit` 폴더째 가리키는 명령(`rm -rf`·`cd`)과 와일드카드(`~/.rsi-kit/*`·`sp?c`). 설계 5.5에 적었다.
- 시험 9개를 더했다(`test_codex_apply_patch_relative_path_uses_cwd`, `test_kit_root_and_glob_blocked` 포함). 전체 248개 통과.
- 이 PC에 깔린 v1 잠금 hook은 그대로다. 새 잠금은 작업 10 설치 때 들어간다.

---

### 작업 7: 설치 질문, 설치 스크립트, CI

**파일:** `tools/setup.py`(다시 씀), `install.ps1`, `install.sh`, `tests/test_setup.py`, `tests/test_py39_compat.py`(세컨드 브레인 킷에서 베낌), `.github/workflows/tests.yml`(새 파일)

**하는 일**
- **흐름:** 설계 5.6대로 찾기, 묻기, 계획, 적용 순서로 간다.
  - 종료 코드는 0/2/3이다.
  - 받는 옵션: `--yes`, `--agents`, `--judge-backend`, `--judge-model`, `--home`, `--claude-dir`, `--codex-home`, `--python`, `remove`
- **첫 질문(2026-12-02 사용자 요청):** 설치를 대화형으로 하면 맨 먼저 "어느 에이전트를 쓰나요? 1) Claude만 2) Codex만 3) 둘 다"를 묻는다.
  - 기본값은 세컨드 브레인 `agents`다. 기본값이 있어도 이 질문은 건너뛰지 않는다.
  - `--agents`를 주면 묻지 않는다.
  - 고른 에이전트 것만 등록하고, 대화도 그 에이전트 것만 모은다.
- **찾기**
  - 세컨드 브레인 `config.json`의 vault·agents·model_backend·model을 읽는다.
  - Claude 폴더, Codex 폴더, codex 실행 파일, `models_cache.json`, 규칙 원본이 있는지 본다.
  - 옛 v1 설치(`settings.json`의 `$HOME/.claude/hooks/rsi…`)가 있는지 본다.
- **적용**
  - hook 파일을 `~/.rsi-kit/hooks`로 복사한다.
  - Claude `settings.json`의 옛 rsi 등록은 제자리에서 새 경로로 바꾼다. 없으면 새로 등록한다. matcher는 v1과 같다.
  - Codex `hooks.json`에는 SessionStart와 PreToolUse(matcher `^Bash$|apply_patch|Edit|Write|mcp__node_repl__js`) 그룹을 맨 뒤에 붙인다.
    - 같은 명령이 이미 있으면 그대로 둔다.
    - 명령이 바뀌면 다시 신뢰해야 한다고 안내한다.
  - `~/.rsi-kit/config.json`을 쓴다. 이미 있으면 다른 키는 남긴다.
- **명령 모양:** 세컨드 브레인 킷과 같은 규칙을 쓴다.
  - Claude: `<py> "$HOME/.rsi-kit/hooks/rsi.py" hook-session-start`, `<py> "$HOME/.rsi-kit/hooks/rsi-guard.py" || true`
  - Codex: 펼친 절대 경로를 쓴다. 맥·Linux에서는 python 경로도 절대 경로로 쓴다.
- **마무리 안내**
  - Codex 앱 **설정 > Hooks**에서 신뢰하라고 알린다.
  - 옛 `~/.claude/hooks/rsi*.py`는 직접 지워도 된다고 알린다.
  - `rsi init` 다음 단계를 알린다.
  - 채점 도구 실행 파일이 없으면 실패로 보고 종료 코드 3을 낸다.
- **`install.ps1`·`install.sh`**
  - 세컨드 브레인 킷과 같은 모양이다. `PositionalBinding=$false`, `-Agents` 배열, 종료 코드를 그대로 넘긴다.
  - 옵션은 `-JudgeBackend`·`-JudgeModel`이다.
- **CI**
  - Windows·macOS·Ubuntu에서 Python 3.9·3.13으로 돌린다. 3.9 Linux는 ubuntu-24.04다(세컨드 브레인과 같다).
  - `push: main`과 `pull_request`에서 돈다.

**시험**
- `test_install_claude_only`
- `test_install_codex_only`
- `test_install_both`
- `test_upgrade_from_v1_rewrites_in_place`
- `test_orca_groups_kept`
- `test_no_second_brain_exit_2`
- `test_source_missing_warns_but_installs`
- `test_config_defaults_from_second_brain`
- `test_judge_backend_missing_exit_3`
- `test_remove_both`
- `test_install_ps1_exit_code_passthrough`(Windows만)
- 지금 있는 `test_setup.py`의 멱등·백업·깨진 JSON 시험은 새 흐름에 맞춰 남긴다.

**완료(2026-12-02):**
- **누가 무엇을:**
  - 구현자(opus)가 짰다: `tools/setup.py`, `install.ps1`(ASCII), `install.sh`, `tests/test_setup.py`, `tests/test_py39_compat.py`, `.github/workflows/tests.yml`
  - 내가 검토하고 고쳤다:
    - **Codex 잠금 명령 막힘 문제:** `python 없는파일.py`는 종료 코드 2로 끝나는데, Codex는 이를 '막기'로 읽는다. 그래서 파일이 지워지면 모든 셸·편집이 막혔다. 이제 Python 안에서 파일이 있을 때만 돌린다(`setup.GUARD_SHIM`).
    - **판정 때 claude 찾기:** 설치 질문처럼 `~/.local/bin`도 본다(`rsi_model._find_claude`).
- **계획과 다른 점(구현자 판단, 받아들임):**
  - 기본값 순서는 이전 `~/.rsi-kit/config.json` → 세컨드 브레인 → 찾은 값이다. 다시 설치할 때 채점 모델이 말없이 바뀌지 않게 하려는 것이다.
  - 설정 파일이 깨졌을 때와 codex인데 모델이 없을 때(묻지 않는 설치)는 종료 코드 2로 멈춘다.
  - v1 시험 중 일부는 새 흐름에 맞게 바꾸거나 뺐다. `~/.rsi-kit`를 만들지 않는다는 시험, 실제 install.ps1 실행 시험이 그렇다.
- **시험:** 전체 278개 통과, 1개 건너뜀(install.sh 실제 실행은 POSIX에서만 돈다).
- **이 PC 설치 미리 보기(읽기만, `--agents claude`):** claude/haiku로 채점한다. hook을 `~/.rsi-kit/hooks`로 복사하고, `settings.json`의 v1 등록은 제자리에서 바꾼다. Codex는 건드리지 않는다.
- **확인하지 못한 것:** 맥·리눅스와 CI 자체(push 전), Python 3.9 실행(AST 검사만), Codex 신뢰 뒤 실제 실행, install.ps1 실제 실행.

---

### 작업 8: 문서

**파일:** `README.md`, `docs/design.md`(맨 위 한 줄), `docs/universal-design.md`(실측 반영)

**하는 일**
- README 첫머리:
  - 세컨드 브레인 킷 주소 https://github.com/yoyowasi/second-brain-kit
  - "같이 설치하는 전제"와 설치 순서
- README에 더 적을 것:
  - Claude·Codex·Windows·맥 설치
  - Codex hook 신뢰(설정 > Hooks)
  - 판정표의 에이전트 열을 읽는 법
  - 채점 도구를 고르는 법과 바꾸면 다시 채점한다는 것
  - 알려진 한계: Codex 정규식 읽기, 잠금이 일부만 걸릴 수 있음(작업 1 결과), 압축된 옛 Codex 대화는 못 읽음
  - 옛 설치에서 옮기기
- `docs/design.md` 맨 위에 "범용화 변경은 universal-design.md" 한 줄을 넣는다.
- 문서와 코드를 맞추는 시험(`test_readme_*`)은 세컨드 브레인 킷처럼 필요한 곳에만 둔다. 예: 수동 실행 명령, 옵션 이름.

**완료(2026-12-02):**
- **README:** 문서 작성 담당(opus)이 코드와 대조하며 고쳤다. 고친 곳:
  - 머리: 세컨드 브레인 킷 주소, 같이 설치하는 전제, 설치 순서
  - 규칙 원본, Codex 수집, 판정·에이전트 열
  - 설치(옵션·질문·종료 코드·등록 예·설정 > Hooks)
  - 잠금 hook(막는 범위 표·한계), 경로·환경 변수, 문제 해결, 제거, 한계, 개발
  - 옛 경로는 옮기기·옛 파일 안내에만 남겼다.
  - `docs/design.md` 맨 위에 안내 한 줄을 넣었다.
- **검토 때 고친 코드:** 빈 `AGENTS.override.md`가 있으면 Codex 사본을 못 보던 문제를 고쳤다. 이제 세컨드 브레인처럼 내용이 있을 때만 override를 쓴다. 시험도 보강했다.
- **설계 문서를 코드에 맞춰 바로잡은 곳(5.2·5.3):**
  - 원본이 없을 때 판정은 마지막 registry로 계속한다.
  - Codex 정규식이 놓친 호출은 "판단 불가" 쪽으로 기운다.
  - 사본은 brain 블록에서 읽는다.
- **시험:** 전체 278개 통과(1개 건너뜀).

---

### 작업 9: 브랜치 전체 검토와 한 번에 고치기

1. 가장 강한 모델 한 명이 브랜치 전체를 검토한다. 기준은 설계, 이 계획, 검토할 때 볼 것이다.
2. 지적은 한 사람이 한 번에 고친다.
3. 고친 범위만 다시 검토한다.
4. 남은 지적은 판정해서 기록으로 남긴다.

---

**작업 9 완료(2026-12-02):**
- **전체 검토(opus):** Critical 0, Important 2, Minor 7. 지적은 한 번에 고쳤고, 고친 범위만 다시 검토(sonnet)한 결과 모두 해결됐다.
  - 새로 생긴 문제는 Low뿐이었다. 그중 3건(status에 "규칙을 하나도 못 읽음" 표시, README 두 곳)은 바로 고쳤다.
  - 전체 285개 통과, 1개 건너뜀.
- **고친 것:**
  - I1: 원본 형식 깨짐에 강하게 했다. 제목 공백·닫히지 않은 frontmatter를 견디고, 규칙이 0개면 갱신하지 않으며, 7일 안에 돌아온 규칙은 날짜를 이어 쓴다.
  - I2: 고르지 않은 에이전트가 있으면 "잠금 없음"을 경고한다.
  - M3: 코드 모드에서 없는 호출을 만들지 않는다(글자열·괄호 범위).
  - M4: `config.json`을 잠근다.
  - M5: `codex_home`을 저장한다.
  - M6: v1에서 올리면 claude/haiku를 유지한다.
  - M9: 쓰지 않는 `hooks_dir`를 지웠다.
- **판정(Ruling, 틀렸을 때 드는 비용):**
  - Ruling: I2는 경고만 하고 Codex 잠금을 자동으로 걸지 않는다(사용자 결정: 이 PC는 Claude만).
    - 틀렸을 때: 이 PC에서 Codex를 다시 쓰면 그 세션이 판정 기준을 고칠 수 있다.
  - Ruling: 원본에서 규칙이 "절반 넘게 한꺼번에 빠지면 갱신 안 함" 규칙은 넣지 않았다. 일부러 여러 규칙을 지운 경우까지 막게 되기 때문이다. 대신 0개일 때만 막고, 7일 안에 돌아오면 날짜를 이어 쓴다.
    - 틀렸을 때: 반쯤 깨진 원본이면 일부 규칙이 7일 안에서 잠깐 '사라짐'이 된다.
  - Ruling: M7(맥 Codex 앱 번들 경로)은 문서로만 남겼다. 경로를 확인하지 못했기 때문이다.
    - 틀렸을 때: 맥에서 Codex 앱만 쓰는 지인이 `codex_exe`를 손으로 적어야 한다.
  - Ruling: M8(`--python`에 전체 경로를 주면 PowerShell에서 Codex 잠금 명령이 깨짐)은 고치지 않았다. 설치 스크립트는 경로를 넘기지 않는다.
    - 틀렸을 때: 손으로 경로를 준 Windows 사용자는 Codex 잠금이 걸리지 않는다(막는 쪽이 아니라 통과 쪽으로 틀림).
  - Ruling: Low로 남긴 것은 두 가지다. 주석 안 따옴표가 뒤 호출을 가리는 것(덜 세는 쪽), 닫히지 않은 frontmatter 뒤의 가로줄 `---`. 둘 다 받아들인다.
    - 틀렸을 때: 기회를 조금 덜 센다, 드문 손편집에서 위쪽 규칙을 놓친다.
  - Ruling: codex 채점이 Codex 전역 `AGENTS.md`를 함께 읽는지는 확인하지 못했다. README 한계로 적었다.
    - 틀렸을 때: codex 채점이 개인 지침의 영향을 받는다(claude 채점은 해당 없음).

### 작업 10: 작성자 PC 실제 설치 (사용자 승인 필요)

1. **백업:** `~/.rsi-kit/` 전체와, 고칠 `settings.json`·`hooks.json`을 따로 백업한다.
2. **설치 전 기록:**
   - `rsi status` 출력을 남긴다. 명령은 `py -3 ~/.claude/hooks/rsi.py status` 하나만 쓴다. 잠금 hook이 이 모양만 허용한다.
   - `judgments.jsonl` 줄 수를 센다.
3. **설치:** 승인받은 옵션으로 돌린다.
   - **이 PC는 Claude만 쓴다(2026-12-02 사용자 결정): `--agents claude`.**
   - Codex hook은 등록하지 않으므로, Codex 쪽 확인은 시험과 CI로만 한다.
4. **확인**
   - 새 `rsi status`의 규칙 수와 판정이 설치 전과 같고, 에이전트 열만 늘었는지
   - `judgments.jsonl`이 다시 만들어지지 않았는지
   - Orca·세컨드 브레인 hook이 그대로인지
   - Claude 세션 시작에서 수집이 도는지(`~/.rsi-kit/rsi.log`)
   - Codex `hooks.json`이 그대로인지(Claude만 골랐으므로)
5. **보고:** 바꾼 파일, 백업 위치, 사용자가 할 일(Codex 신뢰, 옛 파일 지우기)을 적는다.

**완료(2026-12-02, 사용자 승인 "설치 진행"):**
- **백업:** `~/.rsi-install-backup/2026-12-02_104653`(settings.json, registry/state/judgments/excerpts/verdicts). `spec/`는 설치가 건드리지 않고 잠금 대상이라 따로 복사하지 않았다. 설치도 `settings.json.bak-20261202-104707`을 남겼다.
- **설치:** `install.ps1 -Yes -Agents claude -JudgeBackend claude -JudgeModel haiku` → 종료 코드 0. 계획과 마무리에 "Codex 세션에는 잠금 hook이 걸리지 않는다" 경고가 나왔다.
- **확인:**
  - `settings.json`에서는 rsi 두 줄만 같은 자리에서 새 경로로 바뀌었다(SessionStart 자리 2, PreToolUse 자리 1). 다른 hook과 키는 그대로다. Python 명령은 install.ps1이 고른 `python`(이전 v1은 `py -3`)이다.
  - 설치 전 `rsi status`와 설치 후 새 경로 `status`의 출력이 같다(규칙 29개 판정 줄과 대장에 없음 6개).
  - `judgments.jsonl`은 2457줄 그대로다(채점 캐시를 다시 만들지 않음).
  - 새 코드로 `collect`를 한 번 돌렸다(새 발췌 37개). 그 뒤 살아 있는 규칙 33개 모두 `since_by_agent.claude == text_since`이고, codex 날짜 0개, removed 0개다.
  - 새 잠금 hook이 바로 동작했다. `~/.rsi-kit` 폴더만 가리키는 명령을 막았다.
- **확인 못 한 것:** 세션 시작 hook(`hook-session-start`)은 다음 Claude Code 세션을 열 때 처음 돈다(`~/.rsi-kit/rsi.log`로 확인).
- **사용자 할 일:** 옛 `~/.claude/hooks/rsi*.py`(10개)와 옛 `rsi.log`는 쓰지 않으니 직접 지우면 된다(잠금 때문에 에이전트는 못 지운다).
