# RSI 킷 범용화 설계: Claude·Codex·Windows·맥

작성 2026-12-01 · 상태: 사용자 승인 대기 · 브랜치 `feat/universal`(아직 push하지 않은 `8160858` 1·2순위 위)
이 문서는 v1 설계(`docs/design.md`)를 바꾸는 곳만 적는다. 적지 않은 것은 v1 그대로다.

## 1. 왜 하나

- 세컨드 브레인 킷이 Claude Code·Codex(CLI와 데스크톱 앱)·Windows·맥을 지원하게 됐다(second-brain-kit PR #11, 2026-12-01 머지).
- 배운 규칙 원본도 볼트 `99_System/배운 규칙.md` 하나로 옮겼고, 규칙이 Codex `AGENTS.md`에도 들어간다.
- 그런데 RSI 킷은 아직 다음에만 묶여 있다:
  - Claude 대화(`~/.claude/projects`)
  - `~/.claude/CLAUDE.md` 블록과 Claude 메모리
  - `claude -p` 채점
  - `~/.claude/hooks` 설치
- 그래서 Codex에서 어긴 규칙은 보이지 않고, Codex만 쓰는 지인은 설치조차 할 수 없다.
- v1의 핵심 원칙은 그대로다:
  - 고치는 쪽(dream·`/inbox`)과 채점하는 쪽(이 킷)을 떼어 둔다.
  - 채점 기준(`~/.rsi-kit/spec/`)은 사람이 소유하고 잠근다.

## 2. 목표 · 비목표

**목표**
1. 규칙을 볼트 원본에서 읽는다. 전역 `[Lnn]`과 프로젝트 `[Pnn]`을 모두 읽는다.
2. Codex 대화도 모아서 판정한다.
3. **판정은 규칙마다 하나만 낸다. 표에는 Claude·Codex 교정 수를 나란히 보여 준다(사용자 결정 2026-12-01).**
4. 문구가 적용된 날을 에이전트마다 따로 센다. Codex 사본에 규칙이 들어간 날부터 Codex 대화를 센다.
5. 채점 모델은 claude나 codex 중에서 설치할 때 고른다.
6. 잠금 hook을 Codex에도 건다.
7. 설치 질문(Claude·Codex·둘 다, Windows·맥·Linux)을 둔다. 세컨드 브레인 설정을 기본값으로 쓴다.
8. README에 세컨드 브레인 킷 주소(https://github.com/yoyowasi/second-brain-kit)와 "같이 설치하는 전제"를 적는다.
9. 작성자의 지금 설치를 깨지 않고 옮긴다. `~/.rsi-kit/`의 기록, registry id, 채점 캐시가 그대로 이어져야 한다.

**비목표(이번에 안 함)**
- `RSI 킷 개선 포인트` 노트의 나머지 항목(3순위 이하).
- 출처(dream·기억해)별로 효과를 나눠 보기. 원본 `출처:` 줄로 나중에 할 수 있게만 둔다.
- 에이전트별 판정. 사용자가 판정 하나를 골랐다.
- Codex 압축 대화(`.zst`) 읽기. 표준 라이브러리로 못 읽고, 지난 대화를 채우는 용도뿐이다.
- 세컨드 브레인 킷 없이 혼자 쓰기.

## 3. 제약 (2026-12-01 이 PC·공식 문서 확인)

- **Codex 대화:**
  - `~/.codex/state_5.sqlite`의 `threads`(`source IN ('vscode','cli')`)가 `rollout_path`를 가리킨다.
  - rollout은 시간이 지나면 `.zst`로 압축된다. 이 PC에는 압축 848개, 압축 안 된 것 11개가 있다.
  - 그래서 **매일 압축 전에 모은다.** 세컨드 브레인의 `codex_threads`·`read_codex_rollout`와 같은 방법이다.
- **Codex 도구 호출 모양(이 PC 0.171 데스크톱 앱):**
  - 도구가 따로 기록되지 않는다. `custom_tool_call` 이름 `exec`의 입력에 든 JS 코드가 `tools.exec_command(...)`·`tools.apply_patch(...)`를 부른다.
  - 예전 CLI 모양(`function_call` 이름 `shell`·`apply_patch`)도 있을 수 있다.
  - 두 모양을 다 읽는다.
- **Codex hook(공식 문서 learn.chatgpt.com/docs/hooks):**
  - PreToolUse는 막을 수 있다. 종료 코드 2와 stderr, 또는 `hookSpecificOutput.permissionDecision: "deny"`를 쓴다. 뒤의 것은 Claude와 같은 모양이다.
  - 도구 이름은 셸이 `Bash`(`exec_command`도 `Bash`로 맞는다), 편집이 `apply_patch`(matcher에서는 `Edit`·`Write`로도 맞는다)다. 패치 본문은 `tool_input.command`에 있다.
  - 문서는 hook을 "완전한 강제 경계는 아니다"라고 한다. 새 hook이나 바뀐 hook은 신뢰해야 돈다. 데스크톱 앱은 **설정 > Hooks**에서 신뢰한다.
  - **실측(2026-12-01, 작업 1):** 데스크톱 앱 코드 모드에서도 PreToolUse가 안쪽 도구마다 돈다. 받은 `tool_name`과 입력은 이렇다:
    - 셸 → `Bash`, `tool_input.command`
    - 편집 → `apply_patch`, `tool_input.command` = `*** Begin Patch\n*** Update File: C:/…` (경로는 슬래시)
    - Codex가 파일을 셸(PowerShell)로 쓰기도 한다.
    - **Node.js 실행 도구 `mcp__node_repl__js`(`tool_input.code`)도 파일을 읽고 쓸 수 있다.**
    - 앱 자체 MCP 도구(`mcp__codex_app__…`)도 hook을 지난다.
    - 공통 입력 키: `cwd`, `hook_event_name`, `model`, `permission_mode`, `session_id`, `tool_input`, `tool_name`, `tool_use_id`, `transcript_path`, `turn_id`.
    - stdin은 UTF-8이다. Windows에서 `sys.stdin`(cp949)으로 읽으면 한글이 깨지니, 바이트로 읽어 UTF-8로 푼다. v1 잠금 hook은 이미 이렇게 읽는다.
- **채점 모델:**
  - claude는 v1 그대로 `claude -p --model haiku`, 도구 없이 돌린다.
  - codex는 세컨드 브레인 킷 `_ask_codex`와 같다: `codex exec -m <모델> -s read-only --ephemeral --skip-git-repo-check --ignore-user-config --ignore-rules -C <임시> -o <파일>`, 입력은 stdin.
  - **실측(2026-12-01, 작업 1):** 위 플래그로 `gpt-6.2-sol`을 부르면 종료 코드 0, 5초가 걸렸다. `-o` 파일에 답만 들어왔다.
    - 격리 플래그를 켜도 기존 로그인을 그대로 썼다. 추론 강도는 `none`으로 떴다.
    - **호출 한 번에 약 1만 7천 토큰을 쓴다**(Codex 기본 지침). 그래서 codex 채점은 발췌를 크게 묶어 호출 수를 줄인다(작업 5).
- Python 3.9+ 표준 라이브러리만 쓴다. Windows는 PowerShell 5.1, 맥은 시스템 python3(3.9)도 지원한다.

## 4. 방식

| 방식 | 좋은 점 | 아쉬운 점 |
|---|---|---|
| **A. 필요한 코드를 세컨드 브레인 킷에서 베껴 오고, 파일 약속으로만 연결 (선택)** | v1과 같다. 채점 코드가 개선 쪽 코드와 떨어져 있어 잠글 수 있고, 세컨드 브레인을 고쳐도 채점이 저절로 바뀌지 않는다 | Codex 읽기·호출 코드가 두 곳에 있다. 베낀 곳마다 `출처:` 주석을 단다 |
| B. 설치된 `~/.second-brain/hooks/brain_common.py`를 실행 중에 가져다 씀 | 코드가 한 벌이다 | 개선하는 쪽 코드가 채점자의 일부가 되어 평가 분리가 깨진다. 세컨드 브레인 업데이트가 채점을 말없이 바꾼다 |
| C. `sb` 명령(`sb rules list` 등)을 불러 씀 | 형식 변화에 강하다 | 대화 읽기는 `sb`에 없다. 실행할 때마다 프로세스를 띄워야 하고 결국 B와 같은 결합이 생긴다 |

**A를 고른다.** 판단 근거: 판단 방식 2번(정한 표준은 똑같이 적용). v1에서 사용자가 "채점하는 쪽이 개선 대상과 떨어져야 한다"며 B안(새 저장소, 파일 약속)을 골랐다(2026-11-23).

## 5. 설계

### 5.1 위치

- **설치본:** `~/.rsi-kit/hooks/rsi*.py`. 실행 기록은 `~/.rsi-kit/rsi.log`.
  - 세컨드 브레인이 `~/.second-brain/hooks`로 옮긴 것과 같다. Codex만 쓰는 사람에게는 `~/.claude`가 없다.
- **설정:** `~/.rsi-kit/config.json`에 `agents`, `judge_backend`(claude|codex), `judge_model`, `codex_exe`(앱 번들에서 찾았을 때만)를 둔다.
  - 설치할 때 세컨드 브레인 설정의 `agents`·`model_backend`·`model`을 기본값으로 쓴다. **그 뒤로는 따로 간다.** 세컨드 브레인 요약 모델을 바꿔도 채점 모델이 말없이 바뀌면 안 된다.
- 나머지(`spec/`, `registry.json`, `excerpts/`, `verdicts/`, `calibration.jsonl`, `state.json`)는 v1 그대로다.

### 5.2 규칙 읽기 (`rsi_registry`)

- **원본:** 볼트 `99_System/배운 규칙.md`를 읽는다. 볼트 경로를 찾는 순서는 v1과 같다.
  - `## 전역` 아래 `- [Lnn] 문구` 줄을 읽는다.
  - `## 프로젝트 <이름>` 아래 `<!-- key: K -->`와 `- [Pnn] 문구`, 그 아래 `  - file: F` 줄을 읽는다.
  - 하위 줄 들여쓰기는 두 칸이나 탭이다(세컨드 브레인 파서와 같다).
  - 베끼는 것은 줄을 읽는 정규식뿐이다. `출처:` 줄은 지금은 읽기만 하고 쓰지 않는다.
- **id는 v1과 같게 둔다.** 전역은 `L06`이다. 프로젝트는 `<key>/<file>`이고, `file:`이 없으면 세컨드 브레인이 Claude 메모리에 쓰는 이름과 같은 `<key>/dream-Pnn.md`다.
  - 작성자의 지금 registry·spec·캐시 id가 그대로 이어진다(세컨드 브레인이 옮길 때 `file:`을 남겼다).
- **원본이 없으면** registry를 갱신하지 않는다. `rsi status`·`collect`와 세션 시작(하루 한 번)에 "규칙 원본 없음 — 세컨드 브레인 킷 설치·`sb rules import`"를 한 줄 내고, `init`은 종료 코드 1로 멈춘다.
  - 이미 `rules.json`과 registry가 있으면 판정은 마지막 registry로 계속한다(작업 3 구현대로). 원본이 잠깐 안 보일 때, 이를테면 볼트 동기화 전에 판정이 멈추지 않게 하려는 것이다.
  - 옛 `CLAUDE.md` 블록으로 돌아가 읽지는 않는다. 세컨드 브레인 최신판을 전제로 한다.
- **에이전트별 적용일:** registry 항목에 `since_by_agent: {"claude": 날짜, "codex": 날짜}`를 더한다.
  - 매일 각 에이전트 사본에서 그 규칙의 **지금 문구**가 처음 보인 날을 적는다.
  - Claude 사본은 `CLAUDE.md`의 brain 블록(`<!-- brain:start -->`~`<!-- brain:end -->`, v1과 같다)과 `source: dream` 메모리다.
  - Codex 사본은 `AGENTS.md`(내용이 있으면 `AGENTS.override.md`, 세컨드 브레인과 같은 조건)의 brain 블록이다. `[P01] (fe-cf에서만) 문구`처럼 프로젝트 표시가 붙어 있으면 그 표시를 떼고 비교한다.
  - 작성자의 기존 항목: `claude`는 지금 `text_since`다. `codex`는 업그레이드 뒤 처음 본 날이다. 그 전 Codex 대화는 거의 압축돼 읽을 수 없으니 잃는 것이 없다.
  - 새로 만든 항목도 Claude 사본에 이미 그 문구가 있으면 `claude`는 `text_since`(채택일)부터 센다. CLAUDE.md는 v1 때부터 채택한 날 바로 바뀌어 왔으니 v1과 같은 기간이다.
    - Codex는 그런 이력이 없어 처음 본 날부터 센다(작업 3 구현 때 정함, 2026-12-02).
  - 문구가 바뀌면(원본 기준) 두 날짜를 모두 지운다. 각 사본에서 새 문구가 처음 보인 날로 다시 적는다.

### 5.3 대화 모으기 (`rsi_transcript`)

- Claude는 v1 그대로다. 모은 줄에 `agent: "claude"`를 단다. 기존 발췌에 이 값이 없으면 `claude`로 읽는다.
- **Codex:**
  - 세컨드 브레인 `codex_threads`와 같은 방법으로 사람이 연 스레드만 고른다(`vscode`·`cli`, 읽기 전용 sqlite). 그 rollout을 지난번 읽은 줄 다음부터 읽는다.
  - 상태 키는 `codex:<스레드 id>`다.
  - 사람 말은 Codex가 끼워 넣는 맥락 블록(AGENTS.md·환경 정보 태그)을 빼고 읽는다. 세컨드 브레인 `codex_user_text`를 베낀다.
  - 도구 호출은 v1 이름으로 맞춘다. 사람이 잠근 `spec/rules.json`의 `opportunity.tools`(`Bash`, `Edit` 등)를 고치지 않고 쓰기 위해서다.
    - `tools.exec_command(...)`·`shell` → `Bash`. 인자는 `cmd`·`command` 문자열이고, 못 뽑으면 빈 값이다.
    - `tools.apply_patch(...)`·`apply_patch` → `Edit`. 인자는 패치의 `*** Update File:`·`*** Add File:`·`*** Delete File:` 경로다.
    - 그 밖의 `tools.<이름>`은 이름 그대로 둔다. 기회를 세는 데 쓰지 않는다.
  - 코드 모드 JS를 실행하지 않고 정규식으로만 읽는다. 놓치는 호출은 기회를 덜 세는 쪽으로 틀린다. 그래서 "교정 없음"보다 "판단 불가"가 더 나올 수 있다. README에 "기회를 덜 셀 수 있다"로 적었다(작업 8 문서 검토 때 바로잡음).
  - **실데이터(2026-12-02, 최근 14일 Codex 스레드 14개):** Bash·Edit 118건 중 8건(7%)은 명령을 못 뽑아 빈 인자다. 모두 `cmd:변수` 모양이라 코드를 실행하지 않으면 알 수 없다.
    - `cmd:"…"`·`'…'`·`` `…` ``·`String.raw\`…\``는 읽는다.
    - 빈 인자는 도구 이름 기회(`tools`)로는 세지만 명령 패턴 기회(`pattern`)로는 세지 않는다.
  - 스레드마다 "어디까지 읽었나"를 따로 두지 않는다. 바뀐 스레드는 rollout을 통째로 다시 읽고, 발췌 id(시각+내용 해시)로 겹침을 뺀다. Claude 수집과 같은 방식이다(작업 4 구현 때 정함).
  - 제외 폴더(`journal_exclude` 등)와 비밀값 가리기는 v1과 같은 함수를 쓴다.
- **언제 모으나:** v1처럼 세션 시작 hook에서 하루 한 번 모은다. 이제 Claude와 Codex 어느 쪽 세션이든 먼저 시작한 쪽이 모은다. 압축 전에 모으려면 매일 돌아야 한다.

### 5.4 판정 (`rsi_judge`, `rsi_inbox`)

- 채점 프롬프트와 발췌 블록 모양은 **바꾸지 않는다.** 에이전트 이름은 프롬프트에 넣지 않는다.
  - `judge_hash`가 그대로라 작성자의 채점 캐시가 이어진다.
  - 단 채점 모델(`judge_backend`·`judge_model`)이 바뀌면 `judge_hash`에 넣어 다시 채점한다. v1에서 haiku 고정이던 것을 hash에 넣는다. 기본값이 claude/haiku이면 hash가 지금과 같게 계산한다.
- **판정 기간:** 발췌가 에이전트 X의 것이면 그 규칙의 `since_by_agent[X]`부터 센다. 날짜가 없으면, 곧 그 사본에 아직 규칙이 없으면, 그 발췌는 그 규칙에서 뺀다.
- **판정은 하나다.** 교정 세션과 기회 세션을 두 에이전트에서 합쳐 v1 기준(재발 기준·관찰·교정 없음·판단 불가)대로 낸다. 교정률과 0/n 상한도 합친 값이다.
- **인박스·`rsi status` 표:** 교정 열 옆에 `Claude 교정/기회`·`Codex 교정/기회`를 나란히 둔다.
  - 에이전트 열은 판정에 에이전트가 둘 이상 있을 때만 둔다(작업 5 구현 때 정함). 하나뿐이면 합친 수와 같아 겹친다.
  - 이 열은 추천(빼기·hook 후보)을 바꾸지 않는다. 보여 주기만 한다.
- **문구 적용 전후 비교:** v1(8160858) 그대로 합친 값이다.
- **hook 후보 추천:** v1 그대로다. 다만 `enforce: pretooluse` 후보에 "Claude·Codex 둘 다에 걸어야 함" 한 줄을 붙인다.

### 5.5 잠금 hook (`rsi-guard`)

- **지키는 경로:** `~/.rsi-kit/spec/`와 `~/.rsi-kit/hooks/`(폴더째)를 지킨다. 옛 `~/.claude/hooks/rsi*` 파일이 남아 있는 동안에는 그것도 지킨다(v1 규칙 그대로). 로그는 이제 `~/.rsi-kit/rsi.log`(hooks 밖)라 읽을 수 있다.
  - **v1부터 있던 빈틈을 같이 막는다(작업 6):**
    - `~/.rsi-kit` 폴더째 가리키는 명령(`rm -rf ~/.rsi-kit`, `cd ~/.rsi-kit && …`)과 와일드카드(`~/.rsi-kit/*`, `~/.rsi-kit/sp?c`)도 막는다.
    - 대신 `ls ~/.rsi-kit`처럼 폴더만 가리키는 무해한 명령도 막힌다. `~/.rsi-kit/registry.json`·`rsi.log`처럼 파일을 가리키면 지나간다.
  - **Codex 패치의 상대 경로**는 hook 입력의 `cwd` 기준으로 본다.
  - 셸 명령의 상대 경로(이미 `~/.rsi-kit` 안에서 연 셸)는 막지 못한다. 가드레일의 한계로 README에 적는다.
- **Codex 입력:**
  - `tool_name: Bash`는 `tool_input.command`에서 경로를 찾는다(v1 셸 검사와 같은 함수).
  - `apply_patch`는 `tool_input.command`의 패치 본문에서 `*** … File: <경로>`를 찾는다.
  - `mcp__node_repl__js`는 `tool_input.code`를 셸 명령처럼 검사한다(실측에서 찾은 쓰기 경로).
  - 막을 때는 Claude와 같은 `hookSpecificOutput.permissionDecision: "deny"` JSON을 쓴다.
- **등록:**
  - Claude는 `settings.json` PreToolUse로 v1 matcher 그대로 등록한다.
  - Codex는 `hooks.json` PreToolUse(matcher `^Bash$|apply_patch|Edit|Write|mcp__node_repl__js`)로 다른 도구 그룹 뒤에 붙인다. 세컨드 브레인과 같은 이유다(신뢰가 그룹 위치에 묶인다).
- **알려진 한계(README에 적음):**
  - Codex hook은 신뢰하기 전에는 돌지 않는다.
  - 문서상 "완전한 경계 아님"이다.
  - 데스크톱 앱 코드 모드에서도 셸, `apply_patch`, Node 실행 도구마다 돈다(작업 1 실측). 그래도 다른 MCP 도구나 앞으로 생길 도구로 쓰는 길은 막지 못할 수 있다. 사람이 소유하는 기준이라는 원칙은 README가 알린다.

### 5.6 설치 (`tools/setup.py`, `install.ps1`, `install.sh`)

- 세컨드 브레인 킷 `tools/setup.py`와 같은 흐름이다: 찾기 → 묻기 → 바뀔 것 보여 주기 → 적용.
  - 종료 코드: 0 정상·취소, 2 입력 오류, 3 일부 실패.
  - `--yes`, `--agents`, `--judge-backend`, `--judge-model`, `--home`, `--claude-dir`, `--codex-home`, `--python`을 받는다.
  - `install.ps1`·`install.sh`는 Python 3.9+를 찾아 종료 코드를 그대로 넘긴다.
- **먼저 확인:** 세컨드 브레인 설정(`~/.second-brain/config.json`의 `vault`)과 규칙 원본이 있어야 한다.
  - 둘 다 없으면 세컨드 브레인 킷 주소와 설치 순서를 보여 주고 종료 코드 2로 멈춘다.
  - 볼트는 있고 원본만 없으면 설치는 하되 "첫 규칙이 생기면 판정 시작"이라고 알린다.
- **묻는 것:**
  1. 에이전트. 기본값은 세컨드 브레인 `agents`다.
  2. 채점 도구와 모델. 기본값은 세컨드 브레인 `model_backend`·`model`이다. codex면 `models_cache.json` 목록에서 고른다.
- **적용:**
  - hook을 `~/.rsi-kit/hooks`에 복사한다.
  - Claude `settings.json`의 옛 rsi 등록(`$HOME/.claude/hooks/rsi…`)은 **그 자리에서** 새 경로로 바꾼다. Orca·세컨드 브레인 등록은 그대로 둔다.
  - Codex `hooks.json`에는 SessionStart·PreToolUse 그룹을 맨 뒤에 붙인다.
  - `config.json`을 쓴다.
  - 고치는 파일은 모두 `.bak-<날짜시각>`으로 남긴다.
- **마무리 안내:**
  - Codex 앱 **설정 > Hooks**에서 새 hook 두 개(세션 시작, 잠금)를 신뢰하라고 알린다.
  - 옛 `~/.claude/hooks/rsi*.py`는 더 쓰지 않으니 직접 지워도 된다고 알린다. 잠금 hook 때문에 에이전트는 못 지운다.
  - `rsi init`부터 `spec/rules.json`까지 사람이 할 단계를 알린다(v1 그대로).
- `remove`는 두 에이전트의 등록만 뺀다. 파일과 `~/.rsi-kit`은 남긴다.

### 5.7 README와 다른 킷

- README 첫머리에 이 킷이 세컨드 브레인 킷(https://github.com/yoyowasi/second-brain-kit)과 **같이 설치하는 전제**라는 것과 설치 순서를 적는다. 그 밖에 적을 것:
  - Claude·Codex·Windows·맥에서의 설치
  - Codex hook 신뢰 위치
  - 판정표의 에이전트별 열을 읽는 법
  - 알려진 한계(5.3 정규식 읽기, 5.5 잠금)
- 세컨드 브레인 킷 `skills/inbox/SKILL.md`에는 이미 RSI 판정 파일 처리 줄이 있다. Codex `$inbox`도 같은 파일을 쓰니 **바꿀 것이 없다.**
- 따로 할 일(세컨드 브레인 킷의 작은 PR): README의 Codex hook 신뢰 위치를 "설정 > Hooks"로 적는다. 이번 조사에서 찾았다.

### 5.8 작성자 설치 옮기기

- `~/.rsi-kit/`은 건드리지 않고 이어 쓴다. registry 항목에는 `since_by_agent`만 더하고, 발췌에는 `agent`가 없으면 claude로 읽는다.
- `settings.json` 등록은 제자리에서 경로만 바꾼다. 옛 hook 파일은 남긴다.
- 확인할 것:
  - `rsi status`의 규칙 수와 판정이 업그레이드 전과 같아야 한다. 에이전트 열만 늘어난다.
  - 채점 캐시가 다시 만들어지지 않아야 한다(`judge_hash` 그대로).
  - Orca·세컨드 브레인 hook은 그대로여야 한다.
- 설치 전에 `~/.rsi-kit/`과 고칠 설정 파일을 따로 백업한다.

## 6. 시험

- **단위 시험(임시 HOME, 가짜 claude·codex):**
  - 원본 파싱(전역·프로젝트·`file:`·탭 들여쓰기)
  - 에이전트별 적용일(Codex `(fe-cf에서만)` 표시)
  - Codex rollout 두 모양(코드 모드 `exec`, 옛 `function_call`)과 도구 이름 맞추기
  - 사람 말 맥락 블록 빼기
  - 판정 합치기와 에이전트별 열
  - `judge_hash`가 기본값에서 그대로인지
  - 잠금 hook의 Codex 입력(`Bash`, `apply_patch` 패치)
  - 설치(Claude만, Codex만, 둘 다, 옛 v1 설치에서 올리기, Orca 그룹 보존, 세컨드 브레인 없음 → 2)
- **Python 3.9 문법 검사:** 세컨드 브레인 킷의 `test_py39_compat.py`를 베낀다.
- **CI:** `.github/workflows/tests.yml`을 Windows·macOS·Ubuntu × Python 3.9·3.13으로 새로 만든다. 지금 rsi-kit에는 CI가 없다.

## 7. 작업 순서(계획에서 나눔)

1. **실측(사용자 승인 필요):**
   - Codex 데스크톱 앱 코드 모드에서 PreToolUse가 도구마다 도는지 본다. 시험용 hook을 잠깐 등록했다가 원래대로 되돌린다.
   - 채점용 `codex exec` 한 번 호출이 로그인·격리 플래그로 되는지 본다. 작은 입력 하나로 한 번 부른다.
2. 규칙 원본 읽기와 에이전트별 적용일
3. Codex 대화 모으기
4. 판정 합치기와 표시, 채점 모델 선택
5. 잠금 hook Codex 입력
6. 설치 질문, install 스크립트, CI
7. README·문서
8. 브랜치 전체 검토와 수정
9. 작성자 PC 실제 설치(승인 필요)

## 8. 사용자 결정 기록

- 2026-11-26: Codex 대화도 판정한다. 범용(지인용, 세컨드 브레인 킷과 같이 쓰는 전제), 설치 때 묻는 단계, README에 세컨드 브레인 킷 주소.
- 2026-12-01: 판정은 규칙마다 하나만 내고, 에이전트별 교정 수는 나란히 보여 준다.
- 2026-12-01 설계자 판단(판단 방식 2·3번):
  - hook은 `~/.rsi-kit/hooks`로 옮긴다.
  - 설치 기본값은 세컨드 브레인 설정을 따르고, 그 뒤로는 따로 간다.
  - 코드는 베껴 오는 A안이다.
  - 이번에는 범용화만 한다.
  - 옛 `CLAUDE.md` 읽기로는 돌아가지 않는다.
