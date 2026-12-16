# Sollang v0.5 세션 인계 · 2026-12-16 17:05 KST

사용자가 사용량 소진에 대비해 인계를 남기고 작업을 계속하라고 요청했다. **작업을 중단하지 않았다.**
이 기록은 해당 시점의 상태다. 이후 커밋과 검증 기록을 먼저 대조하고, 다른 세션에서 실행 중인 작업을 중복 실행하지 않는다.
기준 저장소는 `W:\MyWorks\Sollang`, 브랜치는 `v0.5`다. 기록 직전 커밋은 `d087732a3`이며 푸시하지 않았다.
12월 11일자 인계 원문은 `git show d087732a3:docs/SESSION_HANDOFF.md`로 볼 수 있다. 이전의 소유권 1-1~1-4는 모두 완료했다.

## 재개 순서

1. Slogs LLM Wiki의 Sollang 기준과 사용자 전체의 한국어 용어·보고 기준을 각각 확인한다.
   `AGENTS.md`, `docs/AI_SLG_BEST_PRACTICES.md`, `.agents/skills/sollang-llvm-optimization/SKILL.md`를 읽는다.
   `git status --short --branch`와 `git log --oneline -15`로 아래 시점 이후의 변경을 확인한다.
2. 호스트의 활성 목표를 확인한다. 컴파일러 안정화 및 표준 라이브러리·런타임을 각각 100%까지 진행한다.
   이전 목표의 888개는 당시 분모다. 결함이 추가돼 현재는 896개다. 한국어로 매번 네 축의 실측 완료/전체와 백분율을 보고한다.
3. 먼저 아래의 미커밋 소스와 빌드 결과를 확인한다. C# 검증 → 양쪽 소스 비교 → SLG 수정 → 관련 예제 양쪽 검증 순서를 지킨다.
   이미 통과한 검사는 입력과 제품이 같으면 재사용한다. 실패·미실행·진행 중을 구분하고 해당 단위의 원인부터 고친다.
4. 이번에 사용자가 특히 요청한 목표는 **같은 일을 할 때 SLG가 사용하는 총 CPU 시간을 C# 수준까지 줄이는 것**이다.
   전체 경과 시간, CPU 시간, 생성한 프로그램의 실행 시간을 나눠 측정한다. 개선 단위마다 증거 JSON과 진행 항목을 남기고 로컬 커밋한다.
   푸시하지 않는다. 이 문서는 다시 인계 요청을 받았을 때 갱신한다.

## 측정값과 확인 위치

| 작업 | 완료/전체 | 근거 |
| --- | ---: | --- |
| 컴파일러 안정화 | 888/896 (99.11%) | `scripts/contracts/compiler-defects.json`의 closed 수. 893~900번은 candidate-fixed, open 0건 |
| 현재 집중 검증 | 17/17 (100.00%) | C# 사전 검증 4건, 표준 라이브러리 전체 1건, LLVM 생성과 프로그램 실행 12건 |
| Stage2/Stage3 | 0/2 (0.00%) | `scripts/contracts/active-goal-progress.json`의 stageGates. Windows와 Linux 정식 고정점 검증 전 |
| 표준 라이브러리·런타임 | 16/22 (72.73%) | `scripts/contracts/stdlib-evolution-progress.json`의 complete 수 |

Windows 전체 비교 2,708건은 과거 제품으로 통과했다(`da2233dcb`). 현재 변경을 포함한 제품으로는 아직 검증하지 않았다.
최근에는 표준 라이브러리 확장에 따른 LLVM 기대값 226건을 검토하고 실행과 진단을 대조했다.
근거는 `scripts/contracts/evidence/current-provider-llvm-contracts-2026-12-16.json`과 진행 항목 `provider-contracts-1182`에 있다.

## CPU 최적화 진행 상황

아래에서 `f숫자-이름`은 별도 설명이 없으면 `artifacts/scratch/` 아래 경로다.
이전 검증 쌍과 비교 기준은 다음과 같다.

- C# Release는 `f1117-managed/compiler/Sollang.Compiler.dll`이다. SHA-256은 `5668D10E6A2C5AD08E24CC7D36D2C4EBB0C2C9F8F7CC432F1C51A62688C0BF84`다.
- 직전 SLG는 `f1140-pair/compiler.exe`다. SHA-256은 `4EED477B576FE87CA25183B20FC97BBC39065C00A31F9A76D3BA82842B66F136`이다.
  `f1140-proof/verified.json`의 943건이 통과했다. 전체 소스 서식 검사용 제품은 `f624-pair/compiler.exe`다.
- `f1142-summary/post.json`에서 네 프로젝트(144, 418, 638, 1443)의 빌드 CPU 시간 중앙값 합은 SLG 129.594초, C# 114.969초다.
  SLG의 CPU 사용 시간이 12.72% 더 길었다. 경과 시간은 SLG 59.610초, C# 61.640초다.
  `f1160-summary/post.json`의 별도 실험에서는 프로필 기반 최적화로 실제 빌드가 느려져 적용하지 않았다(`5817b03c9`).
- 같은 PC에서 `artifacts/f1082i`의 고정 입력, Windows x64, LLVM 22.1.8, `-O1 --keep-temps`를 유지한다.
  준비 실행 12회와 본 측정 36회를 분리한다. 원래 SLG, 변경한 SLG, C# 순서를 번갈아 별도 프로세스로 실행한다.
  자식 프로세스를 포함한 CPU 시간과 경과 시간을 비교하고 실행 출력과 SLG의 변경 전후 LLVM 해시를 확인한다.
  실측 중에는 다른 빌드를 겹치지 않는다.

## 미커밋 변경 7개와 다음 검사

다음 변경은 이 작업의 일부다. 다른 작업이 이어졌다면 현재 파일과 아래 결과에 기록된 해시부터 대조한다.

- `selfhost/syntax/{lexer,parser,ast}.slg`에서 버퍼를 미리 확보하고 구문 트리 복사를 줄였다.
  호출 직후 같은 토큰 위치에서 실패한 필수 구문만 다시 검사하지 않도록 했다.
  `f1180-*`, `f1184-*`, `f1185-cost`, `f1186-*`, `f1196-*`, `f1198-*`, `f1199-*`에 변경 전후 대조 결과가 있다.
  부분 측정에서 CPU 시간이 각각 9.13%, 4.27% 줄었다. 두 수치를 더하거나 전체 빌드 개선율로 사용하지 않는다.
- `selfhost/semantic/module_interfaces.slg`에서 선언 식별용 버퍼를 재사용한다. `f1187-identity/changed-keys`와 `f1187-identity/key-cost` 참조.
  189개 파일의 선언 13,567개와 식별 정보 2,716,155개를 대조했다. 해당 경로의 CPU 시간은 8.06% 줄었다.
- `selfhost/ir/typed/{ordinary_function,type_queries}.slg`에서 선언 순서를 유지한 채 파일별로 형식을 찾는다.
  `scripts/verify-selfhost-compiler-contracts.ps1`에서 필드 여섯 개를 모두 검사한다. `f1193-declarations` 참조.
  기존 정적 검사의 두 필드 조건을 고쳤고 각 필드를 하나씩 누락한 경우도 모두 검출했다.

1. `f1200-input/comparison.json`은 C# 검증과 각 변경 전 소스 비교를 연결한다. 서식 402건과 정적 검사가 통과했다.
   `f1200-semantics`, `f1200-stdlib`, `f1200-emission`의 `result.json`을 확인한다.
   LLVM 12건 통과 후 수명 관리 도구가 중간 파일을 정리해, 임시 빌드 준비 코드가 `emitted.ll`을 다시 읽는 단계에서 멈췄다.
   결과 JSON의 해시, 출력 목록, 정리 계획과 실행 결과를 대조한다. 실제 빌드 스크립트의 필수 검사를 유지한다.
2. `f1202-canonical/result.json`과 `f1202-pair/result.json`이 생겼으면 상태와 실행 프로세스부터 확인한다.
   빌드는 `scripts/build-focused-selfhost-compiler.ps1`로 C# 제품, 위 사전 검사 결과, `f624-pair`, O2, 24개 작업을 사용한다.
   통과한 제품을 고정하고 다음 집중 검사를 수행한다.
3. C#의 `f1187-identity/final-windows-m` 6건과 `f1193-declarations/trees-final-windows-m` 3건은 최종 소스로 통과했다.
   독립 예제는 같은 디렉터리의 `examples-base-{windows,linux}-m` 각 15건을 쓴다.
   SLG와 결과를 대조하고, `f1121-dispatch`의 Windows와 Linux 각 18건도 비교한다.
   구문 분석은 파일 359개, 불완전한 입력 381개, 추가 입력 5,742개와 식 재생을 검사한다.
   토큰과 구문 트리, 선언 식별 정보도 원본과 바이트 단위로 대조한다. `f1202-proof/verified.json` 확인 후 `f1203-summary` 측정으로 넘어간다.
4. 모든 원인이 해결되면 최신 한 쌍으로 Windows 2,708건 전체 비교를 한 번 진행한다.
   기존 입력을 덮어쓰지 않는다. `f1170-inputs/review-before-writing.json`의 frozen 219건과 기존 입력 변경 내역을 반영하고 검증한다.
   실패한 경우 그 쌍을 유지해 남은 범위를 마친다. 마지막 통과 제품, 실패 제품, 입력과 실제 출력을 비교한다.
   원래 실패, 새 실패, 정상 대조 예제를 함께 검사한다. `scripts/verification_compiler_closure.py`와 각 결함의 필수 조건을 확인한 뒤 상태를 바꾼다.
5. 남은 표준 라이브러리 6개 단위는 HTTP, 일반 알고리즘, 시간 값, 자식 프로세스, 텍스트와 경로, 압축 및 보관 형식이다.
   Windows와 Linux에서 확인하고 언어 문제가 드러나면 같은 순서로 컴파일러를 먼저 고친다.
   최종 소스 전체의 서식을 확인한 뒤 양쪽 플랫폼에서 Stage1 → Stage2 → Stage3을 빌드하고 정규화한 LLVM을 비교한다.
   PE 시간 기록만 다른 결과를 정식 고정점 통과로 세지 않는다.

## 같은 PC에서 임시 검증 절차 복구

아래 파일은 Git에 포함되지 않는다. 다른 세션에서도 같은 작업 디렉터리를 사용한다.
`artifacts/scratch/f1204-handoff/resume.json`에 변경한 일곱 파일의 해시, 당시 사용한 검증 함수의 순서와 해시, 명령을 기록했다.
실행 전에 해당 코드를 검토하고 변경 여부를 확인한다. `artifacts/f11/temp`를 임시 경로로 쓰며 환경 변수는 이 프로세스에만 적용한다.
다음 예시는 함수만 불러오고 변경된 소스 목록을 표시한다. 빌드나 전체 비교를 시작하지 않는다.

```powershell
$env:DOTNET_ADD_GLOBAL_TOOLS_TO_PATH='false'
$env:DOTNET_TieredPGO='0'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:TEMP=$env:TMP=(Resolve-Path artifacts/f11/temp).Path
$env:PYTHONIOENCODING='utf-8'
$env:DOTNET_CLI_HOME=$env:TEMP
@'
import sys, json, hashlib
from pathlib import Path
p = Path('artifacts/scratch/f1204-handoff/resume.json')
digest = lambda f: hashlib.sha256(Path(f).read_bytes()).hexdigest()
assert digest(p) == '2bf9341d77b1775a8076f37f0c2b88bb36d0c1435a017409c7ffafb1da01e9ac'
manifest = json.loads(p.read_bytes())
assert all(digest(k) == h for k,h in manifest['recipes'].items())
sys.path[:0] = ['scripts','artifacts/f6']
from evidence import *
base618 = Path('artifacts/scratch/f617-recipe')
for name in manifest['recipes']:
    exec(compile(read(name),name,'exec'))
print('available', len(manifest['recipes']), [k for k,h in manifest['modified'].items() if digest(k)!=h])
'@ | python -B -
```

필요한 함수는 `tests1202.json`, `bench1203.json`, `build1018.json`에서 확인한다.
`check1202('n')`, `check1202('n',True)`, `prep1202()`, `isolate1132`, `trace1202()`, `probe1180`, `driver1188`은
독립적으로 검증 결과를 남긴다. 기존 출력 폴더에 덮어쓰지 않는다. 성공 후에도 후속 검증에 쓰는 제품과 입력을 보호한다.
미완료·실패·변경된 출력은 보존하고, 검증이 끝난 생성물은 `scripts/ArtifactLifecycle.ps1`로 정리한다.
