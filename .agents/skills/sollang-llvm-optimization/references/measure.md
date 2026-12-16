# 실제 빌드 경로를 따라 LLVM 비교하기

저장소 루트에서 실행한다. 아래의 파일 변수는 이번 검증에서 생성한 경로를 사용한다. 기존 검증 결과의 해시를 먼저 확인하고, 같은 조건의 결과가 있으면 재사용한다.

## 1. 입력과 컴파일 단계를 맞춘다

- `--keep-temps`로 보존한 두 제품의 `.ll`을 사용한다. 두 원문을 비교한 뒤 같은 단계에서 최적화한 결과끼리 다시 비교한다. C#과 SLG가 각각 어떤 프로그램을 만들었는지 기록한다.
- Windows에서는 [WindowsLinker.cs](../../../../src/Sollang.Compiler/Tooling/WindowsLinker.cs)와 [WindowsLinkPolicy.cs](../../../../src/Sollang.Compiler/Shared/Policies/WindowsLinkPolicy.cs)에서 단일 모듈 여부, 전체 최적화 여부, 분할 수와 분할별 옵션을 확인한다. SLG의 [windows_linker.slg](../../../../selfhost/windows_linker.slg)와 생성된 정책도 대조한다. Linux와 브라우저는 실제 대상의 빌드 명령을 사용한다.
- LLVM 버전은 현재 제품이 사용한 도구로 확인한다. 빌드에서 지정한 대상 정보와 Clang이 채운 `target triple` 및 `target datalayout`을 구분한다. 링크 전 원문에 값이 없으면 최적화 단계에서 어떻게 결정되는지 먼저 확인한다.

## 2. 정적 변화와 최적화 원인을 찾는다

`$llvmBin`은 이번 빌드에서 사용한 LLVM의 `bin` 디렉터리다. `$before`와 `$after`는 같은 단계의 저장된 텍스트 IR 파일이다.

```powershell
& "$llvmBin/clang.exe" --version
python -B .agents/skills/sollang-llvm-optimization/scripts/compare_ir.py $before $after --llvm-bin $llvmBin
if ($LASTEXITCODE) { throw 'LLVM comparison failed' }
```

저장소에서 도구를 바꾸거나 LLVM 버전을 올렸다면 `python -B .agents/skills/sollang-llvm-optimization/scripts/test_compare_ir.py --llvm-bin $llvmBin`으로 실제 어셈블러와 분석기가 같은 입력을 어떻게 처리하는지 확인한다.

비교기는 두 모듈을 `llvm-as`로 검증하고 `llvm-bcanalyzer`로 함수 본문의 비트코드 레코드 수를 센다. 양수는 변경 후 증가, 음수는 감소다. 상수에 담긴 LLVM 문자열과 주석은 명령으로 세지 않는다. 도구는 ABI의 적합성이나 두 파일의 의미가 같은지 판단하지 않는다. C#과 SLG가 서로 다른 메모리 배치 정보를 명시하면 비교기는 차이를 알리고 중단한다. 실제 대상 ABI를 확인하고, 빌드 도구가 두 대상에 같은 배치를 적용한 단계에서 다시 비교한다. 함수별 차이는 [compare-selfhost-llvm-functions.ps1](../../../../scripts/compare-selfhost-llvm-functions.ps1)에 `-Baseline`과 `-Candidate`를 전달해 좁힌다.

[LLVM 최적화 보고서](https://releases.llvm.org/22.1.0/docs/Remarks.html)를 수집할 때 원래 명령과 입력을 고정한다. 검증용 디렉터리에 별도 출력 파일을 지정하고 해당 Clang 호출에만 아래 옵션을 더한다. 비용이 큰 단계와 관련된 패스만 선택한다.

```powershell
$remarkFlags = @(
    '-fsave-optimization-record'
    "-foptimization-record-file=$remarks"
    '-foptimization-record-passes=loop-vectorize|loop-idiom|slp-vectorizer|memcpyopt'
)
```

프로덕션 명령에서 출력 경로를 새 파일로 바꾸고 `@remarkFlags`를 전달한다. 분할별로 경로를 구분한다. `-emit-llvm` 단계에서 보존한 비트코드는 `llvm-dis`로 풀어 비교한다. 빌드 검증용 `llvm-as`만 거친 `.bc`와 최적화가 끝난 `.bc`는 용도가 다르다. 패스가 성공하거나 실패한 이유를 해당 함수의 실제 명령과 연결한다. 분할 뒤 다시 최적화하면 최종 코드에서도 해당 연산이 남는지 확인한다.

반복문에서는 다음 세 가지를 확인한다.

- LLVM 22.1.8의 `llvm-bcanalyzer`는 함수 블록의 [58번 레코드](https://github.com/llvm/llvm-project/blob/llvmorg-22.1.8/llvm/include/llvm/Bitcode/LLVMBitCodes.h#L677)를 `UnknownCode58`로 표시한다. 비교기는 이를 `INST_FREEZE`로 센다. 다른 미확인 코드가 나오면 비교를 중단하고 사용한 버전의 정의를 확인한다.
- [LLVM의 freeze 명세](https://releases.llvm.org/22.1.0/docs/LangRef.html#freeze-instruction)에 따르면 구조체에 적용한 `freeze`는 각 필드에 작용한다. 같은 필드를 여러 번 사용할 때는 한 번 고정한 값을 공유한다. 같은 값에 `freeze`를 반복하면 `undef`나 `poison`에서 서로 다른 값이 나올 수 있다.
- 최종 실행 파일을 `llvm-objdump -d --no-show-raw-insn`으로 확인한다. 뒤로 가는 분기의 도착점부터 분기 명령까지 실제로 거치는 경로를 센다. 첫 저장 앞의 레지스터 이동도 포함한다. 여러 변경을 함께 시도할 때는 각 변경을 따로 적용한 경우도 같은 조건에서 측정한다.

## 3. 동작과 비용을 별도로 검증한다

- 출력·소유권 검사는 기존 [집중 검증기](../../../../scripts/verify-c385-preir-call-numeric.py)와 관련 계약을 재사용한다. 배열 확장에는 [배열 복사 계약](../../../../scripts/contracts/dynamic-array-storage-copy.json)을 쓴다. 새 규칙은 기존 불량과 현재 정상 출력을 모두 검사한다.
- 컴파일러 시간은 실제 명령의 프로세스 시작부터 종료까지, 생성한 프로그램은 별도 프로세스로 측정한다. LLVM 파일 최종 수정 시각은 기록이 끝난 시점의 근삿값이다. 의미 분석이나 링크만의 시간으로 해석하지 않는다.
- Windows에서는 [기존 검증 실행기](../../../../scripts/verification_execution.py)의 작업 개체에 속한 모든 프로세스가 끝난 뒤 사용자 시간과 커널 시간을 더한다. 이 합계에는 코드 생성, Clang, LLVM 분할, 링크 등 자식 프로세스의 CPU 시간이 이미 들어 있다. 단계별 분석에는 각 프로세스의 사용 시간을 쓰고, 관측하지 못한 부분과 전체의 차이도 기록한다. 동시에 실행된 프로세스들의 경과 시간을 합산하지 않는다.
- 입력별로 각 구현의 중앙값을 먼저 구한다. 같은 입력 묶음에서 중앙값의 합을 비교할 때 C# 대비 차이는 `(SLG / C# - 1) × 100`, 변경 전보다 줄어든 비율은 `(1 - 변경 후 / 변경 전) × 100`이다. 기준값이 0이면 절대 차이만 보고한다. 진단용으로 바꾼 입력이나 계측용 컴파일러로 잰 시간은 제품의 결과와 구분한다.
- [benchmark-compiler.ps1](../../../../scripts/benchmark-compiler.ps1)은 지정한 컴파일러의 빌드 시간과 캐시 효과를 조사할 때 쓴다. 첫 실행의 출력 디렉터리와 캐시가 비어 있었는지 확인한다. 프로그램 실행 결과와 성능은 별도로 검증한다. [LLVM 생성 단계의 성능 비교 스크립트](../../../../scripts/compare-selfhost-compiler-emission-profiles.ps1)는 입력 형식에 맞는 프로필과 사전에 정한 기준이 있을 때 사용한다.
- 변경 전후의 입력·빌드·도구 해시, 옵션, 표본별 시간과 변동 범위, 실행 결과, 남은 한계를 기존 증거 파일에 기록한다. 검증에 쓴 전용 산출물은 소비자가 모두 끝난 뒤 저장소 수명 정책에 따라 정리한다.

## 4. 프로필 기반 최적화의 효과를 확인한다

1. 같은 소스에서 일반 빌드와 학습용 빌드를 만든다. [Clang의 프로필 기반 최적화 지침](https://releases.llvm.org/22.1.0/tools/clang/docs/UsersManual.html#profile-guided-optimization)에 따라 학습할 때만 `-fprofile-generate`를 사용한다. 여러 스레드가 함께 실행하는 경로는 `-fprofile-update=atomic`으로 카운터를 갱신한다. 프로세스별로 파일을 나누려면 `LLVM_PROFILE_FILE`에 `%p`를 넣는다.
2. 실제로 자주 쓰는 입력으로 학습한다. 입력마다 종료 코드와 진단, 생성한 LLVM 코드, 프로그램 출력을 일반 빌드와 대조한다. 부모와 자식의 기록이 모두 있는지 확인하고 `llvm-profdata merge`와 `llvm-profdata show`로 병합 결과를 검사한다. 빈 파일, 누락된 프로세스, 카운터 부족이나 함수 불일치 경고가 있으면 원인을 먼저 고친다.
3. Windows에서 `ExitProcess`로 직접 끝나는 경로는 종료 전에 프로필이 저장되는지 확인한다. 필요하면 학습용 프로그램에서만 [프로필 저장 함수](https://releases.llvm.org/22.1.0/tools/clang/docs/SourceBasedCodeCoverage.html#using-the-profiling-runtime-without-static-initializers)를 호출하고 반환값을 확인한다. LLVM 생성기에는 함수 선언과 호출을 담은 문자열도 있으므로 실제 명령과 문자열을 구분한다.
4. 원래 입력에 `-fprofile-use`를 적용해 평가용 빌드를 만든다. 일반 빌드와 같은 진입점, 대상, 최적화 수준, 분할 방식과 링크 옵션을 유지한다. 학습용 코드와 프로필 저장 경로가 남지 않았는지 확인한다.
5. 학습에 쓰지 않은 입력으로 두 빌드를 번갈아 실행한다. 공유한 표준 라이브러리와 중복되는 소스를 명시한다. 계측 비용은 따로 기록한다. 특정 단계에서만 빨라졌거나 입력에 따라 결과가 엇갈리면 전체 빌드의 기본 설정은 유지하고, 가장 차이가 큰 경로를 다시 측정한다.
