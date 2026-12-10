# Sollang 새 세션 인계 — 2026-12-10 19:35 KST

상태: 진행 중. 전체 목표는 미완료이다. 이전 인계(2026-11-14)는 git 이력에 남아 있다.
루트 W:/MyWorks/Sollang, 브랜치 v0.5, HEAD f6ea16a90 (push 안 함).

## 새 세션에서 먼저 할 일

1. AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 읽고 그 순서를 따른다.
2. `git log --oneline -3`과 `git status --short`로 HEAD f6ea16a90과 작업 트리를 확인한다.
3. scripts/contracts/active-goal-progress.json의 `currentStdlibHttpAsyncHeadCancel`과
   scripts/contracts/evidence/current-http-async-head-cancel-2026-12-11.json을 읽는다.
4. 아래 "남은 단위"의 첫 미완료 단위부터 이어간다.

## 완료한 단위 (1/10)

커밋 f6ea16a90 — 비동기 취소 + HTTP 비동기 응답 헤드.
- C#·SLG 공통 수정 2건:
  - 취소된 비동기 상태가 일부 필드가 이동된 move 인자를 남은 필드만 해제한다
    (selfhost/llvm/text/functions.slg `emitAsyncCancelledInputs`, C# LlvmEmitter.Async.cs).
  - 한 분기에서만 집합체로 이동한 바인딩은 경로 소유 플래그로 다른 분기에서 해제한다
    (selfhost/llvm/text/function_returns.slg 집합체 이동 판정). 회귀 사례 2925.
- stdlib: `Exchange.beginReceive`, `AsyncHeadReader.read`, `AsyncHeadProgress`, `AsyncResponse`.
- 검증: 프로브 scripts/probes/http-client-async-head (Windows·Linux·ASan 일치),
  소유 배열 해제 검사 6/6, HTTP 계약 검증기 27개 공개 API 통과.

## 남은 단위 (순서 유지)

| 순서 | id | 내용 |
| ---: | --- | --- |
| 2 | http-inflight-cancel | 요청 쓰기·응답 본문 읽기 중 비동기 취소 (`AsyncResponse` 본문 읽기 포함) |
| 3 | http-redirect | 명시적 리다이렉트 정책 (자동 재전송 금지 원칙 유지) |
| 4 | http-decompress | 명시적 압축 해제 (gzip/deflate) |
| 5 | crypto-primitives | TLS 1.3에 필요한 순수 Sollang 암호 기본 요소 |
| 6 | x509-pki | X.509 파싱·체인 검증 |
| 7 | tls13-tcp | TCP 위 TLS 1.3 |
| 8 | http2 | HTTP/2 프레이밍 |
| 9 | http3 | HTTP/3 (QUIC) |
| 10 | final-gates | Stage2/Stage3, 원장·문서 정리, 커밋 |

각 단위는 독립 커밋으로 끝낸다. 단위마다 다음을 갱신한다:
docs/SPEC.md(HTTP 클라이언트 절), docs/STDLIB_EVOLUTION.md(HTTP 행),
scripts/contracts/http-client.json(+schema, verify-http-client-contract.ps1),
active-goal-progress.json 항목, scripts/contracts/evidence/ 아래 새 근거 JSON.

## 작업 방법 (검증된 명령)

- C# 컴파일러 빌드:
  `dotnet build src/Sollang.Compiler/Sollang.Compiler.csproj -c Release --artifacts-path <dir>/msbuild`
- SLG 네이티브 컴파일러 빌드: artifacts/sf5/tcp-connect-within/native-compiler/build.execution.json의
  `command`를 그대로 쓰되 `-o`만 새 경로로 바꾼다. 약 1분, 약 0.2GB.
- 프로그램 빌드:
  `<compiler> build <src> -o <out> --target windows-x64|linux-x64 --llvm W:\MyWorks\Sollang\.tools\llvm-22.1.8 -O1`
- 포맷: `<compiler> format --check <files>` (SLG 변경 후 빌드 전에 필수).
- 소유권 회귀: `scripts/verify-selfhost-owned-array-cleanup.ps1 -Compiler <exe> -LlvmRoot <llvm> -Fixture <name>`
  (`-Fixture`는 스크립트 목록의 정확한 이름만 허용).
- HTTP 계약: `pwsh -File scripts/verify-http-client-contract.ps1`.
- 순서: C# 먼저 → C#·SLG 소스 대조 → SLG 수정 → 네이티브 한 번 빌드 → 집중 사례.

현재 제품 (다음 단위에서 재사용 가능, 소스가 바뀌면 다시 빌드):
- C#: artifacts/sf5/http-async-head/dev3/msbuild/bin/Sollang.Compiler/release/Sollang.Compiler.dll
- 네이티브: artifacts/sf5/http-async-head/native9/sollangc.exe (SHA256 7CF79F35…3884)
- 이전 기준 네이티브: artifacts/sf5/tcp-connect-within/native-compiler/sollangc.exe

## 알려진 함정

- 회귀 일괄 실행에서 `*-selfhost-*` 사례는 selfhost 모듈 루트를 넘겨야 한다. 넘기지 않으면
  "imported module file not found"로 실패하며 컴파일러 결함이 아니다.
- 1669·2521은 변경 전 컴파일러에서도 실패한다 (기존 문제).
- verify-project-progress.ps1은 다른 세션의 임시 컴파일러
  (artifacts/scratch/.../v19903/compiler-build01/compiler.exe)가 없어 실패한다.
- verify-selfhost-async-runtime-focused.ps1(정적 문자열 불일치)과
  verify-selfhost-async-parameters-focused.ps1(오래된 기본 C# 컴파일러)은 HEAD에서 이미 실패한다.
- C#은 비동기 분기에서 소유권이 다른 바인딩을 거부하지만 SLG는 허용한다 (미해결 불일치).
- http-client-connect-control 프로브는 originFor에서 ASan 누수가 있다 (C#·SLG 공통, 기존 문제).
- W: 디스크 여유 공간을 확인한다. 다른 세션 디렉터리(sf5/rx, http-async-head의 diagnostic-*·managed-*)는 건드리지 않는다.

## 필터 차단 대응

GPT-6.2 Sol 세션은 2·5·6·7·8·9 단위(취소·암호·인증서·TLS·HTTP/2·3)에서 보안 필터에 막힐 수 있다.
이 단위들은 다른 모델 세션에서 진행하고, Sol 세션에는 10단위(Stage2/Stage3·원장 정리),
검증 스크립트 수리, 문서 정리처럼 네트워크 보안 구현이 아닌 작업을 맡긴다.