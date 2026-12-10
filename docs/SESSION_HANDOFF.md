# Sollang 새 세션 인계 — 2026-11-14 13:45 KST

상태: 사용자 요청으로 일시 중지(paused). 전체 목표는 미완료이다.
이 문서는 이전 제어 흐름 조합 구현 직후의 인계를 대체한다. 이전 문서는 docs/reference 아래 압축 보존했다.
루트 W:/MyWorks/Sollang, 브랜치 v0.5, HEAD d1ec5149357ca29fb54777bb9e4ebdd02a6681b5.
목표 01a1c86a-5bd6-79c1-9995-563585292cbc의 paused 상태를 호스트 도구로 확인했다.
인계 요청 후 새 빌드·컴파일러 검사·삭제·배포는 시작하지 않았다. 명시적 재개 전에는 실행하지 않는다.

## 새 세션에서 바로 이어갈 위치

1. Slogs instructions와 인계 c386af72-9870-417c-9582-c7a24568590a, 사용자 전체 용어·보고 선호87ca1dfa-82ea-40f6-8f63-154c2cdd7b54를 각각 조회하고 읽는다. 현재 호스트 목표·Git·프로세스·제품·입력을 확인한다.
2. AGENTS.md와 docs/AI_SLG_BEST_PRACTICES.md를 따른다. 이전 인계의 “소스1/7·Native 새12 미실행·조합 코드 미검증”은 현재 상태가 아니다. 제어 흐름과 구문 분석까지 완료해 현재3/7이다.
3. 마지막 embedded-policy-cohorts는 양쪽 실행이 끝났다. 아래 실제 결과를 읽어 정식 qualification·원장 집계와 기존 자동 삭제 결과의 합산을 마무리한다. 이8개 프로그램을 재실행하지 않는다. 원장은 아직 이전580/580 집계이므로 최신 인계의 별도552/552를 누락하지 않는다.
4. authored-policy-bindings의 준비 파일4개를 검토한다. 아직 workflow/state와 실행 결과는 없다. 기존 numeric runner와 simple-task 두 단계 계획을 재사용해 C# 한 프로그램 → 소스 비교 확인 → Native 한 프로그램으로 이어간다. 원래 사례별180초 제한·기대값을 유지한다.
5. 남은 의미 분석·타입 확정·소유권·LLVM 생성의 단계별 충분한 사례 대응을 검토한다. 공유 정책 일부 통과를 의미 분석 전체 통과로 승격하지 않는다. 전체405·표현식78·원본14·이미 끝난 정책을 자동 재실행하지 않는다.

## 정확한 마지막 실행과 준비 자료

공통 경로:
- B=artifacts/scratch/resume-20261113/junction-arity521/envelope553/candidate554
- C=artifacts/verification/current/source-semantic-analysis
- R=artifacts/verification/runs/0136fee7f156

방금 끝난 네 정책:
- C/embedded-policy-cohorts/{contract.json,selection.json,source-comparison.json,workflow.json,state.json}
- R/semantic-embedded-policies/{managed,paired}/result.json
- 양쪽 각각4/4 프로그램 passed, inputsStable=true, processesStopped=true. workflow completed, 2026-11-14T04:37:20.894Z. 실행 세션56541은 exit0으로 종료했다.
- TypeId179·DynTraitPolicy24·FunctionRuntimeContextPolicy7·NativeRuntimePolicy66 = 컴파일러마다276개, 합계552/552 원래 기준값 일치.
- 앞서 완료한 블록 값16/16 및 독립 정책·리터럴564/564와 합치면 선택한13개 모듈과 리터럴의1132/1132다. 별도 보조 함수는 이 분모에 포함하지 않는다.
- 생성 영역은 실제 생산 소스의 바이트를 보존한 작은 입력으로 분리했다. 구현 수정0·새 컴파일러 빌드0. NativeRuntimePolicy의 LLVM 문자열 대조를 실제 런타임 함수 실행으로 주장하지 않는다.
- 기존 자동 수명 관리 실행은 각 출력의 artifact-cleanup-plan.json 및 artifact-cleanup-execution.json 또는 실제 파일명으로 확인한다. 실행 기록의 pendingFiles를 남은 파일로 해석하지 않는다. targets의 실제 부재와 logicalBytes·removedDirectories를 확인한 뒤 합산한다. 이 묶음의 정리 수치는 아직 통합 문서에 반영하지 않았다.

준비만 끝난 보조 함수:
- C/authored-policy-bindings/probe.slg, contract.json, selection.json, source-comparison.json은 존재한다. contract는41721바이트. 실행·검증 미완료이며 계획 승인도 아직 받지 않았다.
- 원래665개 위치 중 동일한 BoxName 사례1개를 명시적으로 연결해664개 고유 사례/컴파일러, 실제 예정1328개다. 원래665개를 실행했다고 집계하지 않는다.
- 그룹별 고유 사례: Parser83, SemanticTypeRegistrationNames155, SemanticTypeDisplayNames54, BuiltinTypeDefinitions295, TypeDefinitionTable8, StorageTypeDefinitions69.
- 중복: SemanticTypeRegistrationNames.BoxName:Int:false, false: / 원본1916·1966행. 양쪽 모두 typeNames.boxName("Int", false, false, "")이며 원래 기대값true. production type_name_policy.slg:124의 동일한 순수 Boolean 판단이다. selection.json의 duplicateAliases를 보존한다.
- 원래 전체 runtime-policy-probe.slg와 기대값은 수정하지 않았다. 원래 C# oracle91/91은 B/policy-oracle1296/result.json. 원래 통합171KB 프로그램 자체는 아직 실행하지 않았다.
- END_AUTHORED_POLICY_BINDINGS 경계 표시는 마지막 빈 결과·공백 보존을 위한 것이다. 기대값을 현재 출력으로 대체하지 않는다.
- 의존성은 원래 contract의 additionalSources[0,11,13,14]. 원본 contract·전체 probe·SelfHostPolicyTests.cs도 입력 해시 대상으로 유지한다.

## 현재 목표별 진행

| 목표축 | 완료/전체 | 진행률 | 범위 |
| --- | ---: | ---: | --- |
| 컴파일러 안정화 | 363/884 | 41.06% | 후보519, 미해결 C385·C742 |
| 현재 공유 정책 집중 검증 | 1132/1132 | 100.00% | 선택한13개 모듈·리터럴; 별도 보조 함수 제외 |
| 현재 소스 단계 | 3/7 | 42.86% | 표현식·제어 흐름·구문 분석 |
| 전체 쌍 대조 | 810/810 | 100.00% | M752/N1234, 각405 |
| 표현식 집중 검증 | 78/78 | 100.00% | 각39 |
| 현재 원본 검사 | 14/14 | 100.00% | 각7 |
| 제어 흐름 새 실행 | 24/24 | 100.00% | 양쪽 새12, 기존19와 각각31 조합 |
| 구문 분석 | 48/48 | 100.00% | 양쪽24 |
| 동결 실행 | 116/2708 | 4.28% | 기준M752/N768, N1234 통과 아님 |
| 동결 stdlib/runtime | 6/22 | 27.27% | 나머지16 |
| Stage2/Stage3 | 0/2 | 0.00% | 미완료 |
| Windows 최종·검사 정리·전체 디렉터리 정리 | 미확정 | 미확정 | 필수 목록·전체 분모 미확정 |

최근 공유 정책 실행 실패 없음. C385·C742는 미해결이고 보조 함수·남은 단계·최종 검증은 미검증이다. 이전 실패·취소·준비 오류 기록은 보존한다.
1043 입력 수리·과거102 flags0/4·1010 생성자8/9 선택은 미응답이다. 재개 지시를 그 답으로 해석하지 않는다.

## 완료한 소비 경로와 검사 위치

- scripts/verification.ps1이 정식 진입점, scripts/contracts/verification-suites.json은15묶음, artifacts/verification/current/index.json이 연결 권위다.
- compiler-focused는 마지막 완료한 standalone-cohorts 계획에 연결돼 있다. semantic-analysis 전체는 아직 실행 승인·완료 상태가 아니다.
- scripts/verification_observations.py, phase_observation_coverage.py, verification_phase_observations.py는 생산 경로에 통합했다. 집중 회귀12개 통과. immutable-observation-set-v1 기록을 실제 정식 검증기가 소비한다.
- 소스 단계 qualification: scripts/contracts/evidence/source-phases/{expression-lowering,control-flow,parsing}/0136fee7f156/qualification.json.
- 제어 흐름 기존19+새12를 양쪽31개로 조합하고 독립 조회·정식 검증까지 통과했다. 구문 분석은 현재 입력으로 양쪽24개를 새로 실행해 통과했다.
- 기존 생산 도구4개의 봉인은 artifacts/verification/snapshots/0136fee7f156-expression-lowering/producer-snapshot.json에 있다. 원래 inputHashes·시각을 현재 값으로 조작하지 않는다. 소스·제품·기대값에는 봉인 예외를 확대하지 않는다.
- 레거시 표현식 읽기 전용 진입점의 생산 도구 호환성 검토는 남아 있다. 정식 canonical 소비 경로 통과와 모든 레거시 진입점 지원을 혼동하지 않는다.
- 의미 분석은75개 결정 중 기존 후보41개, 후보 없는34개다. 준비·일부 정책 실행을 전체 결정 완료로 세지 않는다. 남은 단계 결정 수는 타입 확정49·소유권57·LLVM81이다.

## 보호 제품과 실행 방법

- M752 B/managed752/compiler/Sollang.Compiler.dll SHA256 AAF5134D4859A056D4533D5114CA9E57C288EB8A626707BF75D3DFA2FB913D06
- N1234 B/native1234/compiler.exe SHA256 0136FEE7F1560E8E2978F4A594C6A4F392D922368FD4F41804DF2D35B88B7F04
- 기준N768 B/native768/compiler.exe SHA256 60FA2050D3EAD53B60D07552F549F65BC36A663815F36CE76D1C102EAD80C4BD
- 포매터 artifacts/scratch/resume-20261111/result-membership-native03/compiler.exe SHA256 B09FD3C08B804F67BDA18FC09AAA63B326BD7AE262B09B1136E2B5641B7A2758

명시적 재사용3개 M752·N768·포매터와 후속 소비 중인N1234를 보호한다. 원본·소스·기대값·실패·취소·미검증 자료를 삭제하지 않는다.
기존 scripts/verify-c385-preir-call-numeric.py를 재사용한다. --mode managed 이후 --mode paired --managed-proof <managed/result.json> --source-comparison <비교.json> --build B/native1234로 Native만 이어간다.
공통 인자는 --contract <contract.json> --managed-compiler B/managed752/compiler/Sollang.Compiler.exe --format-compiler <포매터> --artifact-cleanup execute와 명시적 재사용3개 --reusable-compiler-directory다. 지난 embedded/standalone 계획을 데이터만 바꿔 재사용한다.
workflow는 W:/MyWorks/AgenticShaping/scripts/run-workflow.mjs로 실행한다. Slogs prepare_workflow에는 read_bytes().decode('utf-8')의 실제 원문을 전달한다. read_text의 CRLF 정규화로 계획 해시를 바꾸지 않는다.
생성 정책 헤더의 C# 해시는 생성기와 같은 LF 정규화 규칙이다. 실제 실행 입력은 원래 바이트 해시를 계속 검사한다.
기능 수정 시 C# 구현·집중 확인 → 대응 C#/SLG 소스·분기·진단 비교 → SLG 구현 → 묶음 빌드·집중 쌍 대조 순서다.

## 정리와 동반 개선

사람용 정리 결과는 docs/ARTIFACT_CLEANUP_RESULTS_20261113.md 하나로 유지한다. 기계 합산은 artifacts/verification/current/workspace-hygiene/summary.json이다.
현재 합산은9550파일·622디렉터리·57,363,181,710논리바이트 삭제다. 방금 끝난 embedded 묶음은 아직 합산 전이다. 이동을 실제 삭제나 공간 회수로 세지 않는다.
기존 must_delete 이동45사례·288파일·681,854,409바이트 및 빈 디렉터리3개의 보존 기록이 있다. 사용자가 직접 지웠을 수 있으므로 현재 존재를 다시 확인한다.
삭제가 정책에 막히면 루트의 단일 must_delete 아래 허용된 이동을 수행한다. 다른 삭제 API로 우회하지 않는다.
루트655→61항목·28개 역할 분류는 하위 전체 정리 완료가 아니다. 실제 웹 app/public/assets와 사용자 drafts를 보호한다. 오래된4개 파싱 출력은 충분한 종료·해시 근거가 없고, .artifacts/baseline-wt/.git의 과거P경로는 별도 검토 대상이다.
Slogs 작업명 표시 운영20261114092721·workflow절차2026.11.14.1은 실제4/4 확인. core 정책 교체 API 실패로 core2026.11.13.1은 유지했다.
Agentic Shaping 공개v0.8.1 d13b4d3e7557bfb0e1d701aa320cbb9e69b517a0과 공개27/27·전체265·게시14/14는 완료한 동반 작업이다. Sollang 전체 완료로 간주하지 않는다.
Git의 기존 수정·미추적 파일은 보존했다. 이번 인계만으로 커밋·푸시하지 않았다.
