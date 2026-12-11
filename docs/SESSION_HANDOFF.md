# Sollang 새 세션 인계 — 2026-12-11 11:10 KST

상태: 진행 중이며 전체 목표는 아직 끝나지 않았다. 이전 인계(2026-12-10)는 git 이력에 있다.
루트 `W:/MyWorks/Sollang`, 브랜치 `v0.5`(push 안 함). 마지막 작업 커밋은 `f4ec539bb`이고,
이 인계 문서는 그 위에 별도 커밋으로 올렸다.

작업 트리에 아직 커밋하지 않은 subject-when 단위 변경이 있다. 지우거나 되돌리지 말고
아래 "바로 할 일" 2번에서 마무리한다.

- 수정: `docs/SPEC.md`, `examples/regression/expected/711-selfhost-llvm-subject-when.stdout.txt`,
  `selfhost/llvm/text/container_control.slg`, `selfhost/llvm/text/control.slg`,
  `selfhost/llvm/text/core_calls.slg`
- 새 폴더: `scripts/probes/subject-when-domain/`

## 새 세션에서 먼저 할 일

1. `AGENTS.md`와 `docs/AI_SLG_BEST_PRACTICES.md`를 읽고 그 순서를 따른다.
2. Slogs LLM Wiki가 연결되어 있으면 사용자 전체의 한국어 용어·보고 선호와 Sollang 프로젝트 기억을
   따로 검색해 읽는다.
3. `git log --oneline -2`에서 맨 위가 이 인계 문서 커밋이고 그 아래가 `f4ec539bb`인지,
   `git status --short`에 위 6개 항목만 있는지 확인한다.
4. 맨 아래 "모델별 작업 배분"에서 이 세션이 맡을 일을 정하고, "바로 할 일"을 번호 순서대로 진행한다.
5. 진행 상황을 보고할 때마다 아래 네 축을 따로 적는다.

## 진행률 (2026-12-11 측정)

| 축 | 완료/전체 | 측정 기준 |
| --- | ---: | --- |
| 컴파일러 안정화 | 389/888 (43.8%) | `scripts/contracts/compiler-defects.json`에서 `state`가 `closed`인 항목. 499개는 `candidate-fixed`, 열린 항목 0 |
| 현재 집중 검증 (subject-when) | 도메인 프로브 6/6 (100%), 관련 회귀 0/538 (0%) | 회귀 일괄 실행이 중간에 멈춰 결과 파일이 없다 |
| Stage2/Stage3 | 0/2 (0%) | 아직 실행하지 않았다 |
| 네트워크 stdlib·런타임 단위 | 5/9 (55.6%) | 아래 단위 표의 1–9번. crypto-primitives는 AES-GCM 결함 때문에 미완료로 센다 |

`active-goal-progress.json`에 남은 363/887, 363/888은 예전 값이다. 컴파일러 안정화는
`compiler-defects.json`에서 직접 센다.

## 네트워크 단위

| 순서 | id | 상태 | 커밋 |
| ---: | --- | --- | --- |
| 1 | http-async-head-cancel | 완료 | f6ea16a90 |
| 2 | http-inflight-cancel | 완료 | faa0daf99 |
| 3 | http-redirect | 완료 | e6d1d78cd |
| 4 | http-decompress | 완료 | 72b32499e |
| 5 | crypto-primitives | 다시 미완료 (AES-GCM 태그 비교) | bd5be8d4c, d71daa7a5, 45685a7e2, edfe23110, 7bec3cd7e |
| 6 | x509-pki | 완료 | 5b79457e7 |
| 7 | tls13-tcp | 진행 중. TLS 1.3 클라이언트 프로토콜은 핸드셰이크 이후 세션까지 커밋했고, `TcpStream` 연결이 남았다 | 731fdd978 … f4ec539bb |
| 8 | http2 | 시작 전 | |
| 9 | http3 | 시작 전 | |
| 10 | final-gates | 시작 전 (Stage2/Stage3, 원장·문서 정리) | |

단위마다 독립 커밋으로 끝낸다. 각 단위에서 stdlib 소스, 프로브(`verify.slg`, `verify.stdout.txt`),
`docs/SPEC.md`, `docs/STDLIB_EVOLUTION.md`, `scripts/contracts/active-goal-progress.json` 항목,
`scripts/contracts/evidence/` 아래 새 근거 JSON을 함께 갱신한다. HTTP 단위는
`scripts/contracts/http-client.json`과 `scripts/verify-http-client-contract.ps1`도 맞춘다.

## 바로 할 일 (순서 유지)

### 1. AES-GCM 태그 비교 수정 (Copilot 세션 권장)

- 위치: `stdlib/std/crypto/aes128_gcm.slg`의 `verifyTag`(155행). `Key.open`(193행)이 이 함수를 쓰고,
  `prepare256`도 같은 `Key`를 돌려주므로 AES-128과 AES-256 키 모두 해당한다.
- 원인: 바이트별 차이를 `bits.xor`로 누적한다. 두 바이트가 같은 값만큼 다르면 차이가 서로 지워져
  0이 되므로, 서로 다른 태그를 같다고 판단할 수 있다.
- 수정: `stdlib/std/crypto/chacha20_poly1305.slg`의 `tagsEqual`(247행)처럼 바이트별 차이를 더해서
  누적한다(OR로 누적해도 된다). 16바이트를 끝까지 비교하는 구조는 그대로 둔다.
- 회귀 사례: `scripts/probes/crypto-aes256-gcm/gcm.slg`에 태그의 0번과 1번 바이트를 같은 값(예: `0x01`)과
  XOR한 입력이 `InvalidTag`가 되는지 확인하는 사례를 넣는다. 키와 입력을 고정해 매번 같은 결과가 나오게 하고,
  기존 기준 벡터는 그대로 둔다.
- 관련 간헐 실패: `L:\Artifacts\Sollang\v05-subjectwhen-ctl-tls-session\verification.txt` 56–57행.
  네이티브 #3으로 빌드한 `scripts/probes/tls-client-session/verify.slg`가 Linux `-O1`에서
  `fail permanently after a tampered record outcome 10`을 출력했다(기대값 20). Windows와 ASan은 일치했다.
  - 이 사례(432–444행)는 `seal`로 만든 기록에서 인덱스 7 바이트(`wire![7]`)의 모든 비트를 뒤집는다.
    이 바이트는 내부 유형 바이트(23)를 암호화한 값이다. 태그 검사를 잘못 통과하면 내부 유형이 232가 되어
    `stdlib/std/net/tls/record.slg` 235행이 alert 10을 낸다.
  - 키 공유 값은 실행할 때마다 `random.secure()`로 새로 만든다(`stdlib/std/net/tls/key_share.slg` 46행).
    그래서 태그 차이가 서로 지워지는 경우가 실행마다 약 1/256 확률로 생긴다.
  - 관찰과 들어맞는 설명이지만, 수정 전후를 같은 조건으로 비교해 확인하지는 않았다.
    `L:\Artifacts\Sollang\v05-tlsl-n3\verify.elf`(수정 전 stdlib로 빌드한 Linux 실행 파일)를 WSL에서
    여러 번(예: 1000회) 돌려 outcome 10 빈도를 세고, 수정 후 다시 빌드한 실행 파일과 비교하면 확인할 수 있다.
- 검증: `crypto-aes256-gcm`, `tls-record`, `tls-client-session` 프로브를 관리형(C#)·네이티브 두 컴파일러로
  `client-matrix.ps1`에 돌린다. 두 컴파일러 모두 프로그램을 빌드할 때 저장소의 `stdlib`을 읽으므로
  (`src/Sollang.Compiler/Cli/CompilerApp.cs` 878행, `selfhost/stdlib_root.slg`) 컴파일러는 다시 빌드하지 않는다.
- 빌드 전에 바꾼 `.slg` 파일로 `format --check`를 돌린다. 단독 커밋으로 끝내고 crypto-primitives를
  다시 완료로 기록한다.

### 2. subject-when 단위 마무리 (Sol 세션 가능)

- 내용: SLG 생성기가 `%when<N>_subject_read`를 C# `EmitWhenExpression`처럼 한 번만 바인딩한다.
- 확인한 것: 네이티브 #3 빌드, 2521 사례 19줄 일치, 도메인 프로브 6/6(관리형·네이티브, Windows·Linux·ASan,
  `result.json` 상태 `passed`), projected-siblings 대조 3/3.
- 남은 일:
  1. 관련 회귀 538개를 새 폴더에 다시 돌린다.
     `pwsh -File <보조 스크립트 폴더>\regress-stream.ps1 -Compiler L:\Artifacts\Sollang\v05-native-subjectwhen-build\product\sollangc.exe -Out L:\Artifacts\Sollang\<새 폴더> -ListFile L:\Artifacts\Sollang\v05-whenfix-sweep-list.txt -Jobs 6`
  2. 결과를 `L:\Artifacts\Sollang\v05-whenfix-sweep2\classification.txt`(네이티브 #2 기준: 통과 454,
     BUILDFAIL 80, FAIL 4, 회귀 0)와 사례별로 비교한다.
     - BUILDFAIL 79개는 self-host 모듈 루트가 필요한 다중 소스 사례로, 이 스크립트가 지원하지 않는다.
       나머지 1개였던 2521은 #3에서 고쳐졌다.
     - FAIL 4개는 대화형이라 빌드만 확인하는 588·809·810과, `.args.txt`가 있어야 하는 1670이다.
       1670은 인자를 넣어 따로 실행해 일치를 확인했다.
  3. 711 기대 출력은 `tests/Sollang.ExampleTests`를 `windows-stdlib` 모드로 실행해 확인한다.
     `L:\Artifacts\Sollang\v05-subjectwhen-711\golden.patch`는 의도한 `%when5_subject_read` 부분만 반영했고,
     전체 출력 비교는 아직 일치하지 않는다.
  4. `record-unit.ps1`로 근거를 기록하고 로컬 커밋한다.

### 3. 미해결 컴파일러 소유권 사례 (Sol 세션 가능)

- 관리형 컴파일러에서 중첩 payload를 두 번 해제한다.
- 중첩 소유 인자: C#은 거부하고 SLG는 받아들인다. 재현 파일은 보조 스크립트 폴더의
  `nested-owning-argument-acceptance.slg`, `nested-owning-argument-managed.txt`, `nested-owning-argument-native.txt`.
- `[Bag; 2]` 제어 결과.
- 고정 크기가 아닌 소유 제어 결과 인자는 아직 검증하지 않았다.
- 순서: C# 먼저 → C#·SLG 소스 대조 → SLG 수정 → 네이티브 한 번 빌드 → 집중 사례와 관련 대조 사례.

### 4. 네트워크 남은 단위 (Copilot 세션 권장)

1. 7번 tls13-tcp: TLS 클라이언트 세션을 `TcpStream`에 연결하고 WSL의 OpenSSL과 상호 운용을 확인한다
   (`active-goal-progress.json`의 `currentStdlibTlsClientSession.nextStep`과 같다). 이어서 TLS 서버와 HTTPS.
2. 8번 http2: HTTP/2 프레이밍과 HPACK.
3. 9번 http3: QUIC과 QPACK 위의 HTTP/3.

### 5. 마무리 (Sol 세션 가능)

전체 포맷 검사 → C#·SLG 전수 비교 → 깨끗한 2708/2708 → Stage2/Stage3. 세부 조건은 `AGENTS.md`를 따른다.

## 이전 인계 이후 커밋 (34개, push 안 함)

전체 목록: `git log --oneline 3aa012af1..HEAD`

- HTTP: faa0daf99 진행 중 취소, e6d1d78cd 리다이렉트 정책, 72b32499e 콘텐츠 디코딩
- 암호: bd5be8d4c SHA-384·HMAC·HKDF, d71daa7a5 ChaCha20-Poly1305, 45685a7e2 AES-256·AES-256-GCM,
  edfe23110 P-256, 7bec3cd7e RSA
- X.509: 5b79457e7
- TLS 1.3 클라이언트: 731fdd978 기록 보호부터 9e841c8f1 HelloRetryRequest 교환, 2ea4fe822 서버 인증,
  f4ec539bb 핸드셰이크 이후 세션까지
- 컴파일러: 113900c05, ac6ed9799, 15d97659c, e7c987347, 50e39f9fb

## 현재 제품

- C#: `L:\Artifacts\Sollang\v05-csharp-projected-build\msbuild\bin\Sollang.Compiler\release\Sollang.Compiler.dll`.
  이 빌드 뒤로는 `.slg`만 바뀌었으므로 재사용할 수 있다. `src/`를 바꾸면 다시 빌드한다.
- 네이티브 #3 (현재 작업 트리): `L:\Artifacts\Sollang\v05-native-subjectwhen-build\product\sollangc.exe`,
  SHA-256 `35B2AAF014FC55C64CFF25A4408AE2A5E2674E25DAAA680C48DEF4C03A7E2056`
- 네이티브 #2 (subject-when 이전 기준): `L:\Artifacts\Sollang\v05-native-whenfix-build\product\sollangc.exe`,
  SHA-256 `9F7919FFB0B8322C7254AE66104C641B6C494812993D4CFCC3EB8C3123E4268E`

## 작업 방법 (검증된 명령)

- C# 컴파일러 빌드:
  `dotnet build src/Sollang.Compiler/Sollang.Compiler.csproj -c Release --artifacts-path <새 폴더>/msbuild`
- 네이티브 컴파일러 빌드: `L:\Artifacts\Sollang\v05-native-subjectwhen-build\`의 `plan.json`과 `supervisor.py`를
  새 폴더로 복사하고, `plan.json`의 `command`에서 `-o` 경로만 새 폴더의 `product\sollangc.exe`로 바꾼다.
  selfhost에 `.slg` 파일을 새로 추가했다면 `command`와 `inputs`에도 넣는다. 저장소 루트에서
  `python <새 폴더>\supervisor.py <새 폴더>\plan.json`을 실행하면 입력 파일 해시를 실행 전후로 확인하며
  빌드하고, `product\result.json`에 제품 SHA-256을 남긴다.
- 프로그램 빌드:
  `<compiler> build <src> -o <out> --target windows-x64|linux-x64 --llvm W:\MyWorks\Sollang\.tools\llvm-22.1.8 -O1`
- 포맷 검사: `<compiler> format --check <files>` (`.slg`를 바꾼 뒤 빌드 전에 필수)
- 컴파일러 변경 순서: C# 먼저 → C#·SLG 소스 대조 → SLG 수정 → 네이티브 한 번 빌드 → 집중 사례.

## 보조 스크립트

위치: `C:\Users\dimohy\.copilot\session-state\a18c4783-a854-493a-b331-074483df37eb\files\`
(저장소 밖의 세션 파일). 모두 저장소 루트에서 실행한다.

- `client-matrix.ps1 -Work <새 폴더> -Mode managed|native -Compiler <제품> -Probe <프로브 .slg>`
  - Windows, Linux(WSL Ubuntu), ASan을 차례로 실행하고 종료 코드 0, 출력 일치, 빈 stderr,
    입력 파일 해시 유지를 모두 요구한다.
  - `result.json`을 쓰고 산출물 정리까지 한다. 이미 있는 출력 폴더는 거부한다.
  - 기본 컴파일러 경로가 예전 값이므로 `-Compiler`를 항상 넘긴다.
- `regress-stream.ps1 -Compiler <exe 또는 dll> -Out <새 폴더> -ListFile <목록> -Jobs 6`
  - windows-x64 `-O1`만 실행한다. 사례별 결과는 실행 중 `progress.txt`에, 전체 결과는 끝날 때
    `results.txt`에 쓴다.
  - 통과한 사례 폴더는 지우고 실패한 사례 폴더는 남긴다.
- `dev.ps1 -Work <폴더> -BuildCompiler`로 C# 컴파일러를 빌드한다. `-Probe`와 `-Windows`, `-Linux`,
  `-Asan`으로 프로그램을 빌드하고 실행한다.
- `record-unit.ps1`은 `scripts/contracts/evidence/current-<id>-2026-12-11.json`을 만들고 진행 항목을
  `"currentStdlibX64CpuDispatch"` 앞에 넣는다. 파일 이름의 날짜가 고정되어 있고, `-Managed` 기본값과
  상대 경로 기준(`artifacts\sf5\crypto\`)이 예전 값이다. `-Managed`와 실행 폴더는 절대 경로로 넘기고,
  날짜가 바뀌었으면 스크립트의 날짜도 고친다.
- 그 밖에 `compare.ps1`, `controls.ps1`, `regress.ps1`, `record-tls-unit.ps1`, `evidence.py`가 있다.

## 알려진 함정

- 회귀 일괄 실행에서 `*-selfhost-*` 사례는 self-host 모듈 루트를 넘겨야 한다. 넘기지 않으면
  "imported module file not found"로 실패하며, 컴파일러 결함이 아니다.
- 1669는 이전부터 실패하던 사례로 기록되어 있다(이번에는 다시 확인하지 않았다).
- `verify-project-progress.ps1`은 다른 세션의 임시 컴파일러
  (`artifacts/scratch/.../v19903/compiler-build01/compiler.exe`)가 없어서 실패한다.
- `verify-selfhost-async-runtime-focused.ps1`(정적 문자열 불일치)과
  `verify-selfhost-async-parameters-focused.ps1`(오래된 기본 C# 컴파일러)은 HEAD에서도 이미 실패한다.
- 비동기 분기에서 소유권이 다른 바인딩을 C#은 거부하지만 SLG는 받아들인다(미해결 불일치).
- `http-client-connect-control` 프로브는 `originFor`에서 ASan 누수가 난다(C#·SLG 공통, 기존 문제).
- 디스크 여유 공간은 2026-12-11 기준 L: 116GB, W: 12GB다. 산출물은 L:에 둔다.
  다른 세션의 폴더는 건드리지 않는다.
- `L:\Artifacts\Sollang\` 아래 다음 폴더는 실패했거나 아직 분류하지 않은 결과라 지우지 않는다.
  - `v05-subjectwhen-ctl-tls-session`: 위 1번의 간헐 실패 기록
  - `v05-tlsl-n2`, `v05-tlsl-n3`: 네이티브 #2·#3으로 빌드한 tls-client-session Linux 실행 파일.
    20회씩 반복 실행했을 때는 실패가 없었지만, 출력 줄 수만 확인했다.
  - `v05-subjectwhen-711`: 711 기대 출력 비교 자료
  - `v05-subjectwhen-sweep`: 중단된 회귀 실행. 결과 파일이 없으므로 2번에서 새 폴더로 다시 돌린 뒤 정리한다.

## 모델별 작업 배분

GPT-6.2 Sol 세션은 암호·TLS·QUIC 작업에서 보안 필터에 막혀 진행하지 못했다.

- Copilot 세션: 1번 AES-GCM 수정, 4번 네트워크 단위(`TcpStream` 위 TLS, OpenSSL 상호 운용, TLS 서버,
  HTTPS, HTTP/2, HTTP/3).
- Sol 세션에서도 가능: 2번 subject-when 마무리, 3번 컴파일러 소유권 사례, 5번 마무리, 검증 스크립트 수리.
- 두 세션을 동시에 돌리면 같은 작업 트리를 쓰게 된다. 커밋할 때는 `git commit -- <경로>`로 자기 파일만 넣는다.

## 새 세션 시작 문구

Copilot 세션(혼자 이어갈 때도 이 문구를 쓴다):

```text
AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 읽은 뒤 docs/SESSION_HANDOFF.md를 따라 '바로 할 일' 1번(AES-GCM 태그 비교 수정)부터 순서대로 이어서 진행해줘. 커밋하지 않은 subject-when 변경은 지우거나 되돌리지 마.
```

Sol 세션:

```text
AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 읽은 뒤 docs/SESSION_HANDOFF.md를 따라 '바로 할 일' 2번(subject-when 단위 마무리)부터 진행해줘. 1번과 4번은 다른 세션이 맡으니 건드리지 마.
```
