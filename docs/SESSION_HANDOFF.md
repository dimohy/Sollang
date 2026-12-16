# Sollang v0.5 세션 인계 · 2026-12-16 17:43 KST

**사용자 요청으로 작업을 중지했다.** 사용자가 재개를 요청하면 아래 순서로 이어 간다.
기준 저장소는 `W:\MyWorks\Sollang`, 브랜치는 `v0.5`다. 기록 직전 커밋은 `c8d51fbe0`이며 푸시하지 않았다.
성능 개선 작업 중인 파일 7개는 이 작업 디렉터리에 그대로 있다. 커밋만으로는 최신 빌드를 재현할 수 없다.
다음 작업은 **검증을 통과한 제품으로 네 프로젝트의 빌드 CPU 시간을 측정하는 것**이다. 재빌드나 전체 비교부터 시작하지 않는다.
12월 11일자 인계 원문은 `git show d087732a3:docs/SESSION_HANDOFF.md`로 볼 수 있다. 이전의 소유권 1-1~1-4는 모두 완료했다.

## 재개 순서

1. Slogs LLM Wiki의 Sollang 기준과 사용자 전체의 한국어 용어·보고 기준을 각각 확인한다.
   `AGENTS.md`, `docs/AI_SLG_BEST_PRACTICES.md`, `.agents/skills/sollang-llvm-optimization/SKILL.md`를 읽는다.
   `git status --short --branch`와 `git log --oneline -15`로 아래 시점 이후의 변경을 확인한다.
2. 호스트에서 목표 상태를 확인하고 새 세션의 목표에 현재 원장을 연결한다. 컴파일러 안정화 및 표준 라이브러리·런타임을 각각 100%까지 진행한다.
   이전 목표의 888개는 당시 분모다. 결함이 추가돼 현재는 897개다. 한국어로 매번 네 축의 실측 완료/전체와 백분율을 보고한다.
3. 먼저 아래의 미커밋 소스와 빌드 결과를 확인한다. C# 검증 → 양쪽 소스 비교 → SLG 수정 → 관련 예제 양쪽 검증 순서를 지킨다.
   이미 통과한 검사는 입력과 제품이 같으면 재사용한다. 실패·미실행·진행 중을 구분하고 해당 단위의 원인부터 고친다.
4. 이번에 사용자가 특히 요청한 목표는 **같은 일을 할 때 SLG가 사용하는 총 CPU 시간을 C# 수준까지 줄이는 것**이다.
   전체 경과 시간, CPU 시간, 생성한 프로그램의 실행 시간을 나눠 측정한다. 개선 단위마다 증거 JSON과 진행 항목을 남기고 로컬 커밋한다.
   푸시하지 않는다. 이 문서는 다시 인계 요청을 받았을 때 갱신한다.

## 측정값과 확인 위치

| 작업 | 완료/전체 | 근거 |
| --- | ---: | --- |
| 컴파일러 안정화 | 888/897 (99.00%) | `scripts/contracts/compiler-defects.json`의 closed 수. 893~901번은 candidate-fixed, open 0건 |
| 현재 집중 검증 | 6974/6974 (100.00%) | `artifacts/scratch/f1219-proof/verified.json`의 completed와 total. CPU 비교는 미실행 |
| Stage2/Stage3 | 0/2 (0.00%) | `scripts/contracts/active-goal-progress.json`의 stageGates. Windows와 Linux 정식 고정점 검증 전 |
| 표준 라이브러리·런타임 | 16/22 (72.73%) | `scripts/contracts/stdlib-evolution-progress.json`의 complete 수 |

Windows 전체 비교 2,708건은 과거 제품으로 통과했다(`da2233dcb`). 현재 변경을 포함한 제품으로는 아직 검증하지 않았다.
최근에는 표준 라이브러리 확장에 따른 LLVM 기대값 226건을 검토하고 실행과 진단을 대조했다.
근거는 `scripts/contracts/evidence/current-provider-llvm-contracts-2026-12-16.json`과 진행 항목 `provider-contracts-1182`에 있다.

## CPU 최적화 진행 상황

아래에서 `f숫자-이름`은 별도 설명이 없으면 `artifacts/scratch/` 아래 경로다.
성능 측정에 사용할 세 제품과 이전 측정값을 구분한다.

- C# Release는 `f1117-managed/compiler/Sollang.Compiler.dll`이다. SHA-256은 `5668D10E6A2C5AD08E24CC7D36D2C4EBB0C2C9F8F7CC432F1C51A62688C0BF84`다.
- 최신 SLG는 `f1219-pair/compiler.exe`다. SHA-256은 `081A31003E4A71254651AD48B6B320D2BC2FC3014D67D346958A6348A729279E`다.
  O2, 작업 24개로 빌드했다. `f1219-canonical`에 LLVM 원본을 보존했다.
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

## 마지막으로 확인한 결과

첫 빌드 `f1202`에서 예제 9건이 실패했다. SLG가 조건문 안의 `reserve`와 `pushAll`의 결과를 `Unit`으로 판단하지 못했다.
직전 제품에서도 재현했다. C#의 정상 동작과 양쪽 소스를 대조하고 SLG를 수정했다.
재현 커밋은 `1f17a4bf3`, 수정 커밋은 `c8d51fbe0`, 진행 항목은 `candidate-901`이다.
`scripts/contracts/evidence/current-conditional-storage-unit-2026-12-16.json`에 수정 근거 65건이 있다. 아래 검증과 중복 집계하지 않는다.

`f1200-input/comparison.json`과 `f1217-input`에서 소스 비교와 사전 검사를 확인한다. 서식 402건, 정적 검사, 의미 분석 4건,
표준 라이브러리 162개 파일, LLVM 생성·실행 12건이 통과했다. 최신 `f1219-proof/verified.json`의 SHA-256은
`B59BB5963360FCD3D03F4FD82FB284E54C6F06EB33E4CE364802E7107EC2F736`이다.
집중 검증은 기존 실패 9건을 포함한 예제 39건, 호출 36건, 배열 연산 10건, 분기 20건, 대조 예제 26건,
구문 분석 359건, 불완전한 입력 381건, 추가 입력 5,742건, 식 재생 1건, 구문 트리 359건, 선언 식별 정보 1건이다.

## 재개 후 실행할 일

1. 아래 복구 절차로 소스와 제품 해시를 확인한다. 다른 빌드가 없는 상태에서 `bench1222(); finish1222(); post1222()`를 실행한다.
   아직 시작하지 않았다. 이미 실행한 기록이 있으면 `f1222-time-*`과 `f1222-summary/post.json`을 먼저 확인한다.
   측정 중 출력이나 LLVM 해시가 달라지면 원인을 조사한다. 직전 제품의 12.72% 차이를 최신 결과로 보고하지 않는다.
2. 준비 실행 결과를 보존하고 별도 프로세스에서 `observe1223(('144','418','638','1443')); stats1223()`를 실행한다.
   계측용 `f1223-meter/probe.exe`는 빌드만 마쳤다. `f1223-recipe`와 `f1147-recipe`의 `summary.json`, `loops.json`을 비교한다.
   중첩 호출 시간은 합산하지 않는다. 계측용 제품의 시간은 공식 비교에서 제외한다.
3. 위 세 개선 단위별로 집중 검증과 공통 성능 측정의 근거를 남긴다. 각 단위의 증거 파일, 진행 항목, 로컬 커밋을 하나씩 만든다.
   CPU 사용 시간이 여전히 길면 실제 반복 횟수와 메모리 할당량, LLVM 코드를 확인한 뒤 다음 변경을 정한다.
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
`artifacts/scratch/f1204-handoff/resume.json`에 기본 절차 506개, `f1227.json`에 추가 절차 22개와 최신 소스 7개의 해시 및 재개 명령을 기록했다.
이전 `resume.json`과 `f1225.json`의 실행 명령은 사용하지 않는다.
실행 전에 해당 코드를 검토하고 변경 여부를 확인한다. `artifacts/f11/temp`를 임시 경로로 쓰며 환경 변수는 이 프로세스에만 적용한다.
다음 예시는 기록과 소스, 제품을 확인하고 함수를 불러온다. 빌드나 측정을 시작하지 않는다.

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
delta = p.with_name('f1227.json')
assert digest(delta) == 'dec40b9d5a996d410c6d2367972a20b16b773b0cbb642f99fa8514b48501f97e'
latest = json.loads(delta.read_bytes())
assert latest['extends'] == p.as_posix() and latest['head'].startswith('c8d51fbe0')
recipes = {**manifest['recipes'], **latest['recipeDelta']}
assert len(recipes) == 528 and len(latest['sources']) == 7
assert all(digest(k) == h.lower() for k,h in {**recipes, **latest['sources']}.items())
proof = Path('artifacts/scratch/f1219-proof/verified.json')
assert digest(proof) == 'b59bb5963360fcd3d03f4fd82fb284e54c6f06eb33e4ce364802e7107ec2f736'
results = json.loads(proof.read_bytes())
assert results['status'] == 'passed' and results['completed'] == results['total'] == 6974
for item in [results['native'], results['managed'], *results['sources']]:
    assert digest(item['path']) == item['sha256'].lower()
assert digest('artifacts/scratch/f1140-pair/compiler.exe') == '4eed477b576fe87ca25183b20fc97bbc39065c00a31f9a76d3ba82842b66f136'
sys.path[:0] = ['scripts','artifacts/f6']
from evidence import *
base618 = Path('artifacts/scratch/f617-recipe')
for name in recipes:
    exec(compile(read(name),name,'exec'))
assert all(callable(fn) for fn in [bench1222, finish1222, post1222, observe1223, stats1223])
print('available', len(recipes), latest['commands'])
'@ | python -B -
```

재개할 때는 위 예시의 마지막 `print` 다음 줄에 해당 단계의 명령 한 줄을 넣는다. 두 단계는 각각 별도 프로세스에서 실행한다.
`artifacts/scratch/f617-recipe`의 `bench1222.json`과 `meter1223.json`에 구현이 있다.
기존 출력 폴더에 덮어쓰지 않는다. 성공 후에도 후속 검증에 쓰는 제품과 입력을 보호한다.
미완료·실패·변경된 출력은 보존하고, 검증이 끝난 생성물은 `scripts/ArtifactLifecycle.ps1`로 정리한다.
