# Sollang 산출물 정리 결과

확인 시각: 2026-11-16T17:06:55.479737+00:00

## 현재 결과

| 항목 | 확인 결과 |
| --- | --- |
| 요청한 큰 디렉터리 | artifacts/scratch/resume-20261006-owner-continuation22 없음 — 2026-11-16 08:50:19 +09:00 재확인. 이번 삭제 요청에서 실제 삭제·이동한 파일은 0개. must_delete 최상위 항목 0개 |
| 이전 이동 경로 | must_delete/o22 없음 |
| 결과 참고용 보관본 | reference.zip 2,006,302,509바이트 보존 |
| 직접 삭제한 파일 누적 | 40,657개 |
| 직접 삭제한 디렉터리 누적 | 4,241개 |
| 삭제한 파일의 논리적 크기 합계 | 154,898,410,407바이트, 약 154.90GB |

위 누적은 실제 실행 결과로 확인한 삭제만 포함한다. 이전에 must_delete/o22로 옮긴 약 269.38GB와 이후 외부에서 사라진 용량은 포함하지 않는다. 파일의 논리적 크기 합계와 실제 디스크 여유 공간은 구분한다.

## 최근 완료한 정리

제네릭 치환5쌍을 C#·SLG 양쪽에서 원래120초·O1·jobs1 조건으로 확인한 뒤, 생성 파일86개·캐시 디렉터리2개·논리적 크기233,772,898바이트를 삭제했다. 원본·기대값·실행 기록과 처음의 비용 발생 전 차단 기록은 보존한다. [정리 근거](../artifacts/verification/current/final-BE257/type-canonical-phase/substitution-original120-cleanup-summary.json)

열거형 반환값 대조3개를 C#·SLG 양쪽에서 원래 `-O1` 조건으로 확인한 뒤, 생성 파일169개·캐시 디렉터리6개·논리적 크기798,055,730바이트를 삭제했다. 입력 안정성과 프로세스 종료, 삭제 대상의 부재를 확인했다. 원본·기대값·검증 기록과 이전 실패 기록은 보존한다. [정리 근거](../artifacts/verification/current/final-BE257/type-canonical-phase/enum-returned-O1-cleanup-summary.json)

값 제네릭 원래 f06 C#4개·Native4개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f06-cleanup-summary.json)

분기·트레이트·범위 원래 f05 C#29개·Native29개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f05-cleanup-summary.json)

사용자 블록 결과 원래 f04 C#18개·Native18개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f04-cleanup-summary.json)

기본 설정 원래 f03 C#76개·Native76개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f03-cleanup-summary.json)

배열·값 배치·소유권 원래 f02 C#140개·Native140개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f02-cleanup-summary.json)

연속 실행 f01의 C#49개·Native49개도 정리 후 읽기 검증을 마쳤다. 모든 삭제 대상의 부재를 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f01-cleanup-summary.json)

완료한 f00의48개도 정리 후 읽기 검증을 마쳤다. 삭제 대상196개 파일·28개 디렉터리가 모두 사라졌다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/f00-cleanup-summary.json)

완료한 p05~p08의88개도 정리 후 읽기 검증을 마쳤다. 삭제 대상484개 파일·64개 디렉터리가 모두 사라졌다. p08은 거부 사례만 있어 삭제할 생성 파일이 없었다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/p05-p08-cleanup-summary.json)

연속 실행에서 완료한 p03·p04의100개도 기존 도구로 정리했고, 모든 대상의 부재와 정리 후100개 읽기 검증을 확인했다. 실행 중인 다른 묶음은 정리하지 않았다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/p03-p04-cleanup-summary.json)

세 번째 묶음56개도 기존 도구로 정리했다. 대상280개 파일·40개 디렉터리의 부재와 정리 후 원래56개 읽기 검증을 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/p02-cleanup-summary.json)

원래 전체 대조 두 번째 묶음48개도 기존 수명주기 도구로 정리했고, 대상336개 파일·48개 디렉터리의 부재와 정리 후 원래48개 읽기 검증을 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/p01-cleanup-summary.json)

원래 전체 대조 첫 묶음132개가 입력 안정성과 프로세스 종료를 확인한 뒤 기존 수명주기 도구로 정리됐다. 대상476개 파일과68개 디렉터리가 모두 사라졌고, 정리 후 원래 실행 기록132개를 기존 읽기 검증기로 다시 확인했다. [정리 및 보존 근거](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/canonical/p00-cleanup-summary.json)

2026-11-16 17:05 KST: L: 공간 부족을 해소하기 위해 기존 Sollang LLVM 파일 5개에 NTFS 압축을 적용했다. 424,524,217바이트의 파일 내용은 모두 압축 전후 SHA-256이 같고 경로도 유지했다. 실패·진단 기록을 삭제하거나 이동하지 않았다. 관측한 디스크 여유 공간은 33,968,128바이트에서 312,401,920바이트로 바뀌었다. 위 삭제 누적에는 포함하지 않는다. [파일별 압축·해시 확인 결과](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/l-volume-llvm-preservation-compression.json)

현재 Native 캐시 검사에서 생성 파일 32개·디렉터리 2개를 기존 수명주기 도구로 삭제하고 대상 경로가 모두 사라졌음을 확인했다. 별도 `.l2.ll.semantic` 파일 33,346,936바이트는 예상한 링크 실패 때 보존한 중간 파일로 분류했다. 실패 단계 보존 진단문·생성 시각·캐시 형식의 체크섬을 확인했으며, 기존 검사도 이 파일을 정상 게시된 캐시의 근거로 읽지 못하게 한다. 삭제하지 않고 진단용으로 보존한다. [이번 캐시 검사 정리 결과](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/semantic-original-cache-native5-cleanup-summary.json), [실패 중간 파일 분류 결과](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/semantic-cache-failed-link-sidecar-classification.json)

| 완료한 검증 | 삭제 파일 | 삭제 디렉터리 | 논리적 크기 |
| --- | ---: | ---: | ---: |
| 값 제네릭 원래 f06 C#4개·Native4개 | 56 | 8 | 167,271,069바이트 |
| 분기·트레이트·범위 원래 f05 C#29개·Native29개 | 312 | 40 | 842,562,410바이트 |
| 사용자 블록 결과 원래 f04 C#18개·Native18개 | 252 | 36 | 753,572,447바이트 |
| 기본 설정 원래 f03 C#76개·Native76개 | 792 | 112 | 2,343,427,124바이트 |
| 배열·값 배치·소유권 원래 f02 C#140개·Native140개 | 1092 | 156 | 3,268,374,977바이트 |
| 연속 실행 f01의 C#49개·Native49개 | 478 | 66 | 1,402,511,822바이트 |
| 연속 실행 f00의 C#24개·Native24개 | 196 | 28 | 585,439,525바이트 |
| 연속 실행 p05~p08의 C#44개·Native44개 | 484 | 64 | 1,346,110,717바이트 |
| 연속 실행 p03·p04의 C#50개·Native50개 | 350 | 50 | 1,047,702,309바이트 |
| 원래 전체 대조 세 번째 묶음 C#28개·Native28개 | 280 | 40 | 860,523,325바이트 |
| 원래 전체 대조 두 번째 묶음 C#24개·Native24개 | 336 | 48 | 1,003,669,949바이트 |
| 원래 전체 대조 첫 묶음 C#66개·Native66개 | 476 | 68 | 1,422,045,062바이트 |
| 현재 Native 소유권 양성7개 원래 실행·LLVM 검사 | 63 | 1 | 237,199,388바이트 |
| 현재 Native 캐시 복원·제네릭·링크 실패 보존5개 검사 | 32 | 2 | 244,876,783바이트 |
| enum 표준 라이브러리 입력·LLVM 실행·소비 여부 경계 검사 | 35 | 3 | 340,885,346바이트 |
| 고정 runtime 정책·정의 출력·취소 완료 통지 검사 | 68 | 6 | 169,702,725바이트 |
| Windows 파일 버퍼의 원래8개 동작·소유 파일 검사 | 16 | 2 | 43,141,337바이트 |
| 파일 읽기·협력 취소·실패·호환 API의 원래4개 검사 | 56 | 8 | 168,621,063바이트 |
| 동결 캐시 API의 원래4개 C#·SLG 검사 | 64 | 8 | 869,322,299바이트 |
| 재귀 타입·배치 제어의 원래7개 C#·SLG 검사 | 28 | 4 | 83,643,066바이트 |
| 생성자·trait 선언의 원래13개 C#·SLG 검사 | 70 | 10 | 209,158,998바이트 |
| 고유 블록 메서드의 원래4개 C#·SLG 검사 | 14 | 2 | 41,883,155바이트 |
| 읽기 전용 참조의 원래7개 C#·SLG 검사 | 42 | 6 | 126,153,999바이트 |
| Task·await·취소의 원래9개 C#·SLG 검사 | 84 | 12 | 251,650,695바이트 |
| S003·숫자 문맥의 원래38개 C#·SLG 검사 | 504 | 72 | 1,505,250,659바이트 |
| dictionary·main 전용 파일 래퍼의 원래16개 C#·SLG 검사 | 140 | 20 | 453,027,573바이트 |
| enum·변경 가능 변수 경고·병렬 진단의 C#·SLG 검사 | 70 | 10 | 209,007,111바이트 |
| 타입 표시·내장 정책·블록 값 정책의 C#·SLG 검사 | 113 | 16 | 375,849,983바이트 |
| 개별 정책·정적 배열·읽기 전용의 C# 선행10개 검사 | 60 | 10 | 83,909,854바이트 |
| 개별 정책·정적 배열의 SLG 대조와 병렬 입력 C#·SLG 검사 | 125 | 16 | 469,382,472바이트 |
| 원래 참조 파일을 보존한 정적 배열 충돌 C#·SLG 검사 | 36 | 2 | 164,449,103바이트 |
| enum 어댑터·문자 진단·CLI·내부 프로그램 통과 검사 | 104 | 12 | 288,842,186바이트 |
| Int 딕셔너리 크기·실행·원본39 검사 | 225 | 18 | 857,156,398바이트 |
| BitSet 준비 API·실제 Windows 링크 검사 | 44 | 3 | 207,015,227바이트 |
| BitSet 관련 딕셔너리·배열 경계31개 | 52 | 4 | 83,907,227바이트 |
| BitSet 저장 크기·산술36개·합성 타입 등록16개 | 64 | 6 | 168,662,931바이트 |
| BitSet C# 등록·타입 해시 계약13개 | 13 | 0 | 209,282바이트 |
| 실제 반환 피연산자 C#8개·Native8개 | 56 | 8 | 167,592,757바이트 |
| dyn 정상·할당 실패 검증 | 54 | 6 | 101,688,093바이트 |
| 소유권 저장 타입의 원래 C#4개·Native4개 | 86 | 8 | 308,038,349바이트 |
| 현재 전체 stdlib 소스 사전 검사 | 6 | 1 | 208,548,794바이트 |
| C# 대조와 전체 의미 사전 검사 | 32 | 4 | 32,403,280바이트 |
| 현재 Native 인덱스·반환 분기 | 88 | 11 | 371,572,609바이트 |
| 현재 원래14개 C#·Native 검사 | 245 | 14 | 1,211,720,104바이트 |
| 현재 컴파일러 집중 대조 CLI·소스 API | 6,465 | 721 | 19,885,341,016바이트 |

모두 입력 안정성과 프로세스 종료를 확인한 뒤 기존 ArtifactLifecycle로 처리했다. 원본, 기대값, 결과 JSON, 진단, 원시 출력과 해시 기록은 보존했다.

## 보존 중인 대상

- BitSet 준비 프로그램의 Native 원본 LLVM과 C#·SLG 링커가 실제로 생성한 kernel32.def2개는 정식 내용 검사의 입력으로 보존한다.

- BitSet 최대 크기의 Native LLVM은 실제 내용 검사에 사용하므로 보존한다. 수집 검사의 첫 종료 시간 초과 기록과 C#·Native 실행 제품도 원인 확인을 위해 보존한다.

- dyn 할당 실패 검사의 Native 원본 LLVM2개는 실제 실패 주입 기록과 정식 단계가 입력으로 사용하므로 원래 경로에 보존한다.
- 레지스트리 본문 그래프 관측기의 실행 제품은 정식 소유권 단계에서 사용하므로 보존한다. 관측이 끝난 C# 보조 프로그램 생성물13개·414,440바이트는 삭제했다.
- 저장 공간 배치 검증의 LLVM9개는 원래 생성 경로에, C# 공통 LLVM6개는 검증용 보존 경로에 유지한다. 실제 검사와 최종 타입 단계의 입력이다.
- 읽기 전용 부모 소유자 검사의 원래 경로 LLVM2개와 의도적으로 잘못된 해제를 추가한 LLVM 통제1개는 정식 단계 검증의 입력으로 보존한다.
- 현재 Native BE257 제품: 원래14개, 남은 소스 검증과 최종 Stage 검증에서 사용한다.
- 숫자 문맥 보조 검사의 하위 결과: 기존 수명 관리 계획이 별도 소유자로 보호하므로 원본·검증 기록과 함께 보존한다. 삭제 거부에 해당하지 않는다.
- 비동기 위치 메타정보 관찰 프로그램: 54개 검사와 타입 단계의 최종 승인에서 사용하므로 보존한다.
- 현재 열거형 소스 관찰 프로그램: 소스 실행 기록과 타입 단계의 최종 승인 검사가 참조하므로 보존한다. [검증 기록](../artifacts/verification/current/final-BE257/type-enum-subject-current/qualification.json)에 경로와 해시를 기록했다.
- 집중17개 중 W01 LLVM: 현재 Native 빌드의 입력 기록이 참조하므로 보존한다.
- 직접 필드와 소켓 검사의 하위 결과 소유자가 보호하는 생성물: 상위 결과만으로 하위 생성물의 삭제를 승인하지 않는다.
- 실패, 취소, 관측 자료와 세 개의 명시된 재사용 컴파일러 디렉터리.
- 큰 디렉터리의 결과 참고용 ZIP과 원본 경로 매핑, 보존 목록, 검증 기록.
- 현재 파싱 검사의 원본 입력은 [scripts/probes/parsing-admission](../scripts/probes/parsing-admission)에 모았다. 원본 바이트와 두 파일의 검사 순서를 유지하고, 실행 경로와 진단의 경로 표기만 갱신했다. 보관본은 그대로 보존한다.

이 보호는 실제 삭제 거부가 아니므로 해당 파일을 must_delete로 옮기지 않았다. 직접 삭제가 실제로 제한되고 이동이 허용된 확정 대상은 프로젝트 최상위의 단일 must_delete 아래에 모으는 전역 지침을 유지한다.

## 근거와 참고 자료

- [BitSet 준비 API·Windows 링크 생성물 정리 결과](../artifacts/verification/current/final-BE257/llvm-bitset-expanded-current/preparation-linker-cleanup-summary.json)

- [BitSet 관련 경계31개 생성물 정리 결과](../artifacts/verification/current/final-BE257/llvm-bitset-expanded-current/related31-cleanup-summary.json)

- [BitSet 저장 크기·산술·등록 검사 생성물 정리 결과](../artifacts/verification/current/final-BE257/llvm-bitset-expanded-current/focused-registration-cleanup-summary.json)

- [BitSet C# 계약13개 보조 생성물 정리 결과](../artifacts/verification/current/final-BE257/llvm-bitset-expanded-current/managed13-cleanup-summary.json)

- [실제 반환 피연산자16개 실행 생성물 정리 결과](../artifacts/verification/current/final-BE257/ownership-return-edge-current/runtime16-cleanup-summary.json)

- [dyn 정상·할당 실패 생성물 정리 결과](../artifacts/verification/current/final-BE257/ownership-dyn-current/normal-fault-cleanup-summary.json)

- [소유권 저장 타입의 원래8개 실행 생성물 정리 결과](../artifacts/verification/current/final-BE257/ownership-storage-identity-current/runtime8-cleanup-summary.json)

- [레지스트리 본문 C# 관측 생성물 정리 결과](../artifacts/verification/current/final-BE257/ownership-registry-current/managed-cleanup-summary.json)

- [읽기 전용 부모 소유자 LLVM2개 생성물 정리 결과](../artifacts/verification/current/final-BE257/readonly-parent-current/llvm2-cleanup-summary.json)

- [부분 필드 이동 Native 원래13개 정리 결과](../artifacts/verification/current/final-BE257/partial-field-current/runtime13-cleanup-summary.json)

- [저장 공간 배치·기반·진단·캐시 검증 산출물 정리 결과](../artifacts/verification/current/final-BE257/type-placement-current/runtime-cleanup-summary.json)

- [복합 값·소유권 반환 원래 실행26개 정리 결과](../artifacts/verification/current/final-BE257/composite-ownership-current/runtime26-cleanup-summary.json)
- [dyn 서명·가져온 흐름 원래 실행26개 정리 결과](../artifacts/verification/current/final-BE257/type-dyn-current/runtime26-cleanup-summary.json)
- [네이티브 핸들 수명·이름 C#·Native 원래 실행10개 정리 결과](../artifacts/verification/current/final-BE257/type-affine-handle-current/runtime10-cleanup-summary.json)
- [Unit 값·Task C#·Native 원래 실행14개 정리 결과](../artifacts/verification/current/final-BE257/unit-abi-current/runtime14-cleanup-summary.json)
- [정적 배열 예약 C#·Native 실행2개 정리 결과](../artifacts/verification/current/final-BE257/type-registry-current/static2-cleanup-summary.json)
- [정책 카탈로그 공유 실행4개 정리 결과](../artifacts/verification/current/final-BE257/type-policy-catalog-current/runtime-storage4-cleanup-summary.json)
- [현재 정리 누적 원장](../scripts/contracts/active-goal-progress.json)
- [사전 리터럴 CLI 정리 실행 결과](../artifacts/verification/current/final-BE257/type-dictionary-cli/cleanup-summary.json)
- [관련 배열 CLI 정리 실행 결과](../artifacts/verification/current/final-BE257/type-related-cli13/cleanup-summary.json)
- [타입 정보 관찰 프로그램 정리 실행 결과](../artifacts/verification/current/final-BE257/type-source-metadata/cleanup-summary.json)
- [콜백 결과 타입 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/type-callback-runtime/cleanup-summary.json)
- [열거형 값·소스 실행 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/type-enum-subject-current/cleanup-summary.json)
- [캐시 복원·Task 타입 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/type-provider-cleanup-summary.json)
- [문자·정수 배열 수명 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/character-lifetime-current/cleanup-summary.json)
- [공통 라이브러리 Native16개 정리 결과](../artifacts/verification/current/final-BE257/library-abi-current/native16-cleanup-summary.json)
- [공통 라이브러리 C#16개 정리 결과](../artifacts/verification/current/final-BE257/library-abi-current/managed16-cleanup-summary.json)
- [제네릭 함수 메타정보2개 관찰 프로그램 정리 결과](../artifacts/verification/current/final-BE257/type-collection-generic-current/component2-cleanup-summary.json)
- [제네릭 원래 소스14개 생산자 정리 결과](../artifacts/verification/current/final-BE257/type-collection-generic-current/checked14-cleanup-summary.json)
- [컬렉션·제네릭 Native64개 정리 결과](../artifacts/verification/current/final-BE257/type-collection-generic-current/native64-cleanup-summary.json)
- [컬렉션·제네릭 C#64개 정리 결과](../artifacts/verification/current/final-BE257/type-collection-generic-current/managed64-cleanup-summary.json)
- [비동기 Native66개 완료 산출물 정리 결과](../artifacts/verification/current/final-BE257/type-async-source-current/native66-cleanup-summary.json)
- [C891 집중17개 완료 생산자와 생성 파일 정리 결과](../artifacts/verification/current/final-BE257/type-async-source-current/focused17-cleanup-summary.json)
- [비동기 위치 메타정보 관찰 프로그램 임시 파일 정리 결과](../artifacts/verification/current/final-BE257/type-async-source-current/metadata-temporary-cleanup-summary.json)
- [enum·trait·SourceText Native17개와 Result Native12개 정리 실행 결과](../artifacts/verification/current/final-BE257/type17-result12-native-cleanup-summary.json)
- [배열 소스111개·LLVM 실행75개·거부36개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-array-layout-current/source111-cleanup-summary.json)
- [비공개 서명 소스 캐시10개·재사용3개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-private-current/cache-cleanup-summary.json)
- [enum 생성자·trait 선언·SourceText C#17개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-enum-trait-source-text-current/managed-cleanup-summary.json)
- [비공개 타입·지연 블록·선언 진단 Native47개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-private-current/native-cleanup-summary.json)
- [비공개 타입·지연 블록·선언 진단 C#47개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-private-current/managed-cleanup-summary.json)
- [Result 전파·소유권 C#12개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-result-owner-current/managed-cleanup-summary.json)
- [배열 저장 크기 Native111개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-array-layout-current/native-cli-cleanup-summary.json)
- [제네릭 치환 Native12개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-substitution-current/native-cleanup-summary.json)
- [배열 저장 크기·제네릭 치환 C#123개 정리 실행 결과](../artifacts/verification/current/final-BE257/type-layout-provider-current/managed-cleanup-summary.json)
- [숫자 리터럴 범위·타입 추론 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/type-numeric-current/cleanup-summary.json)
- [배열 저장 영역·크기 추론 검사 정리 실행 결과](../artifacts/verification/current/final-BE257/type-contextual-array-current/cleanup-summary.json)
- [중첩 컬렉션 정리 실행 결과](../artifacts/verification/current/final-BE257/type-outer-storage/cleanup-summary.json)
- [함수 이름 대조 정리 실행 결과](../artifacts/verification/current/final-BE257/type-function-symbol/cleanup-summary.json)
- [최근 Native 정리 실행 결과](../artifacts/verification/current/source-remaining/named-indexed-current/c341-repair/returning-block-native-controls-cleanup-summary.json)
- [C#와 의미 검사 정리 실행 결과](../artifacts/verification/current/source-remaining/named-indexed-current/c341-repair/returning-block-managed-cleanup-summary.json)
- [stdlib 정리 실행 결과](../artifacts/verification/current/source-remaining/named-indexed-current/c341-repair/returning-block-stdlib-cleanup-summary.json)
- [큰 디렉터리 참고용 보관본](../artifacts/verification/archives/20261114-owner-continuation22/reference.zip)
- [보관 목록과 경로 검증](../artifacts/verification/archives/20261114-owner-continuation22/archive-state.json)
- [이전 상세 기록 보관본](../artifacts/verification/archives/20261115-cleanup-report/previous-results.md)

- [현재 Native 소유권7개 검사 정리 결과](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/semantic-original-storage-positive7-cleanup-summary.json)

현재 Native 코루틴13개 검사의 LLVM·실행 파일·계측 입력은 원래 기록 연결과 후속 소스 검증이 실제 내용을 읽어야 하므로 보존한다. 기존 정리 도구가 확인하는 보호 표식을 적용했으며, 실행 결과가 미검증이라는 뜻은 아니다. [보호 사유와 현재26개 검증 결과](../artifacts/verification/current/final-BE257/llvm-fixed-runtime-current/semantic-original-coroutine-matrices26-current-progress.json)

이 문서는 정리 결과만 모은다. 컴파일러 목표의 현재 진행 상태는 [검증 진행 보고](../artifacts/verification/current/goal-progress-report.md)에서 확인한다.


### 매개변수 이름 원래 범위 검증 후 정리

- 확인 시점: 2026-11-16T18:53:50.940009+00:00
- 현재 C#·Native CLI 14개와 SLG 소스 진단 7개 통과 후 입력 안정성과 프로세스 종료를 확인했습니다.
- 생성 파일 62개·디렉터리 9개·논리적 크기 293,977,362바이트를 정리했고 모든 대상의 부재를 확인했습니다.
- 누적: 파일 40,719개·디렉터리 4,250개·논리적 크기 155,192,387,769바이트. 프로젝트 전체 정리 완료를 뜻하지 않습니다.
- 원본 소스·기대값·입력 해시·결과 JSON·진단과 과거 실패 기록을 보존했습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/parameter-exact7/cleanup-summary.json


### box·Dictionary/Set 원래 범위 검증 후 정리

- 확인 시점: 2026-11-16T19:20:03.644209+00:00
- 정상 동작 24개·실제 할당 실패 22개와 실패 처리 검사 88개를 확인했습니다. C# 실패 준비의 원래 O0 조건과 원래1629 소스 해시도 확인했습니다.
- 생성 파일 223개·디렉터리 27개·논리적 크기 557,447,065바이트를 삭제했고 대상 부재와 정리 전후 같은 검증 결과를 확인했습니다.
- 후속 정식 승인에서 읽을 정확한 LLVM 입력 7개는 보존했습니다. 원본·기대값·진단·결과·실패 및 조건 수정 전 기록도 보존했습니다.
- 누적: 파일 40,942개·디렉터리 4,277개·논리적 크기 155,749,834,834바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/box-dictionary-paired/cleanup-summary.json


### 공유 Task 원래 범위 검증 후 정리

- 확인 시점: 2026-11-16T19:29:47.700989+00:00
- C#18개를 재사용하고 현재 Native18개를 실행했습니다. 원래 계약6개·사례 기재25개를 보존하며 각 컴파일러의 독립 프로그램18개로 묶었습니다. 정상18개·LLVM 생성 전 오류18개와 서식 검사 소스14개를 확인했습니다.
- 생성 파일 72개·디렉터리 9개·논리적 크기 304,576,061바이트를 삭제했고 모든 대상의 부재와 정리 후 같은 원래 범위의 통과를 확인했습니다.
- 원본 소스·기대값·입력 해시·결과·진단과 과거 실패 기록은 보존했습니다.
- 누적: 파일 41,014개·디렉터리 4,286개·논리적 크기 156,054,410,895바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/shared-task-original18/cleanup-summary.json


### 배열 교환·BitSet 원래 범위 검증 후 정리

- 확인 시점: 2026-11-16T19:39:44.489408+00:00
- C#·Native 런타임16개와 원래851 LLVM 관측2개(조건10개)를 확인했습니다. 원래 할당/해제7·1·0·0·0·0·0·0과 O1/jobs4, 별도 C# LLVM 생성의 O1/기본 작업 수를 보존했습니다.
- 생성 파일 150개·디렉터리 17개·논리적 크기 347,840,433바이트를 삭제했고 대상 부재와 정리 전후 같은 원래 검증 결과를 확인했습니다.
- 후속 정식 승인에 필요한 정확한851 LLVM2개와 원본·기대값·결과·진단·실패 기록을 보존했습니다.
- 누적: 파일 41,164개·디렉터리 4,303개·논리적 크기 156,402,251,328바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/collections-original8/cleanup-summary.json


### Deque·Heap 원래 전체 범위 검증 후 정리

- 확인 시점: 2026-11-16T20:08:04.779317+00:00
- 원래 계약7개와 원래 관측45개를 확인하고 과거 읽기 사례의 Native 대조1개를 별도로 추가했습니다. BitSet8개 관측을 재사용했습니다. 기존209의 오래된 기대값과 실패한 검사기 부모 기록은 통과로 올리지 않았습니다.
- 프로그램32개를 컴파일했고 일반 컴파일러·검사기를 새로 빌드하지 않았습니다. 원래5줄 읽기 소스는 정확한 해시의 별도 파일로 보존했습니다.
- 생성 파일 180개·디렉터리 22개·논리적 크기 627,215,742바이트를 삭제했고 대상 부재와 정리 전후 같은 전체 원래 검증 결과를 확인했습니다.
- 정식 승인용 정확한 LLVM6개, 원본·기대값·결과·진단·과거 실패 기록을 보존했습니다.
- 누적: 파일 41,344개·디렉터리 4,325개·논리적 크기 157,029,467,070바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/deque-original-scope/cleanup-summary.json


### enum payload의 원래 실행·타입 대응 검증 후 정리

- 확인 시점: 2026-11-16T20:23:04.874310+00:00
- 원래 계약3개의 전체 사례를 보존하고 현재 제품의 C#/Native 실행16개를 재검증해 재사용했습니다. 원본 관측 프로그램3115바이트를 그대로 실행해 타입 대응4단계를 확인했으며 MATCH 행을 포함한 전체 출력도 원래 출력과 일치했습니다.
- 기존 생산 소스195개의 순서를 보존하고 현재 빌드에 고정된 의존36개를 추가했습니다. 관측 프로그램만1회 컴파일했고 일반 컴파일러는 새로 빌드하지 않았습니다.
- 생성 파일 5개·디렉터리 1개·논리적 크기 86,457,103바이트를 삭제했습니다. 원본·기대값·로그·결과·과거 실패는 보존하고 정리 후 같은 원래20개 검증 근거를 확인했습니다.
- 누적: 파일 41,349개·디렉터리 4,326개·논리적 크기 157,115,924,173바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/borrowed-enum-original/cleanup-summary.json


### tap 소유권 이전과 후속 분기 검증 후 정리

- 확인 시점: 2026-11-16T20:38:24.442326+00:00
- 원래22개 사례를 C#/Native에서 각각 확인하고 후속 분기6개도 각각 확인했습니다. 원래 O1/jobs4와 후속 O1/기본 작업 수의 두 조건을 구분해56개 관측을 보존했습니다. tap 진입점·함수의 할당1회/해제1회 검사4개와 LLVM 생성 전 거부4개를 유지했습니다.
- 원래 Native 빌드49와 실제 실행51의 참조를 구분해 확인했습니다. 기존794 실패와 원본829의 LLVM 검증은 통과로 올리지 않았습니다. 포맷 검사기 지정 누락은 사례 실행 전에 차단됐고 실패 기록을 보존했습니다.
- 관측 프로그램과 일반 프로그램56개를 컴파일했고 일반 컴파일러를 새로 빌드하지 않았습니다. 원본2920 프로그램·기대값은 그대로이며 생산 소스 의존3개만 현재 빌드 해시로 확인했습니다.
- 성공·입력 안정성·프로세스 종료가 확인된 생성 파일 421개·디렉터리 52개·논리적 크기 1,354,533,320바이트를 삭제했습니다. 원본·기대값·로그·결과·과거 실패를 보존하고 정리 후 같은56개 검증 근거를 재확인했습니다.
- 누적: 파일 41,770개·디렉터리 4,378개·논리적 크기 158,470,457,493바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/tap-original22/cleanup-summary.json


### junction 입출력의 원래 전체 범위 검증 후 정리

- 확인 시점: 2026-11-16T20:52:47.699206+00:00
- 원래 계약4개의 사례104개씩을 전체 사례 내용과 소스·컴파일 조건으로 대조해35개씩의 실행으로 묶었습니다. 원래 계약은 보존하고208개 조건을 현재70개 관측에 연결했습니다. 같은 조건의 Native2개를 재사용해 새 프로그램 컴파일은68회입니다.
- 경고·오류 문구와 출력, LLVM 생성 전 거부10개, 할당1회/해제1회 검사4개, 포맷 입력16개를 유지했습니다. 현재 공유 정책 생성물을 읽기 전용으로 검사하고 실제 C#/Native 빌드의 소비 해시를 확인했습니다. 일반 컴파일러는 새로 빌드하지 않았습니다.
- 원본829의 LLVM 검증, 소스·캡처 전송 가능성, 복합 오류의 진단 우선순위는 이번 단위의 완료로 올리지 않았습니다.
- 성공·입력 안정성·프로세스 종료가 확인된 생성 파일 412개·디렉터리 58개·논리적 크기 1,190,392,486바이트를 삭제했습니다. 원본·기대값·로그·결과·과거 실패를 보존하고 정리 후 같은70개 검증 근거를 재확인했습니다.
- 누적: 파일 42,182개·디렉터리 4,436개·논리적 크기 159,660,849,979바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/junction-original35/cleanup-summary.json


### 호출·공유값 생성의 원래 실행46개 하위 범위 검증 후 정리

- 확인 시점: 2026-11-16T21:10:34.918640+00:00
- 원래23개씩의 프로그램 소스·출력·진단과 LLVM 조립·직접 호출 경로를 확인했습니다. 같은 O1/jobs4 조건의 Heap·Deque6개를 재사용했습니다. 원래1629의 공백이 다른 현재 예제를 덮어쓰지 않고 원본 해시의 별도 사본을 검사했습니다.
- 1629 중간 LLVM을 후속 검사 전에 정리한 실행 계획 오류를 확인해 해당1개만 양쪽에서 다시 생성하고 plan-only로 보존했습니다. 실제 새 컴파일은42회이며 보완2회를 포함합니다. 정리 후 같은46개 검증 근거를 확인했습니다.
- 타입 대응42개, 캐시·등록 및 투명 래퍼·용량·제네릭 선언의 원래 관측 조건이 남아 있습니다. 전체 표현식 요구사항 완료량22/24와 정식 승인0/1은 올리지 않았습니다.
- 생성 파일 338개·디렉터리 6개·논리적 크기 888,181,622바이트를 삭제했습니다. 원본·기대값·로그·결과·과거 실패를 보존했습니다. 후속 재검증용 정확한1629 LLVM2개와 이전 Heap·Deque LLVM6개를 유지했습니다.
- 누적: 파일 42,520개·디렉터리 4,442개·논리적 크기 160,549,031,601바이트. 전체 정리 완료를 뜻하지 않습니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/c385-original-scope/runtime46-cleanup-summary.json


### 호출·공유값 생성 캐시6 검증 후 정리

- 확인 시점: 2026-11-16T21:32:02.147735+00:00
- 원래3개 프로그램의 첫 실행·재실행6개 통과. 원래 캐시 수치·출력, 입력 안정성,12개 프로세스 종료를 확인했습니다.
- 생성 파일36개·디렉터리1개·102,995,482바이트를 삭제하고 모든 대상의 부재와 같은6개 근거를 재확인했습니다. 삭제 실패 없음.
- 원본·결과·해시·실행 로그·진단과 실패 기록은 보존했습니다.
- 누적: 파일42,556개·디렉터리4,443개·160,652,027,083바이트. 전체 정리 완료는 아닙니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/c385-original-scope/cache6-cleanup-summary.json


### 컬렉션·제네릭·용량 원래8개 검증 후 정리

- 확인 시점: 2026-11-16T21:38:20.522614+00:00
- 원래 타입 식별·제네릭 선언4개와 용량4개를 현재 C#·Native로 확인했습니다. 원본과 기대값, 각각의 최적화·병렬 옵션을 유지했습니다.
- 생성 파일56개·디렉터리8개·169,363,242바이트를 삭제했습니다. 모든 대상의 부재와 입력 안정성·실제 종료·8개 근거를 재확인했습니다. 삭제 실패 없음.
- 원본·기대값·결과·해시·진단·실행 로그와 과거 실패를 보존했습니다.
- 누적: 파일42,612개·디렉터리4,451개·160,821,390,325바이트. 전체 정리 완료는 아닙니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/c385-original-scope/controls-capacity8-cleanup-summary.json


### 래퍼의 원래 실행12개 및 호출·공유값 생성 요구사항 확인 후 정리

- 확인 시점: 2026-11-16T21:55:29.890782+00:00
- 기존 산술 실행2개를 재사용하고 미검증10개만 C#·Native로 실행했습니다. 원래 소스·출력·진단·180초/O1/jobs4와 LLVM 조립·직접 호출 검사를 유지했습니다.
- 생성 파일80개·디렉터리2개·209,775,327바이트를 삭제하고 모든 대상 부재를 확인했습니다. 삭제 실패 없음.
- 원래 IR6개 중4개는 현재와 완전 일치하며, 나머지2개는 별도로 검증된 재대입2줄·Arena 소유권6줄의 차이입니다. 원본·과거 IR·최초 완전 일치 검사 실패·실제 순차/병렬 출력·결과·해시·진단을 보존했습니다.
- 누적: 파일42,692개·디렉터리4,453개·161,031,165,652바이트. 전체 정리 완료는 아닙니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/c385-original-scope/transparent-original6/cleanup-summary.json


### 코루틴 원래 요구사항 전체 확인 후 정리

- 확인 시점: 2026-11-16T22:20:33.400178+00:00
- 원래 실행58개·소스 내부3개·승인 세션 시작9개·소스 식별5개·추가 C#3개/Native1개·메모리9개를 확인했습니다. 정리 후 같은 근거를 재검증했습니다.
- 생성 파일234개·디렉터리31개·803,618,977바이트를 삭제했습니다. 삭제 실패 없음. 모든 대상의 부재를 확인했습니다.
- 후속 정식 단계 검증에 필요한 정확한 입력13개만 별도 보존 목록으로 보호했습니다. 원본·기대값·로그·결과·해시·진단과 이전 실패를 보존했습니다.
- 누적: 파일42,926개·디렉터리4,484개·161,834,784,629바이트. 전체 정리 완료는 아닙니다.
- 구조화 근거: artifacts/verification/current/final-BE257/expression-canonical-phase/cooperative-original/cleanup-summary.json


### Boolean when 원래 입력 검증 완료 생성물 정리

- 관측 시점: 2026-11-16T23:05:59.321125+00:00
- 현재 C#/Native에서 원래 입력과9줄 출력, O1 및 jobs 인수 생략, 원래120초 제한을 유지해 검증했습니다. 일반 컴파일러 재빌드는 없었습니다.
- 검증 완료 생성 파일 16개·디렉터리 2개·논리적 크기 42002030바이트를 정책 도구로 삭제했습니다. 삭제 실패나 삭제 예정 이동은 없습니다.
- 원본·기대값·실패 시도·원래 명령 기록·실행 로그·검증 결과를 보존하고 같은 검증 근거를 정리 후 다시 확인했습니다.
- 누적: 파일 42942개·디렉터리 4486개·161876786659바이트. 전체 정리 완료를 의미하지 않습니다.
- 근거: artifacts/verification/current/final-BE257/control-canonical-phase/boolean-original/cleanup-summary.json


### Unit 반환 원래 전체 범위 검증 완료 생성물 정리

- 관측 시점: 2026-11-16T23:43:37.715978+00:00
- 프로그램·실행 조건 조합14개를 각 컴파일러에서 확인해 실행28건과 LLVM 함수 관측13건, 공유 분기 구현1개·호출부3개를 검증했습니다. 일반 컴파일러 재빌드는 없었습니다.
- 검증 완료 생성 파일 219개·디렉터리 28개·논리적 크기 586766219바이트를 정책 도구로 삭제했습니다. 삭제 실패와 삭제 예정 이동은 없습니다.
- 정식 단계 검사에 필요한 LLVM5개는 보존했습니다. 원본·기대값·실패 시도·명령·실행 로그·검증 결과를 보존하고 같은 전체 범위 검사와 LLVM 관측을 정리 후 다시 통과했습니다.
- 누적: 파일 43161개·디렉터리 4514개·162463552878바이트. 전체 정리 완료를 의미하지 않습니다.
- 근거: artifacts/verification/current/final-BE257/control-canonical-phase/unit-return-original/cleanup-summary.json


### SourceText 원래 전체 범위 검증 완료 생성물 정리

- 관측 시점: 2026-11-16T23:58:44.131627+00:00
- 직접 실행8건·소스 SDK 실행4건과 공유 대조군4건, LLVM 표현9건을 확인했습니다. SDK의 과거 의존성 목록150개로 실패한 기록은 보존하고 검증된 현재 목록231개를 재사용했습니다. 원래 소스·기대값·런타임 소스 순서144개·O0/jobs4·180초 제한은 유지했습니다.
- 검증 완료 생성 파일 117개·디렉터리 9개·466875450바이트를 정책 도구로 삭제했습니다. 삭제 실패나 삭제 예정 이동은 없습니다.
- 정식 단계 검사에 필요한 LLVM9개와 원본·기대값·실패 시도·명령·로그·결과를 보존하고 같은 전체 범위를 정리 후 다시 검증했습니다.
- 누적: 파일 43278개·디렉터리 4523개·162930428328바이트. 전체 정리 완료를 의미하지 않습니다.
- 근거: artifacts/verification/current/final-BE257/control-canonical-phase/source-text-original/cleanup-summary.json


### 재바인딩 캡처의 과거 실패 집중 검증과 완료 생성물 정리

- 관측 시점: 2026-11-17T00:09:10.026695+00:00
- 원래24건 중 같은 입력·기대값·실행 조건으로 통과한4건을 재사용하고 빠진20건만 실행했습니다. 과거 정상 호출 인자14:15 실패와 원래 캡처 거부·스칼라 재할당 대조군을 확인했습니다. 정확한 사전 거부10건은 통과한 부정 검사입니다.
- 검증 완료 생성 파일 70개·디렉터리 10개·209187069바이트를 정책 도구로 삭제하고 같은 전체 범위를 다시 검증했습니다. 삭제 실패나 삭제 예정 이동은 없습니다. 원본·기대값·실패 이력·로그·결과는 보존했습니다.
- 누적: 파일 43348개·디렉터리 4533개·163139615397바이트. 전체 정리 완료를 의미하지 않습니다.
- 근거: artifacts/verification/current/final-BE257/control-canonical-phase/mutable-rebind-original/cleanup-summary.json


### 중단 호출 원래 전체 범위 검증과 완료 생성물 정리

- 관측 시점: 2026-11-17T00:28:10.728781+00:00
- IO 선택12건은 현재 통과 결과를 재사용했습니다. 원래9개는 O1·작업 수 옵션 생략·원래180초 제한과 정확한 진단·출력을 유지해 두 컴파일러에서18건 통과했습니다. 현재 CLI가 LLVM을 정리하므로 보존 옵션만 추가했고 첫 미검증 시도는 보존했습니다.
- Native249의 과거 검사식은 현재 함수 이름·Windows 힙 API·저장소 식별자 표현과 달랐습니다. 원본은 보존하고 프레임 저장/복원/해제와 정상·취소 소유권 조건을 현재 표현에 대응시켜 정상1개·원래 오류 변형7개를 통과했습니다. LLVM 검사는 실제 취소 실행을 뜻하지 않습니다.
- 검증 완료 생성 파일 142개·디렉터리 18개·378410413바이트를 정책 도구로 삭제하고 같은 전체 범위를 재검증했습니다. LLVM2개·원본·기대값·실패 이력·로그·결과를 보존했습니다. 삭제 실패나 삭제 예정 이동은 없습니다.
- 누적: 파일 43490개·디렉터리 4551개·163518025810바이트. 전체 정리 완료를 의미하지 않습니다.
- 근거: artifacts/verification/current/final-BE257/control-canonical-phase/suspension-original/cleanup-summary.json

2026-11-17: 열거형 공유의 누락된 성공 사례1개를 두 컴파일러에서 검증한 ownership-enum-positive1-current의 생성 파일14개·디렉터리2개·41,924,896바이트를 삭제했습니다. 원래42개 관측의 연결을 정리 후 다시 검증했습니다. 원본·기대값·로그·결과와 실패 이력은 보존했고 삭제 실패 및 must_delete 이동은 없습니다. 누적 정리: 파일43,504개·디렉터리4,553개·163,559,950,706바이트.


## 2026-11-17 Unicode 라이브러리 검증 정리

- 완료된 CSharp/SLG 원래 라이브러리 검사 각8개를 확인한 뒤 생성 파일26개·디렉터리1개·83,054,948바이트를 정책 실행기가 삭제했습니다.
- 정리 후 원래16개 결과와 세 LLVM 책임의 읽기 전용 검사가 통과했습니다. 원본·기대값·인터페이스·메타데이터 오류 자료·로그·결과·실패 기록은 보존했습니다.
- 이번 삭제 실패 및 삭제 대기 파일은0개입니다. 누적 정리는 파일43,530개·디렉터리4,554개·163,643,005,654바이트입니다.
- 근거: artifacts/verification/current/final-BE257/llvm-canonical-phase/unicode-cleanup-summary.json


## 2026-11-17 I/O 함수 ABI 집중 검사 산출물 정리

- 원래 I/O 검사28개(C#8·SLG Native8·실제 SLG 소스8·접근 제한 양쪽 각2)가 통과했습니다. 성공 사례3개의 오래된 출력 경로만 현재 scratch 경로로 수정했고 원본과 첫 실패를 보존했습니다.
- 완료·입력 안정성·프로세스 종료를 확인한 생성 파일174개·디렉터리17개·635,500,091바이트를 기존 정책 실행기로 삭제했습니다. 정리 후 원래28개 기록의 재검증도 통과했습니다.
- 자동 승인 검토가 별도 실행 출력3개(총12바이트)의 삭제를 정책으로 차단하여 must_delete/io-failure-abi-20261117로 이동하고 해시를 확인했습니다. 이동량은 확보 용량에 합산하지 않았습니다.
- 누적 삭제: 파일43,704개·디렉터리4,571개·164,278,505,745바이트. 원본·기대값·진단·로그·결과·해시·실패 기록은 보존했습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-io-failure-current/cleanup-summary.json


## 2026-11-17 배열 fold 집중 검사 산출물 정리

- 원래 배열 fold 범위의 C#4·SLG Native4를 확인하고, 현재 입력이 일치하는 실제 SLG 소스4개 결과를 재사용했습니다. 원래 LLVM 조립·링크·실행 조건까지 포함한16개 관문이 통과했습니다. 원본·기대값·컴파일러 소스 변경은 없습니다.
- 완료·입력 안정성·프로세스 종료를 확인한 생성 파일56개·디렉터리8개·167,238,492바이트를 기존 정책 실행기로 삭제했습니다. 정리 후 원래 범위의 기록 재검증도 통과했습니다.
- 이번 삭제 실패 및 삭제 대기 추가는0개입니다. 앞선 I/O 출력3개(12바이트)의 must_delete 이동 상태는 유지합니다.
- 누적 삭제: 파일43,760개·디렉터리4,579개·164,445,744,237바이트. 원본·기대값·진단·로그·결과·해시·실패 기록은 보존했습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-array-fold-current/cleanup-summary.json


## 2026-11-17 함수 이름·런타임 인자 공유 검사 산출물 정리

- 현재 입력의 공유68개(런타임52·라이브러리16), 별도 반환형 호출24개, 원래 공통 LLVM48/81의2개 기준과 필수 구문 제거 거부가 통과했습니다. 공유68개 중30개는 기존 결과를 재사용했습니다. 정상 비동기 팩터리17개·입력 없는 팩터리10개의 초기화 및 런타임 포인터 전달도 확인했습니다.
- 과거1468 검사 원본의 바이트가 현재와 달라 승인 기준 선택을 확인 중입니다. 원본1629는 Git에서 과거 해시와 일치하는 바이트를 복원해 보존했고, 현재 파일과 줄 끝·앞 들여쓰기 차이뿐임을 확인했습니다. 현재 실행 성공과 원래 소스 범위 승인을 구분하여 LLVM 요구사항39/81·연결38/81은 유지했습니다.
- 완료된 반환형·LLVM 보충 검사 생성물23파일·디렉터리2개·75,517,778바이트를 정책 실행기로 삭제했습니다. 정리 후 두 보충 검사의 기록 재검증도 통과했습니다. 원래 추가 오류 경로30개의 현재 근거 대조에 필요한 C#/Native19의 LLVM은 소비자 종료 전까지 보호합니다.
- 이번 삭제 실패·삭제 대기 추가는0개이며, 이전 must_delete3개(12바이트)는 유지합니다. 누적 삭제는43,783파일·4,581디렉터리·164,521,262,015바이트입니다. 원본·기대값·메타데이터·진단·로그·결과·해시·이전 실패 기록은 보존했습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-context-symbols-current/cleanup-summary.json


## 2026-11-17 과거 비동기 실패30개 검증 산출물 정리

- C#·Native 과거 실패 관련30/30 통과: 기존4개 재사용·26개 새 실행. 정상16개와 오류 주입14개를 구분했습니다.
- 검사기 변형32개·현재 단위 검사19개·실제 해제 누락/중복 변형2개 확인. 일반 컴파일러 재빌드와 기대값 변경은 없습니다.
- 완료 생성물212파일·24디렉터리·510,368,789바이트 삭제. 정리 후 원래 기대값·현재 입력·종료 기록과 삭제된 LLVM의 소유 결과/삭제 영수증 재확인 통과.
- 누적 삭제: 파일 43,995개·디렉터리 4,605개·165,031,630,804바이트. 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-context-symbols-current/fault30-qualification.json 및 fault30-cleanup-summary.json. 과거1468 원본 기준 미확인은 별도 유지하며, LLVM 요구사항 승인 수에는 합산하지 않았습니다.


## 2026-11-17 Unit 이름 읽기·읽기 전용 콘솔 산출물 정리

- 원래18개 범위 통과: 기존12개 재사용·누락6개만 새 실행. Task<Unit>2개·의미 분석4개·표준 라이브러리144개 근거도 별도로 재검증했습니다. 컴파일러 수정·일반 재빌드·원래 기대값 변경 없음.
- LLVM 요구사항39/81→41/81, 승인 근거38/81→40/81. 최종 LLVM 단계·동결 실행·Stage 승격 완료를 뜻하지 않습니다.
- 완료 생성물42파일·6디렉터리·125,554,383바이트 삭제. 정리 후 원래 범위 재검증 통과. 새 삭제 실패0, 기존 must_delete3개12바이트 유지.
- 누적 삭제: 파일44,037개·디렉터리4,611개·165,157,185,187바이트. 원본·기대값·진단·로그·해시·실패/취소 기록은 보존했습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-unit-readonly-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 정수 표시·보간 임시 저장 공간 산출물 정리

- 원래42개 범위(C#16·Native16·실제 SLG 소스10) 및 별도 원래780 래퍼의 LLVM 실행/관리형 기준 대조1개 통과. 원래 LLVM 원문 기대값은 변경하지 않았으며 동결 실행 승인에 합산하지 않았습니다.
- 기존 기록의 실행 조건이 일치하지 않아 해당 범위만 새로 검사했습니다. 일반 컴파일러/검사 실행 파일 재빌드 없음; 실제 SLG 소스용 한정 생산자1개만 빌드했습니다.
- 결과 판독기의 Windows 여러 줄 텍스트 줄바꿈 처리를 기존 실행기와 일치시켰습니다. 기존28개·새 회귀3개 통과. 잘못된 진단과 원시 바이트 출력 차이는 계속 거부하며, 이미 통과한 컴파일·프로그램 실행은 반복하지 않았습니다. 기존 소스8개 소비 경로 재검증도 통과했습니다.
- LLVM 요구사항41/81→43/81, 승인 근거40/81→42/81. 완료 생성물264파일·30디렉터리·895,667,917바이트 삭제 후 원래 범위 재검증 통과. 실패한 준비/판독 기록과 원본·기대값·로그·해시는 보존했습니다.
- 누적 삭제: 파일44,301개·디렉터리4,641개·166,052,853,104바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-interpolation-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 빈 소유 컬렉션·힙·할당 실패 산출물 정리

- 원래40개(정상30·할당 실패 주입10) 통과. 현재 조건이 같은 힙16개·박스2개를 재사용하고 누락22개만 실행했습니다. 관측기 변형40개·단위 검사19개와 필수 의미 분석4개·표준 라이브러리 소스144개 근거도 확인했습니다.
- LLVM 요구사항43/81→46/81, 승인 근거42/81→45/81. 컴파일러 수정·일반 재빌드·원래 소스/기대값 변경 없음.
- 완료 생성물146파일·18디렉터리·379,427,391바이트 삭제 후 원래 전체 범위 재검증 통과. 삭제된 오류 주입용 LLVM은 소유 결과와 삭제 영수증으로 확인했습니다. 원본·기대값·로그·해시·진단·실패/취소 기록은 보존했습니다.
- 누적 삭제: 파일44,447개·디렉터리4,659개·166,432,280,495바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-allocation-family-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 과거 UTF8·호출 순서 오류 집중 검사 산출물 정리

- 과거에 실패한 UTF8 경계·검사된 숫자 변환·호출 순서3개를 C#과 Native에서 각각 실행해6/6 통과했습니다. LLVM 명령 순서2개도 확인했습니다. 일반 컴파일러 재빌드·컴파일러 수정·원래 소스/기대값 변경 없음.
- 현재 메타정보 검사 소스가 새로 가져오는 unicode_identifier를 명시 의존 목록에 추가했습니다. 첫 누락 설정의 실패 기록은 보존했습니다.
- 성공 생성물42파일·6디렉터리·131,360,726바이트를 삭제하고 정리 후 같은6개 근거를 재검증했습니다. 소스·기대값·로그·해시·명령 순서 추출과 실패 기록은 보존했습니다.
- 누적 삭제: 파일44,489개·디렉터리4,665개·166,563,641,221바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 집중 실행6개 통과를 LLVM 요구사항 전체 승인으로 올리지 않았습니다. 기존 라이브러리·정책·await 관련 근거 연결이 남았습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-abi-order-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 원래 라이브러리 ABI 전체 범위 승인 및 정리

- 원래 라이브러리 프로그램24개와 공유 정책88개를 확인해 LLVM 요구사항46/81→47/81, 승인 근거45/81→46/81로 반영했습니다. 남은 미확인 요구사항34개.
- 기존 라이브러리16개·과거 오류6개와 현재 정책 검사를 재사용했습니다. 원래 정책1,132개 질의가 현재1,224개에 동일 호출로 모두 포함되고 보조 함수 본문도 같음을 확인했습니다. 기대값은 기존 현재 C# 생성기가 만든 값이며 과거 원문은 보존했습니다.
- 기존 문맥 검사와 원래 스칼라 검사 입력이 달라 대체하지 않았습니다. 원래 호출 스크립트로 양쪽 DLL에서12회씩 새로 확인했습니다. 원래 DLL 호출 총26회 통과. 일반 컴파일러 재빌드·컴파일러 수정 없음.
- 성공 생성물14파일·1디렉터리·41,553,216바이트 삭제 후 전체 범위 재검증 통과. 원본·기대값·로그·해시·실패 기록은 보존했습니다.
- 누적 삭제: 파일44,503개·디렉터리4,666개·166,605,194,437바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-abi-order-current/shared-abi-qualification.json 및 shared-abi-cleanup-summary.json


## 2026-11-17 공유 런타임 Windows 검사 중복 제거

- 스트림·마우스의 겹치는 검사와 작업 풀 검사를16개로 묶어 양쪽 제품32/32 통과했습니다. 기존20개 관측을 재사용하고 누락12개만 실행했습니다. 원래16개 소스·기대값·O1/jobs4 조건을 유지했습니다. 일반 컴파일러 재빌드·컴파일러 수정 없음.
- 요구사항 전체 승인으로 계산하지 않았습니다. 원래 공개 프로그램809/810의 Windows 컴파일과 보조 함수·수명 검사 등이 남았습니다. Windows 안정화·고정점·성능 확인 뒤 Linux로 진행하는 기존 순서를 유지했습니다.
- 새 산출물 두 묶음은 보조 함수 검사에서 쓸 LLVM을 포함하므로 보존했습니다. 해당 소비 검사가 끝난 뒤 기존 정책으로 정리합니다. 누적 삭제 수치에는 변동이 없습니다.
- 근거: artifacts/verification/current/final-BE257/llvm-shared-runtime-current/qualification.json 및 pending-artifact-consumers.json


## 2026-11-17 공개 스트림·수명 검사 완료 및 생성물 정리

- 기존 Windows32개를 재사용하고 원래 공개809/810의 양쪽 Windows 컴파일4개·실제 수명 검사12개를 추가해 관련48/48 통과했습니다. Result 전달·stop 처리 요구사항의 원래20개를 확인해 LLVM47/81→48/81, 승인 근거46/81→47/81로 반영했습니다.
- 방출된 Windows 공통 함수32개 본문이 같습니다. 의도적인 ABI 어댑터6개는 같다고 세지 않고 원문을 별도 보존했습니다. 현재196개 소스·빌드 근거를 확인했으며 컴파일러 수정·일반 재빌드·물리 입력·Linux 실행은 없습니다.
- 기존 수명 검사기에 플랫폼 선택을 추가했습니다. 기본 양쪽12개는 유지하고 명시 Windows6개를 허용했습니다. 누락/불필요 입력 거부를 포함한 단위7개와 실제 Windows12개가 통과했고 기존 수명 검사 본문은 바이트 단위로 같습니다. 로컬 도구 변경이며 Slogs 정책이나 모든 에이전트의 자동 준수 주장은 아닙니다.
- 소비 검사가 끝나 이전에 보호했던 출력까지5묶음136파일·16디렉터리·337,603,619바이트를 삭제했습니다. 원래 범위·관련48개·수명12개 근거는 삭제 기록을 통해 재검증했습니다. 소스·기대값·해시·결과·진단 본문과 실패 기록은 보존했습니다.
- 누적 삭제: 파일44,639개·디렉터리4,682개·166,942,798,056바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-shared-runtime-current/planned-stop-qualification.json, lifecycle-platform-selection-change.json 및 cleanup-summary.json


## 2026-11-17 박스 제어 영역·값 제네릭 반복 승인 및 정리

- 원래 박스4개·값 반복2개를 양쪽 제품에서 확인해12/12 통과했습니다. 원래 입력/실행 조건이 같은 기존 결과는 없어 필요한 사례만 새로 검사했습니다. 박스 할당·해제는 각 컴파일러에서2/6/9/6, 잘못된 해제0건입니다. 원래 소스·출력·최적화·작업 수를 유지했습니다.
- 현재196개 소스·빌드와 C#/SLG 분기·소유권·숫자 값 매개변수 대응을 확인해 LLVM 요구사항48/81→50/81, 승인 근거47/81→49/81로 반영했습니다. 미확인 요구사항31개. 컴파일러 수정·일반 재빌드·원래 기대값 변경 없음.
- 기존 할당 관측기와 C 보조 코드를 재사용했습니다. 정상 실행·LLVM 조립·직접 호출 완결성·실제 할당 감사까지 확인했습니다.
- 완료 생성물4묶음108파일·6디렉터리·254,488,470바이트 삭제 후 원래12개 전체 근거 재검증 통과. 소스·기대값·로그·해시·진단 및 실패 기록은 보존했습니다.
- 누적 삭제: 파일44,747개·디렉터리4,688개·167,197,286,526바이트. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외.
- 근거: artifacts/verification/current/final-BE257/llvm-box-repeat-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 배열 교환 검증 근거 재사용

- 현재 C#8개·Native8개·검사된 SLG 소스111개 기록 전체의 현재 입력·원래 출력·실행 단계·종료를 확인한 뒤 원래 배열 교환3개를 재사용했습니다. 원래 소스, 직접 O0/jobs1, SLG 소스 O0/jobs4 및 표준 라이브러리144개 순서를 유지했습니다.
- LLVM 요구사항50/81→51/81, 승인 근거49/81→50/81. 미확인 요구사항30개. 새 컴파일·프로그램 실행·컴파일러 재빌드·원래 기대값 변경 없음. 새 생성물과 삭제도 없으며 누적 삭제 수치는 유지합니다.
- 근거: artifacts/verification/current/final-BE257/llvm-array-exchange-current/qualification.json


## 2026-11-17 배열·사전 저장소 경계 집중 검증 및 정리

- 기존 검사기를 사용해 C#35개를 먼저 확인하고 C#/SLG 소스9개를 대조한 뒤 Native12개를 확인했습니다. 원래 사전 경계36개와 배열 관련11개, 합계47/47 통과. 원래 입력·기대값·O0/jobs1·180초 제한을 유지했고 컴파일러 소스 수정과 일반 재빌드는 없습니다.
- LLVM 요구사항51/81→52/81, 승인 근거50/81→51/81. 미확인 요구사항29개. 전체 Native layoutsFor API의 과거 시간 초과는 미검증으로 보존하며 이번 통과로 대체하지 않습니다.
- Native capacity14는134.140초 후 정상 종료했습니다. 원래180초 이내의 성공이며 지연 원인은 미해결입니다. 같은 전체 검사를 반복하지 않았습니다.
- 완료 생성물6묶음 66파일·6디렉터리·126,076,723바이트 삭제 후47개 전체 근거 재검증 통과. 원본·기대값·로그·해시·진단 보존. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외했습니다.
- 누적 삭제: 44,813파일·4,694디렉터리·167,323,363,249바이트.
- 근거: artifacts/verification/current/final-BE257/llvm-layout-boundary-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 병렬 인수 전달 집중 검증 및 정리

- 기존 C#33개·Native33개 기록 전체를 검증해 원래1199 양쪽 결과2개를 재사용하고, 누락 Windows7+7개만 실행했습니다. 원래 Windows16개와 Node·Wasm12개 합계28/28 통과. 원래 소스·기대값·출력·최적화·작업 수·180초 제한을 유지했습니다.
- Node·Wasm 검사는 Windows의 기존 Node 호스트로 실행했습니다. 실제 브라우저·Linux 최종 검증 완료를 뜻하지 않습니다. 원래 출력 기대 파일6개도 과거 해시와 일치합니다. C# 집중 검증 후 C#/SLG 소스8개를 대조했으며 컴파일러 소스 수정·전체 재빌드 없음.
- LLVM 요구사항52/81→53/81, 승인 근거51/81→52/81. 미확인 요구사항28개. 별도 쓰기 상태8개·검사기100개·호스트5개는 이번 승인에 포함하지 않습니다.
- 완료 생성물4묶음158파일·26디렉터리·544,602,075바이트 삭제 후28개 전체 근거 재검증 통과. 원본·기대값·로그·해시·진단 보존. 새 삭제 실패0, 기존 must_delete3개12바이트는 삭제량에서 제외했습니다.
- 누적 삭제: 44,971파일·4,720디렉터리·167,867,965,324바이트.
- 근거: artifacts/verification/current/final-BE257/llvm-parallel-launch-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 쓰기 성공 상태 검사·프로그램 공유 및 정리

- 원래 호스트 반환값1·2·-1·0에서 C#4개를 먼저 확인하고 C#/SLG 소스2개를 대조한 뒤 Native4개를 확인해8/8 통과했습니다. 각 컴파일러에서 프로그램을 한 번만 빌드해 네 상태에 공유했습니다. 원래 출력·프로그램 종료값0/0/0/1·jobs1·180초 제한 유지. 양쪽에서 방출한 쓰기 어댑터 본문도 같습니다.
- Windows의 기존 Node 호스트를 사용한 원래 Wasm 동작 검증이며 실제 브라우저·Linux 최종 검증 완료를 뜻하지 않습니다. 컴파일러 소스 수정·재빌드 없음.
- 최초 실행 준비에서 존재하지 않는 불필요한 입력 경로를 발견해 실제 실행기의 의존 파일로 바로잡았습니다. 프로그램 빌드 전 실패했으며 실패 기록은 보존했습니다. 컴파일러 오류와 구분합니다.
- LLVM 요구사항53/81→54/81, 승인 근거52/81→53/81. 미확인 요구사항27개.
- 완료 생성물2묶음10파일·2디렉터리·41,636,770바이트 삭제 후8개 전체 근거 재검증 통과. 원본·기대값·로그·해시·진단 보존. 새 삭제 실패0, 기존 must_delete3개12바이트 제외.
- 누적 삭제: 44,981파일·4,722디렉터리·167,909,602,094바이트.
- 근거: artifacts/verification/current/final-BE257/llvm-browser-write-current/qualification.json 및 cleanup-summary.json


## 2026-11-17 Windows 인수·환경 검사 및 종료 지연 보존

- 원래 Windows 초기화6개를 양쪽에서 확인했습니다. C#6개·Native4개가 통과했지만 Native low 입력은 출력0 후30초 내 자연 종료하지 않아 실패했습니다. 강제 종료 뒤 기록된 종료값1을 자연 종료 성공으로 인정하지 않았습니다. 제한·기대값을 바꾸지 않았고 같은 실패 사례를 반복하지 않았습니다.
- 아직 실행하지 않았던 partial1개만 기존 Native 프로그램으로 확인해 통과했습니다. 앞 실행과 합산한 실제 실행 시간50.078초 미만으로 원래180초 예산 안입니다. 초기화11/12 통과·종료 지연1개 미해결. 네 런타임 도우미의 양쪽 LLVM 명령 본문은 같으며, 이것이 지연 원인을 해결했다는 뜻은 아닙니다. 비교 기준 C#와 실패 Native 프로그램·모든 기록은 보호합니다.
- 독립적인 환경 조회는 기존 양쪽 비교 검사기로2/2 통과했습니다. 원래 소스·출력·공통 LLVM 기대값3개 규칙의 해시가 같으며, main·일반 함수의 진입점 고정 임시 공간 배치·늦은 고정 할당0개·LLVM 조립·직접 호출 완결성·실행을 확인했습니다. 원래 최종 O1/jobs1/180초 유지. 컴파일러 수정·재빌드 없음.
- 환경 조회 요구사항만 승인해 LLVM54/81→55/81, 승인 근거53/81→54/81로 반영했습니다. 미확인26개에 인수 종료 지연 관련 요구사항이 포함됩니다. sourceSDK·할당 오류 경로와 전체 목표는 완료로 표시하지 않았습니다.
- 완료된 환경 생성물2묶음16파일·2디렉터리·42,151,728바이트를 기존 검사기가 정리했고 삭제 뒤 근거를 재검증했습니다. 새 삭제 실패0, 기존 must_delete3개12바이트 제외. 누적 44,997파일·4,724디렉터리·167,951,753,822바이트.
- 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/environment-qualification.json, initialization-failure.json, current-snapshot.json 및 environment-cleanup-summary.json


## 2026-11-17 이전 종료 실패 집중 검증과 프로세스 진입점 수정

- 기다리는 네이티브 작업 스레드가 있으면 기존 C#·Native 프로그램 모두 주 스레드만 종료되고 프로세스가 남는 문제를 작은 사례로 확인했습니다. 호출 가능한 sollang_start는 유지하고, Windows 실행 파일의 별도 진입점에서 반환값을 ExitProcess로 전달하도록 C#을 먼저 고친 뒤 SLG를 맞췄습니다. 명세와 관련 지침도 갱신했습니다.
- C#8개 → 소스 대조 → 현재 SLG8개 → 경계6개 → 새 Native8개가 통과했습니다. 합계30/30이며 원래 인수6개·출력·종료값·30초 제한을 유지했습니다. 이전에 실패한 low 입력도 새 Native 제품에서 자연 종료했습니다. 라이브러리·Linux·브라우저 LLVM에 Windows 프로세스 진입점이 섞이지 않고, C 호스트가 양쪽 호출용 진입점에서 정상 반환받는 것도 확인했습니다. 실제 Linux·브라우저 실행 완료를 뜻하지 않습니다.
- Native 제품은 한 번 빌드했습니다. 검사 도구의 재사용 경로·출력 언어·라이브러리 대조 입력·진행 문구 뒤 JSON 읽기 오류는 별도 준비 오류로 기록했습니다. 성공한 도구 빌드와 Native 링크 결과를 원본 로그·해시 확인 후 재사용했으며 이 오류 때문에 전체 빌드를 반복하지 않았습니다. 실패 기록은 보존했습니다.
- C892는 수정 후보로 기록했습니다. 전체 최종 승인363/888은 그대로이며, 이전 BE257 소스6/7·LLVM55/81을 수정 제품의 승인으로 올리지 않았습니다. BitSet·capacity14 지연과 나머지 LLVM26개, 전체 대조·동결·Stage2/Stage3는 남아 있습니다.
- 사용이 끝난 집중 검사 생성물3묶음75파일·3디렉터리·425,324,483바이트를 기존 정책으로 삭제했습니다. 삭제 후30개 결과 기록과 해시 및 현재 Native 소스 근거를 다시 확인했습니다. 두 현재 컴파일러·원본·기대값·진단·실패 산출물은 보존했습니다. 새 삭제 실패0, 기존 must_delete3개12바이트 제외.
- 누적 삭제: 45,072파일·4,727디렉터리·168,377,078,305바이트.
- 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-current-snapshot.json 및 c892-cleanup-summary.json


## 2026-11-17 이전 BitSet·capacity14 종료 지연 집중 재검증

- 이전 BitSet 15초 종료 실패를 수정 C#·Native 제품에서 원래 입력·O1/jobs4·15초 실행 제한으로 각각 한 번 확인해2/2 통과했습니다. 실제 종료 관측은94ms·78ms였고 양쪽 출력이 같으며 내부8개씩16개 검사도 통과했습니다. 예전 실패 기록과40회 진단 기록은 보존했습니다.
- 과거 Native에서134,140ms 걸렸던 capacity14와 capacity1 정상 대조를 양쪽에서 확인해4/4 통과했습니다. 원래 소스·출력·O0/jobs1·각 컴파일러180초 합산 제한을 유지했습니다. 새 Native capacity14는93ms였습니다. 단일 관측이며 전체 성능이나 모든 종료의 신뢰성을 인증하지 않습니다.
- 이번 집중 실행은 합계6/6이며 전체 컴파일러 재빌드0회입니다. 완료 생성물3묶음42파일·3디렉터리·136,889,461바이트를 삭제하고 결과 기록·해시·활성 제품 보존을 확인했습니다. 새 삭제 실패0, 기존 must_delete3개12바이트 제외.
- 누적 삭제:45,114파일·4,730디렉터리·168,513,967,766바이트.
- 수정 제품이 실제로 소비한 LLVM 범위 C#79개·SLG117개, 합계196개 소스의 해시와 직접 빌드 출처를 기존 검증기로 확인했습니다. 이전 제품과 달라진 소스는 C#4개·SLG6개입니다. 이는 빌드 출처 확인이며 소스7단계나 LLVM81개 요구사항의 완료 승인을 뜻하지 않습니다.
- 전체 승인 수치363/888·이전 제품 LLVM55/81은 그대로입니다. 다음은 변경10개와 원래 요구사항의 근거 연결 및 남은26개 검토입니다.
- 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-prior-shutdown-regressions.json, c892-prior-shutdown-cleanup-summary.json 및 c892-source-context-preparation/qualification.json


## 2026-11-17: C892 Windows 인수 초기화 집중 검증

현재 소스 196개를 검토하고, Windows 인수 초기화의 원래 필수 관측 60/60을 확인했다. 새 요구사항 승인 1개로 누적 56/81, 최초 검증 대기 25개다. 현재 제품에서 확인한 범위는 10/81이며, 과거 승인 46개의 현재 제품 확인이 별도로 남는다.

중복 전체 실행 대신 기존 LLVM과 검증 기록을 재사용했다. 정리 검사와 실행 결과의 종료 코드 필드가 다른 문제는 보존했고, 공통 실행기 변경으로 과거 검증 전체를 무효화하지 않도록 기존 실행기를 정확히 복원했다. 관련 검사 13/13 통과. 이 구간의 추가 삭제는 0바이트다. 실패·원본·결과 기록은 보존한다.


## 2026-11-17 재부팅 전 사용자 중지

장기 목표를 paused로 전환했다. 현재 C# 비동기 정상6개·오류 주입7개, 합계13/13 통과 기록을 보존했다. Native 검사는 준비 도중 중지했으며 통과로 집계하지 않는다. 재개 위치: artifacts/verification/current/final-BE257/llvm-windows-process-current/reboot-pause-20261117.json. 명시적 재개 전에는 빌드·검사를 실행하지 않는다.


## 2026-11-17 재부팅 후 비동기 실패 경로 확인과 정리

C# 정상6개·오류 주입7개는 현재 입력이 같아 재사용했다. Native 준비2개도 기존 LLVM·종료 기록을 확인해 재사용하고, 나머지4개만 컴파일했다. Native 오류 주입7개가 원래 종료 코드·출력·할당 해제 기준으로 통과했다. 집중 검증 합계20/20이며 컴파일러 제품 재빌드는0회다. 전체30개 요구사항이나 LLVM 단계 완료로 집계하지 않는다.

기존 ArtifactLifecycle로 완료 생성물231파일·13디렉터리·454,603,514바이트를 삭제했다. 누적45,345파일·4,743디렉터리·168,968,571,280바이트다. 정책상 정리가 거부된 인수 검사 실행 파일16개·2,428,928바이트는 기존 검사기로 원래16개 결과를 다시 확인한 뒤 must_delete/c892-arguments-fault16으로 옮겼다. 이동분은 확보 용량에 포함하지 않았다. 현재 컴파일러·원본·로그·결과·해시·중단 기록은 보존했다.

결과: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-async-focused20-qualification.json
정리: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-resumed-async-cleanup-summary.json


## 2026-11-17 함수 이름·런타임 문맥의 원래3개 요구사항 확인

누락됐던1468 원본135바이트를 기존 소스 캐시에서 복구했고, 과거 SHA-256과 정확히 같음을 확인했다. 현재 소스와의 차이는 마지막 줄바꿈뿐이다. 원래 사례 소스 검토26/26, C#·Native 실행52/52, 라이브러리16/16을 통과했다. 같은68개 결과를 세 요구사항에 한 번만 연결했다. 스칼라 실제 호출24개, 원래 LLVM 구조2개와 누락 거부1개, 비동기 생성17개와 취소·실행 함수34개, 원래 실패 경로30개도 확인했다. 기존 함수 서명379개와 비동기 본문은 그대로였고, 현재 일반 함수524개 모두의 문맥 매개변수 순서를 확인했다. 과거 함수 수499개는 관측값이므로 새 함수를 제거하는 기준으로 사용하지 않았다.

LLVM 누적 승인은59/81, 최초 검증 대기는22개다. 현재 C892 제품에서 확인한 범위는13/81이며, 이전 승인46개의 현재 제품 확인이 별도로 남는다. 컴파일러 제품 재빌드는0회다. 원래 요구사항과 기대값을 줄이거나 전체 단계 완료로 처리하지 않았다. 준비 계획의 거부와 Native 매개변수 별칭을 잘못 선택한 검사 실패 기록은 보존했다. 실제 누락·중복 해제 변형2개는 현재 Native의 매개변수 별칭을 확인한 후 원래 기준으로 거부됐다.

완료 생성물 483파일·60디렉터리·1,383,945,348바이트를 삭제했다. 누적 45,828파일·4,803디렉터리·170,352,516,628바이트다. 삭제가 거부된 생성 LLVM1개·199,168바이트는 must_delete/c892-context-common2로 옮겼으며 확보 용량에서 제외했다. 원본·해시·결과·진단·실패 기록과 사용 중인 컴파일러는 보존했다. native-qualified/compiler.exe는 기존 실행기 소비를 위한 동일 파일의 임시 하드 링크이며, 원본 Native 컴파일러와 저장 공간을 공유한다. 남은 검증의 활성 입력으로 보호하며 소비가 끝난 뒤 제거한다.

승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-context-original3/qualification.json
진행 원장: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio59.json
정리 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-context-cleanup-summary.json

현재 작업 표시도 갱신했다. 기존 원장의 currentWork가11월15일 소켓 실패와 소유권1/57을 계속 가리키던 내용을 참조 파일로 보존하고, 현재 C892·LLVM13/81·남은 범위로 바로잡았다. 과거 제품의 원본14개·동결116개 승인을 현재 제품의 최종 승인으로 표시하지 않는다.


## 2026-11-17 난수·정수 출력 승인 및 검사 실행기 연결 수정

난수·정수 출력의 원래5개를 양쪽에서 확인해10/10 통과했다. Windows/Linux 공유 정의와 함수 속성3개는 원래 문자열 및 현재 C#/SLG와 정확히 같았다. 실제 Windows LLVM10개에서도 함수 속성·원래 난수 본문·난수를 사용하지 않는 조건을 확인했다. Linux 실행은 포함하지 않았다. 요구사항1개를 승인해 LLVM 누적60/81, 현재 C89214/81, 최초 검증 대기21개가 됐다.

정적 검사에서1185의 이미 갱신된 예상 파일과 오래된 사적 함수 이름 검사가 달랐다. 예상 파일은 그대로 두고 검사기와 잘못된 함수 변형을 현재 정식 이름에 맞췄으며, 입력이 바뀌지 않은 변형을 거부하게 했다.124개 실제 검사는 통과했다. 이후 결과 읽기가 예상된 거부 메시지5개를 JSON으로 오인했으나124개는 재실행하지 않고 기존 실행 입력·로그와 JSON을 분리 확인했다.

실제 실행기에서는 구형 바이너리의 제품 기록 해석과 고정 진입점도 문제가 됐다. 기존 바이너리는 보존하고, 현재 C# DLL을 명시 참조하는 실행기만 별도 빌드했다. 원래 출력의 형제 디렉터리에 있는 자격 기록을 허용하되 제품·명령·LLVM은 원래 소유자를 가리키게 했다. PE 진입점은 고정 문자열 대신 해시로 고정한 생산자 DLL의 링크 정책에서 읽는다. 정상·이전 방식·잘못된 진입점·무관한 소유자 거부23/23을 확인했다. 실제 제품 사전 검증은 프로그램 실행0/1로 구분했고, 변경한 실행기로1185만 양쪽2/2 확인했다. 컴파일러 제품 재빌드는0회다. 모든 명령의 전역 중복 실행 자동 차단을 구현했다고 주장하지 않는다.

이번 삭제는 85파일·12디렉터리·252,745,844바이트다. 누적 45,913파일·4,815디렉터리·170,605,262,472바이트다. 이전 실패·변경된 참조 출력과 활성 실행기는 보존했다.

승인: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-random-original1/qualification.json
재사용·수정 검증: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-static-and-product-repair-qualification.json
현재 검사 실행기: artifacts/verification/runs/0136fee7f156/c892-process-entry/example-runner-explicit-reference/bin/Sollang.ExampleTests.dll

## 2026-11-17 AES 논리 모듈·실행 분기 승인

원래889 기본 실행 C#1/1·Native1/1, 별도1226 차등 입력의 portable·x86 양쪽4/4로 합계6/6 통과했다. 원본 소스·출력·실행 설정은 보존 기록과 같았다. 현재 전체196개 소스의 빌드 입력·검토 이력을 확인했다. 기존124개 정적 검사는 입력이 그대로임을 확인해 재실행하지 않고 그 안의 AES 정상1·거부7개 결과를 재사용했다. 기존 링크 도구와 컴파일러도 재빌드하지 않았다.

LLVM 누적61/81, 현재 C89215/81이며 최초 검증20개·과거 승인46개 확인이 남았다. 이번 승인은 Windows x64의 명시된 소스·집중 실행 범위다. 과거 성능 측정은 현재 제품 성능으로 주장하지 않으며 전체 Stage·암호화·플랫폼 검증은 미완료다.

이번 정리 52파일·3디렉터리·87,912,928바이트. 승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-aes-original1/qualification.json

## 2026-11-17 Text 슬라이스 경계·UTF8 승인

원래 정상3개·오류4개를 C#7/7·Native7/7 확인했다. 원본 소스·출력·실행 설정은 보존 기록과 같았다. 첫 C# 실행은 정상3개 후 첫 오류의 종료 코드를 Python DWORD와 원래 signed NTSTATUS로 직접 비교해 실패 처리했다. 실제 C000001D 비트와 진단은 원래 기준과 같았다. 기존 runtime_exit_matches로 실행4개의 원본 명령·출력·종료·전체 입력을 재확인하고 미실행3개만 이어서 실행했다. 원래 음수 기대값은 보존하며 DWORD 표현만 별도 계약에 명시했다. 기존4개는 재실행하지 않았고, 공유 검사기나 컴파일러 코드는 바꾸지 않았다. 결과 읽기 API 이름 및 Native 인자 준비 실패도 원본 기록을 보존했다.

현재 전체196개 소스의 실제 빌드 입력·검토 이력을 확인했다. LLVM 누적62/81, 현재 C89216/81이며 최초 검증19개·과거 승인46개 확인이 남았다. 이번 승인은 명시된 Windows Text 범위이며 전체 소스·플랫폼·Stage 승인은 아니다.

이번 정리 74파일·10디렉터리·260,552,163바이트. 실패한 첫 실행의 출력은 보존했다. 승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-text-slice-original1/qualification.json

## 2026-11-17 동적 트레이트 테이블·할당 경로 승인

원래 테이블 요구사항의 실행6개·구조5개를 양쪽에서 확인했다. 할당 검사와 겹치는 정상3개를 통합하고 함수 사례1개만 추가해 실제 정상 실행은 C#7/7·Native7/7이었다. 테이블10/10, 같은 LLVM의 할당 실패4/4와 거부 변형16/16을 확인했다. 원래 테이블 실행6개의 O1/jobs4 설정과 소스·출력·할당 회수 기준은 유지했다. 함께 확인한 할당 정상4개는 같은 O1/jobs4 결과를 사용했다. 과거 기본/O0 소스 빌드 설정과 같다고 주장하지 않으며, 현재 명시 설정을 별도 기록했다.

테이블 검사와 오류 주입은 이미 생성한 LLVM을 재사용했다. 정상 검사 묶음을 따로 실행하는 경우와 비교해 겹치는 소스 빌드6회를 생략했고, 실패 주입을 위한 소스 재빌드는0회였다. 실제 시간·비용 감소 비율은 측정하지 않았다. 컴파일러 제품도 재빌드하지 않았다. 현재 전체196개 소스의 실제 빌드 입력·검토 이력을 확인했다.

LLVM 누적63/81, 현재 C89217/81. 최초 검증18개·과거 승인46개 확인이 남았다. 명시된 Windows 동적 트레이트 테이블·할당 범위이며 전체 소스·플랫폼·Stage 승인은 아니다.

이번 정리 130파일·14디렉터리·298,054,458바이트. 두 후속 소비자의 종료를 확인한 뒤 정상 산출물도 정리했다. 승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dyn-original1/qualification.json

## 2026-11-17 프로세스 인자·자식 수명의 소스 책임 승인

원래 항목은 실행0회의 소스 책임 검토로 명시돼 있었다. 기존 original_registration으로 원래 선언과 구조·분기·로직·진단 네 필드 및 선언된 파일 범위를 확인했다. 현재196개 전체 소스의 실제 C#/Native 빌드 입력·기존 전체 검토·변경 검토를 확인하고, 인자 인용·실행 파일 원문 포인터 보존·UTF16 할당 폭 확장·자식 해제 연결을 대조했다. C671 수정 연결은 역사 근거로 보존했으며 과거 실행을 현재 실행으로 올리지 않았다.

새 컴파일러 빌드·프로그램 실행은0회다. 프로세스 전체 런타임을 완료했다고 주장하지 않는다. LLVM 누적64/81, 현재 C89218/81이며 최초 검증17개·과거 승인46개 현재 확인이 남았다. 새 삭제 대상 컴파일 산출물은 없고 이전 정리 누계는 그대로다.

승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-process-source1/qualification.json

## 2026-11-17 COM 클래스 문맥·연결·직접 팩터리 승인

원래 C#3개·Native5개 관측을 현재 제품에서 확인했다. 원본604·등록형·등록 회피·일반·프로젝트 입력과 출력, O0/jobs1 설정을 유지했다. 등록형 활성 입력은 컴파일·링크만 확인했고 실제 등록형 서버는 실행하지 않았다. 나머지7개는 정확한 출력·종료·호출 연결과 LLVM 조립을 확인했다. 직접 팩터리는 기존 DLL로 QueryInterface·clone·Release·스코프 후 참조0을 확인하고 실제 LLVM의 팩터리 슬롯3·Release 슬롯2도 대조했다. 원래604의 외부 LLVM 패턴 파일은0개이므로 빈 패턴 검사를 추가 검증 건수로 세지 않았다.

기존 COM DLL과 C 소스가 원래 검증 기록 해시와 같아서 DLL을 재생성하지 않았다. 유지된 도구의 rebuilt-fixture 인자에는 이 승인된 기존 DLL을 넣었다. 같은 파일 비교를 새 독립 빌드 증거로 주장하지 않으며 재사용 근거를 별도 고정했다. 컴파일러 제품도 재빌드하지 않았다.

현재 공유 Windows import 정책은 전체 입력을4096바이트 버퍼로 읽는다. 과거 비공개 UsesComInterop·1MiB 제한을 대상으로 한14개는 폐기된 경로이므로 반복하지 않았고 현재 검사로 올리지 않았다. 현재 C#/SLG 소스와 실제 CLI 연결을 확인했으며, 전체 import 판별 분기나 COM 전체·실제 등록형 활성화·플랫폼·Stage 승인으로 확대하지 않았다.

LLVM 누적65/81, 현재 C89219/81. 최초 검증16개·과거 승인46개 확인이 남았다. 이번 정리 70파일·8디렉터리·194,165,340바이트. 원래 COM DLL과 활성 컴파일러는 보존했다.

승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-com-original1/qualification.json

## 2026-11-17 메모리 매핑 옵션 순서·바이트 접근 승인

원래5개를 C#5/5·Native5/5 확인했다. 원본 소스·출력·실제 매핑 대상 파일의 바이트·O1/jobs4 설정은 이전 검증 기록과 같다. path→offset→length 호출 순서와 범위의 bytes101,116,78, 보간 바이트 값, affine 소유자 컨테이너 및 호출하지 않는 flush의 File/Unit 소스 결정을 확인했다. 실제 변경 가능한 매핑 쓰기나 물리적 flush를 실행했다고 주장하지 않는다.

현재196개 전체 소스의 실제 빌드 입력·기존 전체 검토·변경 검토를 확인하고, 현재 C#/SLG의 옵션 순서·생략 옵션0·쓰기 모드·null 매핑 거부·바이트 범위 검사·공통 진입 경로를 대조했다. 컴파일러 제품 재빌드는0회이며 원래 기대값은 바꾸지 않았다.

LLVM 누적66/81, 현재 C89220/81. 최초 검증15개·과거 승인46개 현재 확인이 남았다. 이번 범위는 명시된 map 생성·옵션·인덱스 책임이며 파일 전체·다른 입출력 경로·플랫폼·Stage 승인은 아니다.

이번 정리 70파일·10디렉터리·209,125,580바이트. 원본 소스·매핑 대상·기록은 보존했다. 승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-map-original1/qualification.json

## 2026-11-17 빌린 bounded 임시 값·호출 ABI 승인

원래 집중4개와 관련17개는 O0/jobs1 설정이 같았다. bounded-literal의 전체 사례 객체가 같아 합집합20개로 묶어 C#20/20·Native20/20을 확인했다. 정상 실행은 양쪽14개씩28개, 원래 컴파일 오류 진단은 양쪽6개씩12개였다. 원래4개·17개 계약 파일 자체도 과거 실행 기록의 해시와 정확히 같다. 소스·출력·오류 진단·설정은 바꾸지 않았다. 중복 빌드2회를 생략했다.

현재 C#/SLG의 호출 뒤 임시 소유자 정리·의미 타입의 aggregate ABI 변환·while의 bounded 값/handle/reference 경계를 대조하고 현재196개 전체 소스의 실제 빌드 입력·전체/변경 검토를 확인했다. 컴파일러 제품 재빌드는0회다. 과거 canonical SDK source4는 역사 근거로 보존하며 현재 실행으로 올리지 않았다. 전체 소유권·소스·실행·Stage 승인은 아니다.

LLVM 누적67/81, 현재 C89221/81. 최초 검증14개·과거 승인46개 현재 확인이 남았다. 이번 정리 196파일·28디렉터리·586,691,119바이트. 원본 소스·정확한 진단·결과 기록은 보존했다. 승인 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-bounded-original1/qualification.json

### 2026-11-17 reserve·런타임 도달 가능성 공동 검증

두 요구사항이 공유하는 원래18개를 C#과 Native에서 각각 한 번 실행했다. 36/36 통과(정상 실행34개·컴파일 거부2개), 할당·해제 검사4개 통과. 원래 경고·출력·실행 옵션을 유지했다. 같은 결과를 공동 사용해 중복 사례 빌드36회를 생략했으며 컴파일러 제품 재빌드는0회다. 과거 참고 파일3개는 원래와 바이트가 같은 보존본으로 연결했고 삭제된 대형 scratch 디렉터리는 재생성하지 않았다. 과거 보조 LLVM 검사를 현재 실행으로 계산하지 않았다.

LLVM 누적69/81, 현재 제품23/81. 최초 검증12개와 이전 승인46개의 현재 확인이 남는다. 소스 단계 전체·결함 종결·Stage 완료로 계산하지 않았다.

정리 완료: 247파일·34디렉터리·717,199,261바이트 삭제. 원본·기대값·실행 결과·진단은 보존했다. 누적 삭제량은 172,958,963,321바이트다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-runtime-original2/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio69.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-runtime-cleanup-summary.json`.

### 2026-11-17 이전 C811 호출 순서 오류 집중 검증

원래 메타데이터·일반 함수 보호·진입점 흐름3개를 묶어 C#3/3·Native3/3 통과했다. Native의 실제 함수2개에서 루프 종료 뒤에 문자열 범위·UTF8 경계 검사가 배치됨도 확인하고 해당 함수 본문을 보존했다. 컴파일러 제품 재빌드는0회다.

첫 실행은 현재 library_interfaces가 가져오는 unicode_identifier 모듈이 과거 명시 목록에 없어 첫 사례 컴파일에서 실패했다(완료0/3). 실패 기록을 보존하고 현재 목록에 해당 모듈만 추가했다. 원래 프로그램·출력·O1/jobs4는 유지했다. 과거 소스 비교의 구조·분기 설명과 현재 목록이 달라 연결 검사도 한 번 거부되었다. 과거 문서는 보존하고 현재 실제 소스 검토를 명시해 연결했다. 이 기록 연결 수정 때문에 통과한6개 프로그램을 다시 실행하지 않았다.

LLVM 누적70/81, 현재 제품24/81. 최초 검증11개·이전 승인46개 현재 확인 대기. 소스 단계 전체·결함 종결·Stage 완료는 미승인이다.

정리: 42파일·6디렉터리·131,363,202바이트 삭제. 실패 기록·원본·기대값·진단·검증 기록은 보존했다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-intrinsic-original1-qualified/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio70.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-intrinsic-cleanup-summary.json`.

### 2026-11-17 저장 공간 계획·수명 관리 원래16개 검증

기존 현재 제품 묶음과 원래 사례를 대조해 같은 소스가 없음을 확인한 뒤 C#16개·Native16개를 각각 한 번 실행했다. 32/32 통과, 양쪽 할당·해제26/26 및 외부로 반환되는 값의 실행 대조6/6 통과. 원래 경고·출력·기본 실행 옵션을 유지했다. 과거 소스13개는 원래 실행의 해시와 같은 보존본으로 연결했고 삭제된 대형 scratch 디렉터리는 재생성하지 않았다. 컴파일러 제품 재빌드는0회이며 완료 사례 재실행도 없다.

LLVM 누적71/81, 현재 제품25/81. 최초 검증10개·이전 승인46개 현재 확인 대기. 소스 단계 전체·C742 종결·Stage 완료로 계산하지 않았다. 남은 항목은 과거 검증 기록별로 묶되 같은 기록의 서로 다른 범위를 자동으로 같은 검사로 취급하지 않도록 계획을 남겼다.

정리: 276파일·32디렉터리·677,901,573바이트 삭제. 원본·기대값·결과·진단은 보존했다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-storage-original1/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio71.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-storage-cleanup-summary.json`.

### 2026-11-17 I/O 실패 종료·비동기 고정 배열 공동 검증

현재 성공 묶음과 원래 사례를 대조한 뒤 I/O8개·비동기 배열4개를 컴파일러별로 한 번 실행했다. C#12/12·Native12/12, 원래 할당·해제6/8/7/9 기준8/8 통과. I/O 실패 경로10개는 기대한 종료 코드1과 빈 출력으로 통과했다. 컴파일러 제품 재빌드0회, 완료 사례 재실행0회다.

9개 프로그램은 과거 소스 바이트 그대로다. 나머지3개는 이전 정리에서 대형 scratch 아래 임시 출력 경로만 현재 위치로 바뀌어 있었으며, 그 문자열만 되돌린 바이트의 해시가 원래 값과 같음을 사전 확인했다. 원래 기대 출력·종료 코드·옵션·할당 기준은 유지했다. 검증 연결기가 Python 참고 파일을 JSON으로 읽어 실패한 기록은 보존했고 파일 형식과 무관한 해시 확인으로 수정했다. 이 수정 때문에 성공한24개를 다시 실행하지 않았다.

LLVM 누적72/81, 현재 제품27/81. 최초 검증9개·이전 승인45개 현재 확인 대기. 전체 소스·C745/C749 종결·Stage 완료로 계산하지 않았다.

정리: 184파일·24디렉터리·505,524,251바이트 삭제. 별도 생성된 I/O 임시 파일3개(12바이트)는 자동 승인 검토가 삭제 명령을 정책상 차단해 전역 지시에 따라 `must_delete/c892-io-async-20261117`로 이동했다. 이동량은 확보 용량에 포함하지 않았다. 원본·기대값·진단·실패 및 성공 기록은 보존했다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-io-async-original2-qualified/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio72.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-io-async-cleanup-summary.json`.

### 2026-11-17 스트림 결합 전략·실행 전 모듈 검사

원래 스트림8개와 전략 진리표1개를 양쪽에서 확인해 실행18/18, 원래 이벤트2개씩은 컴파일·링크와 worker 생성 호출만 확인해4/4 통과했다. 실제 이벤트 프로그램은 실행하지 않았다. 원래 프로그램 바이트·출력·O1/jobs4를 유지했고 현재 runtime 모듈이 추가로 가져오는 function_runtime_context만 명시 목록에 넣었다.

처음 C# 실행은8개 통과 뒤 마지막 사례의 모듈 누락으로 실패했다. 해당 실패 기록과 산출물은 보존했다. 통과8개는 원래 명령·종료·출력·전체 입력·종료된 프로세스를 확인해 재사용하고 남은1개만 실행했다. 컴파일러 재빌드0회·성공 사례 재실행0회다.

반복되는 의존 모듈 누락에 기존 verify-source-manifest-closure.ps1을 재사용했다. 정상9개와 이전 누락의 실행 전 거부를 확인하고 C# 잔여1개·Native9개·양쪽 이벤트2개 실행의 빌드 앞에 연결했다. 새 검사 도구를 만들지 않았다. 이 실행 경로에서 확인한 결과이며 모든 실행기의 전역 자동 적용은 미검증이다.

LLVM 누적73/81, 현재 제품28/81. 최초 검증8개·이전 승인45개 현재 확인 대기. 전체 소스·결함 종결·Stage 승인은 대기 중이다.

정리: 107파일·14디렉터리·400,689,230바이트 삭제. 원본·기대값·진단·실패 및 성공 기록은 보존했다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-join-original1/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio73.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-join-cleanup-summary.json`.

### 2026-11-17 소유 값 패턴·반환 정리 원래 범위 확인

과거 힙 손상·부분 이동·반환 경로 오류의 원래 집중16/16, 관련12/12, Windows 링커·TLS·준비 API8/8, Err O0/O1 런타임2/2를 확인했다. 양쪽 프로그램·출력·정확한 오류 진단·O1/jobs4를 유지하고 원래 검사기를 재사용했다. 빌드60초·실행10초 및 링커 검사 고유 제한도 유지했다.

이미 통과한 C# O1 실행은 재사용하고 O0만 추가 실행했다. 원래 추가 O1 검사의 keep-temps 차이는 관측된 cold 빌드에서 링크 이후 LLVM 파일 보존에만 영향을 주는 현재 컴파일된 소스 경로를 확인했으며, 재사용 범위는 런타임 동작으로 한정했다. LLVM 보존 검사를 완료했다고 주장하지 않는다.

Windows 링크용 보존 LLVM은 현재 진입점과 맞지 않아 재사용을 차단했다. 원래 준비 API 입력을 현재 C#·Native에서 각각 한 번 생성했고 정확한 이전 API 출력과 새 진입점을 확인한 뒤 두 링커 검사에서 같은 Native 입력을 공동 사용했다. 일반 컴파일러 재빌드는0회, 집중 입력 생성은2회다. 모든 소비자 종료 뒤 입력 산출물을 정리했다.

계획의 로그 경로·검증 참조·실행문 인용 오류는 실행 전 또는 결과 연결 단계에서 고쳤고 해당 실패 기록은 보존했다. 연결 수정을 이유로 성공한 프로그램을 재실행하지 않았다.

LLVM 누적74/81, 현재 제품29/81. 최초 검증7개·이전 승인45개 현재 확인 대기. 전체 소스·결함 종결·Stage 승인은 대기 중이다. 원래 보조 semantic4·stdlib144·closure112 기록은 과거 근거로 보존하며 새 실행으로 계산하지 않았다.

정리: 160파일·7디렉터리·636,559,045바이트 삭제. 원본·기대값·진단·실패 및 성공 기록은 보존했다.

근거: `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-owner-original1/qualification.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm-progress-portfolio74.json`, `artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-owner-cleanup-summary.json`.

## 2026-11-17 코드 생성 캐시 원래 범위 확인

파일·프로젝트·작업 공간 각각7개를 C#과 Native에서 확인해42/42 통과했습니다. 최초 생성·완전 재사용·본문 변경·타입 변경·손상 거부·새 출력·LLVM 보존은 서로 다른 캐시 상태이며, 통과한 사례를 보고서 수정 때문에 다시 실행하지 않았습니다. 원래 검사기·7개 입력 파일·기대 출력·O0/jobs1·사례당180초 제한을 유지했습니다. 일반 컴파일러 재빌드는0회입니다.

결과 연결 검사에서 Windows가 생성한 manifest의 CRLF를 LF로 계산한 오류가 있었습니다. 읽기 검사만 수정해 통과했고42개 실행은 재사용했습니다. 처음 거부된 워크플로우 계획과 실패한 읽기 검사는 보존했습니다. 현재 전체 소스196개와 양쪽 제품의 빌드 출처,84개 종료 프로세스의 명령·출력,캐시 재사용/무효화,최종 캐시 단위와 보존 LLVM을 확인했습니다. 과거 보조 검사를 새로 실행했다고 세거나 전체 단계 승인으로 확대하지 않았습니다.

LLVM 누적75/81, 현재 C89230/81입니다. 남은51개는 최초6개와 이전 승인45개의 현재 확인입니다. 정식 실행 진입점은 같은 계획의 기존 실행을 재시작하지 않지만, 다른 계획·출력 경로까지 공통으로 중복 판정하는 기능은 확인되지 않았습니다.

모든 소비자 종료 후 정책 실행기로 이번162파일·6디렉터리·375,328,965바이트를 삭제했습니다. 실제 삭제 누적은47,683파일·5,011디렉터리·175,686,329,587바이트입니다. 원본·기대값·결과·해시·진단·실패 기록을 보존했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-cache-original1-windows-records/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-cache-cleanup-summary.json .

남은 묶음 계획에서 빠져 있던 Int 사전 저장 배치와 컴파일 단위 값 ABI 요구사항2개를 원래 근거에 연결했습니다. 새 계획은 현재 미완료51개와 정확히 일치하며, 이 연결만으로 두 요구사항을 통과 처리하지 않았습니다.

## 2026-11-17 Unit 값 ABI 소스 대응 확인

원래 완료 범위가 명시 소스·공급·소비 대응인 요구사항1개를 현재 제품에 연결했습니다. C#의 Unit 값 표현 i8/0과 결과 void, 그 정책에서 생성된 Native 공급 모듈의 출처, Task 제외 분기, 일반·추가·비동기·라이브러리 인수의 소비 경로를 확인했습니다. 명시 입력10개의 현재 소스와 기존 전체196개 소스 검토·변경 검토, 양쪽 실제 빌드 출처를 재사용했습니다. 추가 컴파일·런타임 실행은0회입니다. 과거 core14·TaskUnit2·라이브러리 오류 검사를 현재 실행으로 세지 않았습니다.

현재 C892 확인31/81, 누적75/81입니다. 남은50개는 최초6개와 이전 승인44개의 현재 확인입니다. 이번에는 생성 실행 파일·LLVM·캐시를 만들지 않아 추가 삭제량은0입니다. 전체 소스 단계·동결 실행·Stage 승인은 별도 미완료입니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-unit-abi-source1/qualification.json .

## 2026-11-17 Int 사전 원래 범위의 실행·산술 부분 확인

현재 제품에서 같은 사례의 기존 성공 기록을 먼저 찾았고 해당7개는 없었습니다. 원래 입력7개와 기대값·S003 경고·사례당180초 제한을 유지해 C#7/7·Native7/7을 확인했습니다. 기존 현재 의미 분석4개와 표준 라이브러리 검증을 재사용했습니다. 관리 산술13개는 과거가 사용한 dotnet 실행 파일의 해시가 현재와 달라, 원래 행과 소스가 같은지 확인한 뒤 현재 도구로 한 번 실행해13/13 통과했습니다. 일반 컴파일러 재빌드와 성공 사례의 보고서 수정을 위한 재실행은0회입니다.

현재 Native는 이전 기록의 항상 힙 할당 설명과 달리 checked storage_frames를 통해 허용된 Int/Int 사전의 스택 배치도 지원합니다. 과거 설명을 현재 동작으로 반복하지 않고 새 소스 비교에 기록했습니다. 양쪽 SLG 산술14개와 원본39의 실제 배치·정리 관측은 남아 있습니다. 따라서 요구사항0/1, LLVM 현재31/81·누적75/81을 유지합니다. 부분 통과27개를 요구사항 승인으로 세지 않았습니다.

소비가 끝난 부분 산출물111파일·14디렉터리·295,083,386바이트를 정책 실행기로 삭제했습니다. 실제 삭제 누적은47,794파일·5,025디렉터리·175,981,412,973바이트입니다. 원본·기대값·결과·진단·현재 컴파일러와 후속 의미 분석 하네스는 보존했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-runtime14/result.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-initial-cleanup-summary.json .

## 2026-11-17 사전 SLG 산술·원본39 진행

기존 의미 분석 대조3개와 빌드된 하네스를 재사용하고 새 geometry 입력1개만 실행해 현재 의미 분석4/4를 연결했습니다. 계획의 정적 종료 코드 근거 누락은 자식 실행 전에 발견·수정했습니다. 별도 하네스 재빌드와 기존 대조3개의 재실행은0회입니다.

현재 C#가 컴파일한 SLG 산술 원래14/14와 추가 null 할당 제어가 통과했습니다. 원래13행·잘못된 값 위치 거부 기준은 유지했고, 현재 API에 맞춘 준비 문맥과 추가 null 제어만 있는지 원본과 비교했습니다. 원본39는 C#와 Native 양쪽 실제 출력 및 원래 LLVM 필수5개·금지2개가 모두 통과했습니다. 과거 Native의 스택 배치 조건 실패는 그대로 보존하고, 현재 checked storage_frames 결과를 별도로 기록했습니다. 런타임·소스·기대값을 다시 작성하지 않았습니다.

Native가 컴파일하는 SLG 산술은 동일 실행을 계속 관측 중입니다. 원래 생성자 준비1200초·관측 프로그램180초·제품별 생성자 빌드1회를 유지합니다. 요구사항0/1과 LLVM 현재31/81은 전체 연결 확인 전까지 유지합니다. 원본39의 관측이 끝난 자료와 C# 산술의 생성 산출물만 정리했습니다: 이번28파일·3디렉터리·219,342,342바이트, 누적176,200,755,315바이트. 실행 중인 Native 입력·산출물은 보호했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-geometry-current-running.json .

## 2026-11-17 사전 원래 요구사항 전체 확인 완료

Native 생성 SLG 산술14/14와 추가 null 제어도 같은 최초 실행에서 통과했습니다. 원래 양쪽 런타임14·관리 산술13·양쪽 SLG 산술28·원본39 양쪽 실행 및 원래 LLVM 조건2·추가 null2의 전체 범위를 연결해 요구사항1/1을 승인했습니다. 의미 분석4개는 기존 대조3개·새 입력1개를 조합했고 하네스 재빌드는0회입니다. 보고서 수정을 위한 성공 사례 재실행과 일반 컴파일러 재빌드는0회입니다. 제품별 SLG 산술 생성자2개는 각각 한 번만 빌드했습니다.

현재 LLVM 확인32/81·누적75/81이며 남은49개는 최초6개와 이전 승인43개의 현재 확인입니다. 대용량 실제 할당·일반 집계 타입·전체 소스 단계·동결 실행·Stage 승인은 확대하지 않았습니다. 원래 최대38.6GB 행은 비할당 관측기로 확인했습니다.

Native 생성 산출물67파일·1디렉터리·342,853,230바이트를 추가로 정리했습니다. 앞서 합산한 자료와 중복 없이 실제 삭제 누적은47,889파일·5,029디렉터리·176,543,608,545바이트입니다. 입력·기대값·실행/진단 기록·이전 실패·원본39의 작은 LLVM 함수 본문과 현재 재사용 제품은 보존했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-original1/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-native-final-cleanup-summary.json .

이번 SLG 산술·원본39 작업 전체의 중복 없는 정리 합계는95파일·4디렉터리·562,195,572바이트입니다. 합산 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dictionary-geometry-cleanup-final-total.json .

## 2026-11-17 용량 제한 저장 배치·BitSet 소스 연결2개 확인

두 요구사항의 원래 완료 범위는 명시된 공급·소비 소스 연결입니다. 현재 명시 소스17개의 연결과 전체196개 소스 검토·변경 검토, 양쪽 실제 빌드 출처를 재사용했습니다. 용량 제한 배열/사전의 checked 연산 순서·오버플로 상태4·LLVM 생성 전 진단, BitSet의64비트 올림 계산·꼬리 비트 마스크·인라인 저장·양수 길이별 타입 재사용·준비/합성 타입과 캐시 선택 경로를 현재 코드에서 확인했습니다.

추가 컴파일·런타임 실행과 성공 사례 재실행은0회입니다. 과거 런타임36/31·보조 API·시간 초과와 실패 기록을 현재 실행 통과로 바꾸지 않았습니다. 현재 확인34/81·누적75/81이며 남은47개는 최초6개와 이전 승인41개의 현재 확인입니다. 이번에는 실행 파일·LLVM·캐시를 생성하지 않아 추가 삭제량도0입니다. 전체 단계·동결 실행·Stage 승인은 별도 미완료입니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-layout-bitset-source2/qualification.json .

## 2026-11-17 공유26개로 LLVM 요구사항5개 확인

원래 primary9+owner4의 사례 객체·소스 바이트·기대 출력·오류 문구·할당 횟수·180초 제한을 유지해 C#13/13, Native13/13을 확인했습니다. 같은26개 결과를 반환 소유권·선언 레이아웃·멤버/암시 역할 불변식·집계 값 연결·컨테이너 변환의 다섯 요구사항이 공동으로 사용합니다. 같은 조건의 성공 실행을 요구사항마다 반복하지 않았습니다.

기존 same-pair 성공은 O1/jobs4였고 원래 C# 기본 O0 및 Native 기본 작업 수 조건과 달랐습니다. 근거 없이 옵션이 같다고 취급하지 않고 원래 조건으로 확인했습니다. 기존 성공 기록은 보존했습니다. 할당/해제 감사10개·LLVM 생성 전 혼합 반환 거부2개가 통과했습니다. 이미 생성한 양쪽2546 LLVM에 원래 공통 조건2개와 변형 제어8개를 적용했고 모두 통과했습니다. 원래 정규식 기대 파일은 바꾸지 않았으며 현재 검증된 검사 제품을 재사용해 검사 제품·일반 컴파일러 재빌드는0회입니다.

현재 확인39/81·누적75/81이며 남은42개는 최초6개와 이전 승인36개의 현재 확인입니다. 원본 LLVM 소비자가 모두 끝난 뒤 정책 실행기로196파일·24디렉터리·506,943,896바이트를 삭제했습니다. 실제 삭제 누적은48,085파일·5,053디렉터리·177,050,552,441바이트입니다. 원본·기대값·진단·실패 기록과 작은 LLVM 함수 본문 추출은 보존했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm26-original5/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-llvm26-cleanup-summary.json .

## 2026-11-17 병렬 분기·콜백 공유44개 진행

원래22개 사례 객체·소스 바이트·O1/jobs4·180초 제한을 유지해 C#22/22가 통과했습니다. 세 LLVM 요구사항은 같은44개 결과를 공동 사용합니다. 현재 기존1200/375 성공은 다른 옵션이어서 원래 프로필에 재사용하지 않았고 기존 기록은 보존했습니다. 소스 대응9개를 비교한 뒤 시작한 Native 실행은 관측 시점4/22입니다. 원래249 S003 경고와 소유권 오류 거부 기준을 유지합니다. 원본829에서 추출한 프로그램·원본·LLVM 기대 파일이 이전과 같은 바이트임을 확인했고 추출 프로그램 실행을 원본829 LLVM 승인으로 세지 않습니다.

exec 세션86923은 실행 중으로 확인했습니다. C#22개를 다시 실행하지 않고 같은 Native 실행을 이어 관측합니다. 세 요구사항은0/3, LLVM 현재39/81로 유지하며 입력·생성 산출물·실패 기록을 보호하고 이 묶음의 정리는 뒤로 미룹니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-parallel44-progress-4.json .

## 2026-11-17 병렬 분기·콜백 공유44개 완료

원래22개씩의 사례 객체·소스 바이트·O1/jobs4·기대 출력·정확한249 S003·180초 제한을 유지해 C#22/22, Native22/22를 확인했습니다. 실행40개·LLVM 생성 전 오류 거부4개와 할당/해제1회 감사4개가 통과했습니다. 이44개 결과를 세 LLVM 요구사항이 공동으로 사용하며 요구사항마다 재실행하지 않았습니다. 일반 컴파일러 새 빌드와 같은 조건의 성공 사례 재실행은0회입니다.

현재 확인42/81·누적75/81이며 남은39개는 최초6개와 이전 승인33개의 현재 확인입니다. 원본829 wrapper와 LLVM 기대값은 보존했고 아직 LLVM 승인으로 세지 않습니다. 정확히 추출한 프로그램의 양쪽 실행만 이번 범위입니다. 모든 소비자가 종료한 뒤 정책 실행기로288파일·40디렉터리·839,412,338바이트를 삭제했습니다. 실제 삭제 누적은48,373파일·5,093디렉터리·177,889,964,779바이트입니다. 원본·기대값·진단·실패 기록은 보존했습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-parallel44-original3/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-parallel44-cleanup-summary.json .

## 2026-11-17 읽기 전용 질의70개 — 실행 중

원래35개씩 중 현재 context 결과와 사례 객체·기본 최적화/작업 수·소스·기대값·컴파일러·도구 입력 및 종료 기록이 같은2개씩, 총4개를 재사용했습니다. 이4개는 재실행하지 않습니다. C# 나머지33개는 통과했고 원래 범위35/35를 충족했습니다. 소스 대응9개를 확인한 뒤 Native 나머지33개를 실행 중입니다. 현재 묶음은 종료 전이므로 산출물을 보호합니다. 원래70개 최종 승인은 아직 하지 않았습니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-junction70-running-snapshot1.json .

## 2026-11-17 읽기 전용 질의70개 완료

원래70개는 C#35/35·Native35/35를 확인했습니다. 같은 조건의 기존4개를 재사용해 새 실행은66개이며 성공 사례 재실행은0회입니다. 실행60개·정확한 오류 거부10개·할당/해제1회 감사4개가 통과했습니다. 이 결과는 해당 읽기 전용 질의 요구사항1개에 한정하며 BitSet/Arena 개별 실행·원본829 LLVM·물리적 스케줄링·전체 단계 승인으로 확대하지 않습니다. 현재43/81·누적75/81이고 남은38개는 최초6개 및 과거 승인32개의 현재 확인입니다. 소비자가 모두 종료한 뒤 정책 실행기로400파일·56디렉터리·1,174,166,426바이트를 삭제했습니다. 삭제 누적은179,064,131,205바이트입니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-junction70-original1/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-junction70-cleanup-summary.json .

dyn 두 원래 범위의 중복18개를 합치고 기존 성공10개를 재사용해 새 실행16개만 진행했습니다. C#8/8·Native8/8이 통과했습니다. 추가 의미 분석2개의 현재 확인 전에는 두 요구사항의 최종 승인을 보류하며 관련 산출물을 보호합니다. 원본 binding-proof.json의 expression-type-records 명령과 두 이름 읽기(origin16) 기준을 찾았고 기존 Native를 재사용해 다음 확인할 예정입니다.

## 2026-11-17 dyn 두 요구사항 완료 — 기존10개 재사용

원래18개 및26개 범위의 공통18개를 한 번만 사용해 전체 공유26개를 확인했습니다. 현재 같은 조건의 통과10개를 재사용하고 새16개만 실행했습니다. C#13/13·Native13/13의 정확한 출력·오류8개·할당/해제 감사가 통과했고 원래 두 이름 읽기의 dyn origin16 및 선언 정체성도 확인했습니다. 컴파일러 새 빌드와 같은 조건의 성공 실행 반복은0회입니다. 현재45/81·누적75/81이고 남은36개는 최초6개 및 과거 승인30개의 현재 확인입니다.

의미 분석 준비에서 출력 디렉터리 생성 누락, 결과 처리에서 종료 검사 함수의 인수 오류가 있었습니다. 실제 Native 명령은 한 번 실행해 종료0·하위 프로세스 종료·두 기준 통과를 확인했고, 기록 처리 오류를 고치기 위해 명령을 다시 실행하지 않았습니다. 실패한 두 워크플로우와 원시 결과는 보존하고 별도 검토 결과로 연결했습니다. 이번 정책 삭제는72파일·8디렉터리·169,847,982바이트, 누적48,845파일·5,157디렉터리·179,233,979,187바이트입니다. 근거: artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dyn26-original2/qualification.json 및 artifacts/verification/current/final-BE257/llvm-windows-process-current/c892-dyn26-cleanup-summary.json .
