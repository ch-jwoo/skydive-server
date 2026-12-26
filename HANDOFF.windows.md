# Windows Codex에서 Skydive 상태 확인

2026-12-24, 서버 소스 4993e3e 기준. agent-global-config a96c0c9에서 도구 선택 지침을 배포한 뒤 확인했다.

- Windows Codex의 새 read-only 세션에서 화면 확인 요청에 skydive-server 스킬을 먼저 읽고 status를 호출했다. 클라이언트가 PermissionError로 종료했다. 예외 출력에서 파일 접근과 소켓 연결을 구분할 수 없어 원인은 미확정이다.
- Windows PowerShell에서 같은 설치 스킬의 APM Python으로 status를 직접 조회했다. authenticated=true, ui_access=true, state=idle, reason=adapter_missing, can_submit=false였다.
- windows/build.py와 Framework64 csc.exe는 있으나 sdk_available()이 검사하는 NETFX 4.8 Tools/x64/TlbImp.exe가 없다. 이 조건에서 시작 시 guarded 어댑터 빌드가 생략된다. 실행 중인 서버의 시작 시점 상태는 미확인이다.

## 후속 확인

1. 키 내용이나 호스트 경로를 출력하지 않고 status에서 실패한 단계만 구분할 수 있도록 진단을 검토한다. 사용자 권한과 샌드박스 정책은 유지한다.
2. 설치된 SDK 검색 경로와 지원 조건을 확인한다. SDK 설치나 재시작은 별도 승인과 진행 중 작업 확인 후 진행한다. 이후 두 환경에서 status와 guarded, can_submit을 비교한다.
3. 이번 확인에서는 서버 시작, 재시작, 권한 변경, 작업 제출, 재전송을 수행하지 않았다. 실제 자동 제출과 일치 응답은 별도 검증 대상이다.

## 2026-12-24 Windows 네이티브 재점검

WSL에서 Windows PowerShell을 호출해 Windows 사용자 설치본으로 확인했다. 일반 PowerShell에서는 `authenticated=true`, `ui_access=true`, `state=idle`, `guarded=false`, `reason=adapter_missing`, `can_submit=false`였다. 이 세션에서는 키 읽기와 브로커 통신이 모두 성공했다. Windows Codex read-only 세션의 기존 오류는 여기서 재현하거나 원인을 확정할 수 없다.

### SDK 확인과 복구 순서

- 설치본의 `windows/build.py`, Framework64 v4.0.30319의 `csc.exe`, System32의 `UIAutomationCore.dll`은 존재했다. 다음 검사는 False였다.

```powershell
$tool = Join-Path ${env:ProgramFiles(x86)} 'Microsoft SDKs\Windows\v10.0A\bin\NETFX 4.8 Tools\x64\TlbImp.exe'
Test-Path -LiteralPath $tool -PathType Leaf
```

- PATH와 두 Program Files 트리에서 대체 TlbImp.exe를 찾지 못했다. 64비트 Program Files 검색에는 오류 1건이 있어 전체 부재를 단정하지 않는다. WOW6432Node의 Microsoft SDKs\NETFXSDK 하위 버전도 조회되지 않았다. 현재 설치본의 `sdk_available()`과 저장소의 빌드 스크립트는 위 경로를 고정 사용하므로 다른 버전이나 PATH 추가만으로는 해결되지 않는다.
- 별도 승인 후 설치 관리자에서 **.NET Framework 4.8 SDK** 구성 요소와 필수 종속성을 우선 검토한다. 개별 설치가 어려우면 SDK를 포함한 4.8 Developer Pack을 후보로 둔다. 이 호스트에서 패키지 설치 결과는 미검증이다. 위 검사가 True인지 먼저 확인한다. 런타임이나 Targeting Pack의 존재만으로 판단하지 않는다.
- SDK 확인 후에도 기존 프로세스에는 자동 적용되지 않는다. 별도 재시작 승인과 직전 status 및 list로 대기·실행·미해결 작업이 없는지 확인한 뒤 정상 재시작 절차를 따른다. 시작 시 빌드가 실패하면 빌드 오류를 확인한다. 이후 두 세션에서 아래 결과를 비교한다. `guarded=true`로 어댑터 로드를 확인하고 `can_submit`은 별도로 본다. False가 계속되면 reason과 hint를 확인하고 제출하지 않는다.

### 동일 설치본으로 status만 비교

각 Windows 세션에서 설치 스킬 디렉터리를 작업 위치로 사용한다. 아래 예시는 PowerShell용이다. 원본 예외나 경로, 키를 공유하지 않는다.

```powershell
$py = Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe'
& $py -I -B ./skydive_server.py status | ConvertFrom-Json |
    Select-Object authenticated,ui_access,state,guarded,reason,stage,can_submit
```

read-only Codex에서 거부가 발생하면 그 자리에서 중단한다. 기존 오류의 호출 위치나 진단 지원 설치본의 단계 정보만 기록한다. `client`의 `path.read_bytes()` 실패는 키 파일 읽기, `request`의 `socket.create_connection` 실패는 브로커 연결 단계다. Python 실행 자체가 거부되면 둘과 구분한다. 단계 정보가 없으면 미확정으로 남긴다. 권한 완화나 다른 세션을 통한 작업 대행은 하지 않는다.

## 전담 세션 진단 결과

- Windows 설치본의 skydive_server.py, windows/build.py, SKILL.md 해시는 수정 전 4993e3e와 일치했다.
- 수정한 저장소 클라이언트에서 기존 서버에 status를 호출했다. authenticated=true, guarded=false, can_submit=false, reason=adapter_missing이었다. client_adapter_checks에서 build_script, framework64_csc, ui_automation_core는 true, tlbimp_x64만 false였다. Microsoft SDKs, Windows Kits, Visual Studio 표준 설치 경로에서도 TlbImp.exe가 검색되지 않았다.
- status와 list에서 권한 거부를 session_file, broker_request로 구분하도록 수정했다. 실제 Windows Codex read-only 세션에서 수정본으로 재현하기 전까지 기존 거부 단계는 미확정이다.
- WSL 단위 테스트 65개 중 59개 통과, 6개 건너뜀. Windows 진단 및 패키지 테스트 4개 통과. SDK 설치, 서버 재시작, 권한 변경, 자동 제출과 배포는 수행하지 않았다.

## Windows Codex read-only 재현

수정한 클라이언트를 Windows 임시 폴더에 복사하고 새 Codex read-only 세션에서 status를 한 번 실행했다. state=access_denied, reason=access_denied, stage=session_file, authenticated=false였다. 이 재현에서는 세션 파일 읽기에서 중단되어 브로커 요청 전이었다. SDK 누락과 별개이며 SDK 설치로 이 접근 거부가 해결된다고 볼 수 없다. 권한 변경이나 재시도는 하지 않았다.
