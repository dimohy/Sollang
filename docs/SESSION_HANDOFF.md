# Sollang 새 세션 인계 — 2026-12-11 19:15 KST

상태: 진행 중이며 전체 목표는 아직 끝나지 않았다. 이전 인계(2026-12-11 11:10)는 `041a42efc`에 있다.
루트 `W:/MyWorks/Sollang`, 브랜치 `v0.5`(push 안 함). 마지막 작업 커밋은 `4ec10f078`이고,
이 인계 문서는 그 위에 별도 커밋으로 올렸다. 커밋하지 않은 변경은 없다.

## 새 세션에서 먼저 할 일

1. `AGENTS.md`와 `docs/AI_SLG_BEST_PRACTICES.md`를 읽고 그 순서를 따른다.
2. Slogs LLM Wiki가 연결되어 있으면 사용자 전체의 한국어 용어·보고 선호와 Sollang 프로젝트 기억을
   따로 검색해 읽는다.
3. `git log --oneline -2`에서 맨 위가 이 인계 문서 커밋이고 그 아래가 `4ec10f078`인지,
   `git status --short`가 비어 있는지 확인한다.
4. 맨 아래 "모델별 작업 배분"에서 이 세션이 맡을 일을 정하고, "바로 할 일"을 번호 순서대로 진행한다.
5. 진행 상황을 보고할 때마다 아래 축을 따로 적는다.

## 진행률 (2026-12-11 19시 측정)

| 축 | 완료/전체 | 측정 기준 |
| --- | ---: | --- |
| 컴파일러 안정화 | 389/888 (43.8%) | `scripts/contracts/compiler-defects.json`에서 `state`가 `closed`인 항목. 499개는 `candidate-fixed`, 열린 항목 0 |
| 현재 집중 검증 (중첩 소유권) | 33/33 (100%) | `scripts/contracts/evidence/current-nested-owner-parity-2026-12-11.json`. 다음 단위(바로 할 일 1번)는 아직 사례를 만들지 않았다 |
| Stage2/Stage3 정식 게이트 | 0/2 (0%) | 현재 HEAD로 Stage2·Stage3 빌드는 통과했다("현재 제품" 참고). 정식 게이트는 깨끗한 전수 실행 뒤 정규화한 LLVM을 비교해야 하므로 아직 0으로 센다 |
| 네트워크 stdlib·런타임 단위 | 6/9 (66.7%) | 아래 단위 표의 1–9번 |
| 동결 stdlib·런타임 원장 | 12/22 (54.5%) | `scripts/show-project-progress.ps1`의 stdlib/runtime 축 |

`active-goal-progress.json`에 남은 363/887, 363/888은 예전 값이다. 컴파일러 안정화는
`compiler-defects.json`에서 직접 센다.

## 네트워크 단위

| 순서 | id | 상태 | 커밋 |
| ---: | --- | --- | --- |
| 1 | http-async-head-cancel | 완료 | f6ea16a90 |
| 2 | http-inflight-cancel | 완료 | faa0daf99 |
| 3 | http-redirect | 완료 | e6d1d78cd |
| 4 | http-decompress | 완료 | 72b32499e |
| 5 | crypto-primitives | 완료 | bd5be8d4c, d71daa7a5, 45685a7e2, edfe23110, 7bec3cd7e, 6c8a47a1c |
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

### 1. 남은 컴파일러 소유권 사례 (Sol 세션 가능)

사례마다 C#을 먼저 고쳐 집중 사례로 확인하고, C#·SLG 소스의 분기와 진단 결정을 대조한 뒤 SLG를 맞춘다.
그다음 네이티브 컴파일러를 한 번 빌드해 집중 사례와 관련 대조 사례를 돌린다. 재현했다는 사실만으로
self-host 빌드를 시작하지 않는다. 단위마다 근거 JSON, `active-goal-progress.json` 항목, 필요하면
`docs/SPEC.md`를 갱신하고 단독 커밋한다.

1. `[Bag; 2]`처럼 소유 요소를 담은 고정 크기 배열을 if/when/match 결과로 만드는 경우: 관리형 컴파일러는
   두 번 해제하고, 네이티브 컴파일러는 잘못된 IR을 낸다.
   출처: `scripts/contracts/evidence/current-native-fixed-control-result-2026-12-11.json`의 `deferredDefects`.
2. 고정 크기가 아닌 소유 제어 결과를 인자로 넘기는 경우는 네이티브에서 검증하지 않았다(출처 같음).
   사례를 만들어 두 컴파일러의 결과를 비교한다.
3. 비동기 분기 소유권: 분기마다 소비 여부가 다른 소유 바인딩을 C#은 거부하고 SLG는 받아들인다.
   이번 세션에서는 다시 확인하지 않았으므로 재현 사례부터 만든다.
4. 진단 코드 55(중첩 owned 호출)에서 C#과 다를 수 있는 곳. 아직 사례로 확인하지 않았다.
   - `box` 식: C# `ContainsOwnedParameterCall`(`src/Sollang.Compiler/Semantics/SemanticCompiler.cs`
     19126행)에는 `BoxExpression` 분기가 없어 `box` 안의 호출을 찾지 않는다. SLG
     `ownedParameterCallNestedAncestor`(`selfhost/semantic/ownership_check.slg` 215행)는 AST 종류 23(`box`)을
     거부하는 조상으로 본다. 그래서 `box` 안의 owned 호출을 SLG만 거부할 수 있다.
   - 호출 인자 안의 if/when 블록: C#은 같은 함수의 `IfExpression`·`WhenExpression` 분기에서 블록 본문까지
     찾는다. SLG가 같은 범위를 찾는지 확인한다.
   - 검사 대상 함수는 이미 같다. 두 컴파일러 모두 본문 타입이 Unit인 함수만 검사한다
     (C# 2830행, SLG `ownedParameterCallInUnitBody` 253행).

`current-native-fixed-control-result-2026-12-11.json`의 `deferredDefects` 다섯 항목 가운데 앞의 두 항목
(관리형 중첩 payload 이중 해제, 중첩 owned 인자 불일치)은 `4ec10f078`에서, 마지막 2521 항목은
`9a7f497a2`에서 해결했다. 그 근거 파일 자체는 고치지 않았다.

### 2. 네트워크 남은 단위 (Copilot 세션 권장)

1. 7번 tls13-tcp: TLS 클라이언트 세션을 `TcpStream`에 연결하고 WSL의 OpenSSL과 상호 운용을 확인한다
   (`active-goal-progress.json`의 `currentStdlibTlsClientSession.nextStep`과 같다). 이어서 TLS 서버와 HTTPS.
2. 8번 http2: HTTP/2 프레이밍과 HPACK.
3. 9번 http3: QUIC과 QPACK 위의 HTTP/3.

선택 사항: tls-client-session 간헐 실패 원인 확인.
- 기록: `L:\Artifacts\Sollang\v05-subjectwhen-ctl-tls-session\verification.txt` 56–57행.
  Linux `-O1`에서 `fail permanently after a tampered record outcome 10`이 나왔다(기대값 20).
- AES-GCM 태그 비교 결함(`6c8a47a1c`에서 수정)으로 설명된다. 키 공유 값이 실행마다 바뀌므로
  변조한 태그가 약 1/256 확률로 검사를 통과한다. 다만 수정 전후를 같은 조건으로 비교하지는 않았다.
- 확인 방법: 수정 전 stdlib로 빌드한 `L:\Artifacts\Sollang\v05-tlsl-n3\verify.elf`를 WSL에서 1000회 정도
  돌려 outcome 10이 나오는 횟수를 세고, 현재 stdlib로 다시 빌드한 실행 파일과 비교한다.

### 3. 마무리 (Sol 세션 가능)

전체 포맷 검사 → C#·SLG 전수 비교 → 깨끗한 2708/2708 → Stage2/Stage3. 세부 조건은 `AGENTS.md`를 따른다.
이번 세션에서 현재 HEAD로 만든 Stage2·Stage3 빌드는 통과했지만, 정식 게이트를 대신하지는 않는다.

### 이번 세션에 끝낸 일

- `6c8a47a1c` AES-GCM: `stdlib/std/crypto/aes128_gcm.slg`의 `verifyTag`가 바이트 차이를 `bits.xor` 대신
  덧셈으로 누적한다. 집중 검증 18/18. crypto-primitives를 완료로 기록했다.
- `9a7f497a2` subject-when: SLG 생성기가 subject 값을 C# `EmitWhenExpression`처럼 한 번만 읽는다.
  - 관련 회귀 538개(windows-x64 `-O1`): 런타임 통과 456, 빌드만 하는 대화형 사례 3,
    이 스크립트가 지원하지 않는 다중 소스 사례 79. 이전에 통과하던 사례는 하나도 실패하지 않았고,
    2521은 실패에서 통과로 바뀌었다.
  - 711 기대 출력을 갱신했다. 근거: `scripts/contracts/evidence/current-subject-when-condition-domain-2026-12-11.json`.
- `4ec10f078` 중첩 소유권. 두 단위가 같은 파일을 고쳤고 함께 검증했으므로 한 커밋으로 묶었다.
  - A(중첩 enum payload 전달): 중첩 struct 필드를 거쳐 enum payload를 넘길 때 관리형 컴파일러가 그 payload를
    두 번 해제했다. 이제 넘긴 경로만 정리 대상에서 빼고 나머지 소유 필드는 한 번씩 해제한다.
    C#(`LlvmEmitter.Enums.cs`, `LlvmEmitter.Utilities.cs`)을 먼저 고치고 SLG
    (`selfhost/llvm/text/ownership.slg`, `foundation.slg`, `control.slg`)를 맞췄다.
  - B(중첩 owned 호출): 다른 식 안에 있는 owned 호출을 SLG만 받아들였다. SLG에 진단 코드 55를 추가했다
    (`selfhost/semantic/ownership_check.slg`, `selfhost/llvm/emitter/diagnostics.slg`). flow source 안의 호출은
    거부하고, 문장 수준 owned 호출의 인자는 허용하며, member access와 struct·product literal 안의 호출은
    검사하지 않는다. 이 경계는 C# 규칙과 같다.
  - 근거: `scripts/contracts/evidence/current-nested-owner-parity-2026-12-11.json`(33/33). 관리형·네이티브 행렬
    7개, 부정 사례 6/6, stdlib 소스 사전 검사, 전체 포맷 402/402, Stage2·Stage3 빌드가 들어 있다.
    `docs/SPEC.md`에 두 규칙을 적었다.

## 이전 인계 이후 커밋 (3개, push 안 함)

`git log --oneline 041a42efc..HEAD`: `6c8a47a1c`, `9a7f497a2`, `4ec10f078`, 그리고 이 인계 문서 커밋.
그 앞의 34개는 `git log --oneline 3aa012af1..041a42efc`로 본다.

## 현재 제품

- C#(현재 `src/`와 같음): `L:\Artifacts\Sollang\v05-nested-owner-managed-build\bin\Sollang.Compiler.dll`,
  SHA-256 `E094DCE5D62806139FC468CA0E4F04AB67601777EB9C5F69585504493CC9BDD7`. 같은 폴더에 `Sollang.Compiler.exe`도 있다.
  `src/`를 바꾸면 다시 빌드한다.
- C#(`4ec10f078` 이전 `src/`): `L:\Artifacts\Sollang\v05-csharp-projected-build\msbuild\bin\Sollang.Compiler\release\Sollang.Compiler.dll`,
  SHA-256 `0CE538CCBB3251497C1F74D1648C3264257D0BB8957DAB1275F3E1CB4C4ECE20`.
  `v26-handoff-native-build\plan.json`의 `command`가 아직 이 DLL로 selfhost를 빌드한다. 다음 네이티브 빌드부터는
  `command[1]`을 위의 새 DLL로 바꾼다.
- 네이티브(현재 HEAD의 selfhost): `L:\Artifacts\Sollang\v26-handoff-native-build\product\sollangc.exe`,
  SHA-256 `93D1FD10682B84301E0B30F4B25BBBC10E24DDE3B0238688E8085308A2CBB4FD`
- Stage2(위 네이티브 제품이 selfhost를 빌드): `L:\Artifacts\Sollang\v26-stage2-r2\product\sollangc.exe`,
  SHA-256 `5BE39A058D58A15B9667608EDF199F88451B12C1646A91391BF914C820F6B022`
- Stage3(Stage2 제품이 selfhost를 빌드): `L:\Artifacts\Sollang\v26-stage3-r2\product\sollangc.exe`,
  SHA-256 `DA3B3C85EB7B4C046250E7449AB7C92F0D73A1CAE0FEDC30516C557E6CB34892`.
  Stage2 실행 파일과 크기(14,905,856바이트)가 같고, PE 헤더의 TimeDateStamp(오프셋 0x80–0x81) 2바이트만 다르다.

## 작업 방법 (검증된 명령)

- C# 컴파일러 빌드:
  `dotnet build src/Sollang.Compiler/Sollang.Compiler.csproj -c Release --artifacts-path <새 폴더>/msbuild`
- 네이티브 컴파일러 빌드: `L:\Artifacts\Sollang\v26-handoff-native-build\`의 `plan.json`과 `supervisor.py`를
  새 폴더로 복사하고, `plan.json`의 `command`에서 `-o` 경로만 새 폴더의 `product\sollangc.exe`로 바꾼다.
  selfhost에 `.slg` 파일을 새로 추가했다면 `command`와 `inputs`에도 넣는다. 저장소 루트에서
  `python <새 폴더>\supervisor.py <새 폴더>\plan.json`을 실행하면 입력 파일 해시를 실행 전후로 확인하며
  빌드하고, `product\result.json`에 제품 SHA-256을 남긴다.
- Stage2/Stage3 빌드: `v26-stage2-r2`(또는 `v26-stage3-r2`)의 `plan.json`과 `supervisor.py`를 복사하고
  `command[0]`을 앞 단계 제품으로, `-o`를 새 폴더로 바꾼다. 시간 제한은 `supervisor.py`의
  `timeout=900`을 그대로 둔다. 이번에 Stage2는 약 365초, Stage3는 약 560초 걸렸다.
- 프로그램 빌드:
  `<compiler> build <src> -o <out> --target windows-x64|linux-x64 --llvm W:\MyWorks\Sollang\.tools\llvm-22.1.8 -O1`
- 포맷 검사: 바꾼 파일은 `<compiler> format --check <files>`로 빌드 전에 확인한다. 전체 검사는
  `.\scripts\format-authoritative-slg.ps1 -Check -Compiler <관리형 DLL>`(약 4초, 지금 402/402)로 한다.
- 진행률: `.\scripts\show-project-progress.ps1`. 진행 JSON을 고친 뒤에는
  `python -m unittest scripts.test_project_progress_json`을 돌린다.
- 산출물 정리: `scripts/ArtifactLifecycle.ps1`의 `Complete-VerifiedArtifactOutput -TemporaryOnly`로
  검증이 끝난 폴더의 임시 파일을 지운다.
- 컴파일러 변경 순서: C# 먼저 → C#·SLG 소스 대조 → SLG 수정 → 네이티브 한 번 빌드 → 집중 사례.

## 보조 스크립트

모두 저장소 밖의 세션 파일이며 저장소 루트에서 실행한다.

`C:\Users\dimohy\.copilot\session-state\a18c4783-a854-493a-b331-074483df37eb\files\`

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

`C:\Users\dimohy\.copilot\session-state\6aa4afe6-64f3-4494-a49a-77a4f4fb6de8\files\`

- `regress-stream.ps1`: 위 스크립트를 538개 목록 전용으로 고친 판이다. 목록이 정확히 538개가 아니면 거부하고,
  컴파일러·목록·stdlib·사례 입력의 해시를 함께 기록한다.
- `classify-sweep.ps1`: `v05-6aa4afe6-subjectwhen-538`의 결과를 `v05-whenfix-sweep2\results.txt`와 비교해
  `classification.json`을 쓴다. 경로가 스크립트 안에 고정되어 있다.

## 알려진 함정

- 회귀 일괄 실행에서 `*-selfhost-*` 사례는 self-host 모듈 루트를 넘겨야 한다. 넘기지 않으면
  "imported module file not found"로 실패하며, 컴파일러 결함이 아니다.
- 1669는 이전부터 실패하던 사례로 기록되어 있다(이번에는 다시 확인하지 않았다).
- `verify-project-progress.ps1`은 다른 세션의 임시 컴파일러
  (`artifacts/scratch/.../v19903/compiler-build01/compiler.exe`)가 없어서 실패한다.
- `verify-selfhost-async-runtime-focused.ps1`(정적 문자열 불일치)과
  `verify-selfhost-async-parameters-focused.ps1`(오래된 기본 C# 컴파일러)은 HEAD에서도 이미 실패한다.
- `http-client-connect-control` 프로브는 `originFor`에서 ASan 누수가 난다(C#·SLG 공통, 기존 문제).
- `Complete-VerifiedArtifactOutput -KeepCompiler`는 재사용 컴파일러 한도(3개)를 넘었다며
  `ARTIFACT_REUSABLE_COMPILER_LIMIT_EXCEEDED`로 실패한다. 지금은 `-TemporaryOnly`만 쓴다.
- Stage2를 180초 제한으로 돌리면 stdlib 사전 검사와 CPU를 나눠 쓸 때 시간 초과로 실패한다(`v26-stage2-build`).
- PowerShell 명령줄에 `<<<`가 들어가면 파서 오류가 난다. 커밋 메시지는 파일로 써서 `git commit -F`로 넘긴다.
- pytest가 설치되어 있지 않다. Python 테스트는 `python -m unittest`로 돌린다.
- 근거 JSON의 SHA-256은 작업 트리 파일 바이트로 계산한다(`core.autocrlf=true`이므로 줄 끝 상태에 주의한다).
- 디스크 여유 공간은 2026-12-11 19시 기준 L: 54GB, W: 12GB다. 산출물은 L:에 둔다.
  다른 세션의 폴더는 건드리지 않는다.

## 산출물 보존과 정리 (`L:\Artifacts\Sollang\`)

지우지 않는다:
- 근거 JSON이 가리키는 폴더: `v05-nested-owner-managed-build`, `v24-handoff-native-build`, `v24-m-enum`,
  `v24-n-enum`, `v25-handoff-native-build`, `v25-negative`, `v26-handoff-native-build`, `v26-m-owned`,
  `v26-n-enum`, `v26-n-fixed`, `v26-n-owned`, `v26-n-partial`, `v26-n-subject`, `v26-n-try`,
  `v26-stage2-build`, `v26-stage2-r2`, `v26-stage3-r2`, `v27-nested-owner-stdlib-source`,
  `v28-nested-owner-negative`, `v05-6aa4afe6-subjectwhen-538`, `v05-6aa4afe6-subjectwhen-711-final`
- `v05-subjectwhen-ctl-tls-session`, `v05-tlsl-n2`, `v05-tlsl-n3`: 위 2번의 간헐 실패 기록과 수정 전 실행 파일
- `v05-subjectwhen-711`: 711 기대 출력 비교 자료
- `v05-6aa4afe6-nested-payload-managed-repro`: 단위 A의 관리형 재현

분류한 뒤 정리할 후보:
- `v06`부터 `v23`까지의 디버그·추적 빌드(약 7.2GB, 그중 `v23-nested-owned-parity`가 4.1GB).
  지금과 다른 소스로 만들어 lifecycle 스크립트가 정리를 거부한다. `v26` 제품이 이들을 대신한다.
- `v05-subjectwhen-sweep`: 중단된 회귀 실행(226MB). 다시 돌린 결과는 `v05-6aa4afe6-subjectwhen-538`에 있다.
- 빈 폴더 `v24-quick`, `v26-negative`.

## 모델별 작업 배분

GPT-6.2 Sol 세션은 암호·TLS·QUIC 작업에서 보안 필터에 막혀 진행하지 못했다.

- Sol 세션: 1번 남은 컴파일러 소유권 사례, 3번 마무리, 검증 스크립트 수리, 위 정리 후보 분류.
- Copilot 세션: 2번 네트워크 단위(`TcpStream` 위 TLS, OpenSSL 상호 운용, TLS 서버, HTTPS, HTTP/2, HTTP/3)와
  선택 사항인 간헐 실패 확인.
- 두 세션을 동시에 돌리면 같은 작업 트리를 쓰게 된다. 커밋할 때는 `git commit -- <경로>`로 자기 파일만 넣는다.

## 새 세션 시작 문구

Sol 세션:

```text
AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 읽은 뒤 docs/SESSION_HANDOFF.md를 따라 '바로 할 일' 1번(남은 컴파일러 소유권 사례)부터 순서대로 이어서 진행해줘. 2번 네트워크 단위는 다른 세션이 맡으니 건드리지 마.
```

Copilot 세션:

```text
AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 읽은 뒤 docs/SESSION_HANDOFF.md를 따라 '바로 할 일' 2번(네트워크 남은 단위)을 이어서 진행해줘. 1번과 3번은 다른 세션이 맡으니 건드리지 마.
```
