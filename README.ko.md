# skydive-server

Windows에서 [Wangnov Skydive CLI v0.3.0](https://github.com/Wangnov/skydive-cli/releases/tag/v0.3.0)을 공유하는 세션 서버입니다. Python 3.10 이상 표준 라이브러리만 씁니다. upstream 수정, MCP, 서비스 설치와 자동 권한 상승은 없습니다.

## Codex와 Claude Code에 설치하기

[보안 안내](SECURITY.md)를 먼저 확인하세요. Windows 10 22H2 이상 x64, Python 3.10 이상, .NET Framework 4.8과 잠금이 풀린 Skydive 데스크톱이 필요합니다. macOS와 일반 Linux 서버는 지원하지 않습니다.

1. Windows에서 [Skydive CLI v0.3.0](https://github.com/Wangnov/skydive-cli/releases/tag/v0.3.0)의 실행 파일을 검토하고 `$HOME/.local/bin/skydive.exe`에 둡니다. PowerShell에서 `Get-FileHash "$HOME/.local/bin/skydive.exe" -Algorithm SHA256`의 결과가 `3dc872ace7e9eaa71798fb88b631ae658bb73e66e996f807b3610a531729f5c1`와 일치하는지 확인합니다.
2. [uv](https://docs.astral.sh/uv/getting-started/installation/)를 설치합니다. WSL에서 사용하려면 Windows와 WSL 양쪽에 uv가 필요합니다.
3. 검토한 저장소에서 `apm.yml`과 `.apm/skills/skydive-server/SKILL.md`가 있는 루트로 이동합니다. 아래 예시는 APM 0.35.0 기준입니다. APM이 이미 있으면 설치 줄은 생략하세요. 사용자 전역 설치에는 절대 경로를 사용합니다. agent-global-config에서 이미 배포했다면 중복 설치할 필요가 없습니다.

### Windows PowerShell

```powershell
uv tool install apm-cli==0.35.0
apm --version
apm install -g "$($PWD.Path)" --target codex,claude
Test-Path "$HOME/.agents/skills/skydive-server/SKILL.md"
Test-Path "$HOME/.claude/skills/skydive-server/SKILL.md"
```

마지막 두 줄이 모두 `True`이면 기본 경로에 설치된 것입니다.

### WSL

먼저 Windows PowerShell에서 `uv tool install apm-cli==0.35.0`으로 Windows용 Python 환경을 준비합니다. WSL에서 `uv.exe tool dir`와 `wslpath`를 사용할 수 있는지 확인한 뒤 WSL 저장소 루트에서 실행합니다.

```sh
uv tool install apm-cli==0.35.0
apm --version
apm install -g "$PWD" --target codex,claude
ls ~/.agents/skills/skydive-server/SKILL.md ~/.claude/skills/skydive-server/SKILL.md
```

두 파일 경로가 출력되면 소스 스킬 설치가 끝납니다.

## 보호 어댑터 최초 설치

서버 1.4.0은 [Windows CI 실행 51397813657](https://github.com/ch-jwoo/skydive-server/actions/runs/51397813657)에서 검토한 어댑터 1.2.0(프로토콜 2)을 사용합니다. 승인된 배포본이나 CI 아티팩트 안의 `skydive-adapter-1.2.0-win-x64-net48.zip`을 그대로 저장합니다. 실행기는 ZIP과 실행 파일을 각각 소스에 고정한 해시와 대조합니다.

Windows PowerShell에서 검토한 스킬 폴더로 이동해 먼저 `status`를 확인합니다. 오프라인이고 기존 작업과 앞선 시작 시도가 없을 때 다음 명령으로 설치와 시작을 한 번에 처리합니다. Windows UAC는 사용자가 직접 승인합니다.

```powershell
$py = Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe'
$zip = Join-Path $HOME 'Downloads/skydive-adapter-1.2.0-win-x64-net48.zip'
& $py -I ./skydive_server.py start --install-from $zip
```

설치나 복구만 하려면 대신 `& $py -I ./skydive_server.py install-adapter --install-from $zip`을 실행합니다. 서버를 시작하거나 종료하지 않습니다. ZIP 전체와 매니페스트, 실행 파일을 검증한 뒤 `%LOCALAPPDATA%/skydive-server/<sha256>.exe`에 원자적으로 저장합니다. 같은 내용이면 교체하지 않습니다. 기존 세션이 있으면 `start`는 설치 전에 해당 세션을 재사용합니다. 종료가 필요하면 먼저 `status`와 `list`로 작업과 초안을 확인하고 사용자와 협의하세요.

다음 오프라인 시작부터 같은 Windows 계정의 Windows와 WSL에서 `start`만 사용합니다. 동기화와 시작 중 어댑터를 다운로드하지 않습니다. `authenticated=true`, `guarded=true`를 확인한 뒤 `can_submit`을 별도로 확인합니다. 시작 시 `adapter_missing`이나 `adapter_invalid`이면 캐시를 점검하고 일치하는 검토된 ZIP으로만 복구합니다. `package_invalid`나 `adapter_incompatible`이면 릴리스와 Windows x64, .NET Framework 4.8 런타임을 확인합니다. 일반 사용자는 SDK가 필요 없습니다. 거부나 취소 시 중단합니다.

### 개발자와 릴리스 담당자

신뢰하는 로컬 소스에서 `start --build-local`을 명시한 경우에만 해당 실행을 위해 검증한 소스를 빌드합니다. .NET Framework 4.8 SDK의 x64 TlbImp와 Framework64 C# 컴파일러가 필요합니다. 로컬 빌드는 릴리스 고정 해시를 변경하지 않습니다.

별도 검토용 빌드에는 `python -B release_adapter.py --sdk-dir "C:\review\sdk\x64"`로 Microsoft .NET Framework 4.8 SDK x64 `TlbImp.exe` 4.8.3928.0이 있는 절대 경로를 지정할 수 있습니다. 먼저 Microsoft 서명을 확인하세요. 빌드는 `windows/build.py`에 고정된 SHA-256을 대조한 후 해당 파일만 복사합니다. 이 옵션은 `start --build-local`의 SDK 탐색 경로나 설치 승인 절차를 변경하지 않습니다.

1. 소스, 어댑터 버전과 프로토콜, 고정 입력을 검토한 커밋에서 checks 워크플로를 수동 실행합니다. Windows의 `python -B release_adapter.py` 빌드가 성공해야 합니다. 커밋별 CI 아티팩트 안의 ZIP이 검토 후보입니다. 자동 게시는 없습니다.
2. 실행 기록과 커밋, 컴파일 환경, 매니페스트, 라이선스, 바이너리와 두 SHA-256을 독립적으로 검토합니다. 해당 ZIP과 실행 파일의 해시를 `skydive_server.py`의 `PACKAGE_SHA256`, `ADAPTER_SHA256`에 고정합니다. `python -B test_package.py --refresh`와 `python -B -m unittest discover`를 실행하고 SDK 없는 Windows x64에서 설치를 검증합니다. 재빌드 결과가 달라질 수 있으므로 승인한 소스와 함께 검토한 ZIP 원본만 게시합니다.
3. agent-global-config의 고정 커밋과 파일 해시는 최종 소스를 별도 검토한 뒤 갱신합니다. APM과 일반 동기화에 바이너리나 다운로드를 추가하지 않습니다.

## 사용 확인

새 Codex 또는 Claude Code 세션에서 “Skydive로 현재 창 제목만 한 번 확인해 줘”처럼 요청합니다. 실제 요청은 계정 사용량을 소모할 수 있습니다. 설치 자체는 서버를 시작하지 않습니다. 수동 확인은 Windows에서 `python -I ./skydive_server.py status`, WSL에서 `sh ./wsl-client.sh status`를 사용합니다. 꺼져 있으면 `status` 대신 `start`를 실행하고 Windows UAC를 직접 승인합니다.

### [스킬 원문](.apm/skills/skydive-server/SKILL.md) 한국어 해석

Windows와 WSL에서 화면을 조작할 때는 사용자가 다른 도구를 지정하지 않았다면 Computer Use보다 Skydive를 먼저 사용합니다.

스킬 폴더에서 상태를 확인합니다.

- WSL — `sh ./wsl-client.sh status`
- Windows PowerShell — `& (Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe') -I ./skydive_server.py status`

필요에 따라 위 명령의 `status`를 바꿔 실행합니다.

Windows와 WSL 클라이언트에서 `status`와 `list`가 `state=access_denied`를 반환하면 `stage`로 거부된 단계를 확인합니다. `session_file`은 세션 파일 읽기, `broker_request`는 서버 요청 단계입니다. 권한 변경, 서버 시작, 재시도 없이 중단합니다.

`status`의 사유가 `adapter_missing`이면 `client_adapter_checks`에서 현재 클라이언트의 빌드 조건을 확인합니다. `tlbimp_x64=false`는 Program Files (x86) 아래 `Microsoft SDKs/Windows/v10.0A/bin/NETFX 4.8 Tools/x64/TlbImp.exe`에서 .NET Framework 4.8 SDK 도구를 찾지 못했다는 뜻입니다. 실행 중인 서버의 모드는 유지됩니다. 재시작은 기존 작업을 모두 확인한 뒤 사용자와 협의합니다.

세션 키 없음(`missing_session_key`)만으로 이전 UAC 취소 여부는 알 수 없습니다. 이미 시작을 시도했다면 다시 실행하지 말고 당시 `start`의 JSON을 확인합니다. `start_failed`에서 `elevation_cancelled`는 Windows 취소 코드 1223, `access_denied`는 접근 거부입니다. 둘 다 우회 없이 중단합니다. `launch_failed`는 Windows Python과 실행 파일 접근 권한을 점검합니다. `startup_unconfirmed`이면 재실행 없이 `status`만 한 번 확인하고 미해결 시 포트 47826과 기존 작업을 확인합니다.

1. 작업 제출 전 `status` 또는 `list`가 세션 키 없음이나 연결 거부(WinError 10061)로 `state=offline`을 반환하면 허용된 경우 다른 도구로 전환하기 전에 `start`를 한 번 실행합니다. Windows UAC는 사용자만 승인합니다. 거부·취소 시 우회하거나 재시도하지 않고 중단합니다. 사용 중, 시간 초과, 인증 오류는 기동 사유가 아닙니다.
2. 기동 결과와 기존 미완료 작업을 확인하고 요청을 받을 수 있으면 `submit "요청 내용"`으로 한 번 제출하고 결과를 기다린 뒤 실제로 요청이 처리됐는지 확인합니다.
3. 기동이 불가능하거나 실패하고 미전송이 확실하면 원인을 알리고 허용된 Computer Use로 이어갑니다. 사용자가 도구를 제한하거나 접근을 거부했다면 그 결정을 따릅니다.
4. 전송 여부가 불확실하면 ID가 있을 때 `result ID`를 조회하고 대상 상태를 확인합니다. 이미 실행됐을 수 있는 작업은 반복하지 않습니다.

## 포그라운드에서 수동 실행

Windows x64의 같은 사용자 계정에 검증한 skydive.exe를 홈의 .local/bin에 설치합니다. 공식 앱을 열고 민감한 창과 초안을 정리합니다. PowerShell 7에서 저장소 루트로 이동합니다. 아래 예시는 uv로 설치한 APM Python을 사용합니다.

```powershell
$python = Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe'
& $python -I ./skydive_server.py serve
```

다른 Windows 터미널에서 같은 Python 변수를 지정하고 확인합니다.

```powershell
& $python -I ./skydive_server.py list
& $python -I ./skydive_server.py status
```

WSL에서는 명시적 Windows 연동으로 `sh ./wsl-client.sh list`와 `sh ./wsl-client.sh status`를 사용합니다. wslpath, PATH의 uv.exe와 Windows uv APM Python이 필요합니다. Linux 서버와 macOS는 지원하지 않습니다.

진단은 can_submit이 true일 때만 실행합니다. 사용자 허가 후 한 번만 `sh ./wsl-client.sh run check`를 실행하면 계정 사용량이 발생할 수 있습니다. state=result, request_matched=true, text=SKY-SERVER-7391을 모두 확인합니다. Windows에서도 같은 인수를 씁니다. access_denied이면 자동 제출을 중단합니다. 일반 권한 서버도 동일한 Windows 접근 제한을 받습니다. 권한이 필요한 경우 사용자가 직접 검토하고 승인한 신뢰 가능한 Windows 로컬 복사본과 인터프리터만 사용합니다. 에이전트가 수정 가능한 체크아웃을 관리자 권한으로 실행하지 마세요.

## 공유와 종료

Windows 127.0.0.1:47826에서 한 번에 한 요청만 처리합니다. Windows 사용자 프로필의 LOCALAPPDATA/skydive-server.session에 매번 새 임시 키를 만들고 정상 종료 시 제거합니다. 사용자 전용 ACL이 적용된 기본 로컬 프로필에서만 사용하세요. 키에 접근 가능한 모든 프로세스가 작업을 실행하고 결과를 읽을 수 있습니다. Orca 전용 인증이나 세션 간 결과 격리는 제공하지 않습니다. HMAC으로 요청과 응답을 인증하며 본문은 암호화하지 않습니다. 원격 공개나 포트 전달을 하지 마세요. 중단 후 파일이 남아도 직접 삭제하지 마세요.

실패나 시간 초과 후 자동 재시도하지 않습니다. 연결이 끊겨도 이미 보낸 작업은 실행될 수 있습니다. 같은 세션에서 `result ID`로 확인합니다. 불확실한 제출 후에는 일치하는 결과를 확인할 때까지 추가 제출이 잠깁니다. ID가 없으면 직접 앱을 확인합니다. 서버 종료로 이미 제출된 작업이 취소되지는 않습니다. 앱에서 직접 중지합니다.

`python test_server.py`는 실제 데스크톱을 조작하지 않고 인증, 직렬화, 승인 범위와 제출 잠금을 검사합니다.

## 관리자 백그라운드 세션

검토한 복사본에서 아래 명령 하나로 시작합니다. Windows에서 표시하는 UAC는 사용자만 승인합니다. 관리자 PowerShell을 따로 열 필요가 없습니다. 작업 스케줄러, 서비스, 자동 시작이나 UAC 정책 변경은 없습니다.

- WSL에서 `sh ./wsl-client.sh start`
- Windows PowerShell에서 `& (Join-Path (uv tool dir) 'apm-cli/Scripts/python.exe') -I ./skydive_server.py start`

시작하면 모든 인증된 세션에서 바로 새 요청을 받을 수 있습니다. 시작 자체는 작업을 제출하지 않습니다. 같은 사용자 프로필에서 키를 읽을 수 있는 모든 프로그램이 작업을 요청하거나 서버를 중지할 수 있습니다.

승인 후 동일 계정의 Python에서 시작 시점의 서버 코드 해시를 재검사하고 백그라운드로 실행합니다. 이 검사는 시작 전 수정된 소스나 인터프리터의 신뢰를 보장하지 않습니다. 신뢰할 수 있는 Windows Python과 검토한 배포본을 사용하세요. 기존 세션이 있으면 새로 상승시키지 않고 상태를 반환합니다. `elevated=true`와 `ready=true`를 각각 확인하세요. 승인 거절이나 시간 초과 후 자동 재시도하지 않습니다.

시작 명령의 start 대신 status, list, stop을 사용합니다. 명령 실행 창을 닫아도 백그라운드 세션은 유지되므로 사용 후 반드시 stop으로 종료합니다. stop은 실행 중인 CLI 요청이 끝나야 처리됩니다.

WSL 클라이언트는 Windows Python을 직접 호출합니다. PowerShell을 열지 않습니다. 관리자 승인은 서버가 없을 때 사용자가 명시적으로 요청한 start에서만 요청합니다. run, list, status, result, stop은 서버를 시작하지 않습니다.

## 작업 제출

```sh
sh ./wsl-client.sh status
sh ./wsl-client.sh submit 'Return exactly SKY-EXAMPLE. Do not open or change anything.'
```

유휴 상태에서는 can_submit=true를 확인합니다. 다른 세션이 작업 중이면 state=busy, running=true, accepting=true일 때 대기열에 제출할 수 있습니다. submit은 이름을 등록하지 않고 한 줄 요청을 기존 Skydive CLI에 한 인자로 전달합니다. 앞뒤 공백이나 선행 하이픈 없이 최대 800 UTF-16 단위까지 허용합니다. 작업마다 셸을 실행하거나 권한을 요청하지 않습니다. 성공 여부는 state=result, request_matched=true와 실제 결과로 확인합니다. 불확실하면 같은 ID로 result를 조회하고 다시 제출하지 않습니다.

세션 키를 읽을 수 있는 같은 계정의 프로그램도 임의의 Skydive 작업을 요청할 수 있습니다. Orca 전용 인증은 없습니다. 서버는 내용을 심사하지 않습니다. 민감한 창을 숨기고 신뢰하는 로컬 환경에서만 사용하며 작업이 끝나면 stop으로 종료하세요. 요청은 명령줄과 앱 기록에 남을 수 있습니다.

## Windows 초안 보호와 자동 제출

일반 `start`는 설치한 어댑터를 관리자 승인 전과 서버 실행 시 확인하고, 호출할 때마다 SHA-256을 대조합니다. 보호 기능이 없는 기존 CLI 방식은 별도 전경 실행인 `serve`에서 사용합니다. `start`가 이 방식으로 자동 전환하지 않습니다.

- 준비된 입력창의 `submission_mode=invoke`는 같은 창에서 전송 버튼 하나를 확인했다는 뜻입니다. 키보드 포커스를 요청하지 않고 UI 자동화로 값을 넣고 버튼을 한 번 호출합니다. 앱 자체가 포커스를 바꿀 수 있습니다. 호출 결과가 불명확하면 Enter를 추가로 보내지 않고 원래 티켓만 조회합니다.
- `submission_mode=idle_focus`이면 포커스를 확인한 뒤 해당 앱에만 Enter를 전달합니다. 앱 열기, 패널 펼치기, 포커스가 필요한 제출은 각각 최대 10초 동안 3초 연속 입력이 없는 시점을 기다립니다. `user_active`가 반환되면 자동 재시도하지 않습니다. 값을 넣은 후 입력이 재개되면 현재 입력을 보존하고 티켓을 확인하세요. 전송 후 새 입력이 없고 Skydive가 여전히 전경에 있으며 원래 창이 유효할 때만 포커스 복귀를 시도합니다. Windows가 이를 허용하지 않을 수 있습니다.
- 전송하지 못한 것이 확실하면 동일한 입력창에서 요청 전체 해시를 두 번 대조해 자기 초안만 지웁니다. 기본 제출 성공 후에는 입력창을 다시 수정하지 않습니다. 다른 초안이나 수정된 내용은 보존합니다. 전송이 불확실하면 잠금을 유지하고 result ID로만 조회합니다. not_sent는 전송 전 실패입니다.
- 이전 서버의 미전송 초안 복구가 필요한 경우에만 시작할 때 --discard ID로 해당 티켓을 명시합니다. 같은 프로필에서 제출 기록이 없고 전체 문장이 일치해야 비웁니다. 키를 전역으로 보내거나 입력창을 무조건 지우지 않습니다.
- windows/Native.cs, TaskStore.cs, Ticket.cs 및 수정한 Client.cs는 Wangnov/skydive-cli v0.3.0 커밋 e05e76bd8ad1e4aeedc973cbb2748b1545a4ad5f의 MIT 라이선스 코드입니다. windows/LICENSE.Wangnov를 함께 배포합니다. 원본 CLI의 티켓과 저장소 형식에 의존하므로 버전 변경 시 검증합니다.

## 공개 배포판 보안

OpenAI 또는 Wangnov가 지원하거나 인증한 제품이 아닌 독립 프로젝트입니다. 공식 API를 사용하지 않습니다. 이용자는 자신의 계정 약관과 허용된 작업 범위를 확인해야 합니다. [보안 안내](SECURITY.md)와 [라이선스](LICENSE)를 먼저 읽으세요.

초기 공개판은 상호 인증을 사용하므로 이전 서버를 기존 클라이언트로 종료한 뒤 새 버전을 시작합니다. 키 파일에는 현재 Windows 사용자 전용 ACL을 설정합니다. 같은 사용자 프로세스 간 격리는 제공하지 않습니다. 기본값은 `--idle-seconds 0`이며 유휴 상태에서도 `stop`을 요청할 때까지 서버를 유지합니다. 자동 종료가 필요하면 `start --idle-seconds 600`처럼 60~86400초를 지정합니다. 작업이나 복원 처리가 끝나면 시간을 초기화하며 조회는 시간을 연장하지 않습니다. 설정은 다음 시작부터 적용됩니다.

실행마다 `%LOCALAPPDATA%\skydive-server-*.log`에 시작 시각과 종료 사유를 UTC 기준으로 기록합니다. 최근 32회 실행분만 보관합니다(각 최대 512바이트). 시작 시 Windows 작업 그룹에 속해 있으면 허용되는 경우 그룹에서 분리해 실행합니다. 로그의 `launch`는 실행 방식, `in_job`은 실제 그룹 소속 여부입니다. 분리가 거부되면 기존 방식으로 계속 실행하고 `fallback_오류번호`를 기록합니다. `start`로 실행하면 별도 Windows 프로세스가 `process_exit`에 종료 코드를 10진수와 16진수로 기록합니다. 그 앞에 서버의 `exit` 기록이 없으면 코드가 0이어도 종료 처리가 중단됐을 수 있습니다. 코드만으로 종료 주체를 알 수는 없습니다. 두 프로세스가 함께 종료되거나 Windows가 종료되면 기록이 누락될 수 있습니다. 로그를 쓸 수 없어도 서버는 계속 실행됩니다.

guarded=true에서 표준 입력은 UTF-8 한 줄을 받습니다. WSL에서는 `sh ./wsl-client.sh submit --stdin < request.txt`를 사용합니다. 기밀은 전송하지 마세요. 비공개 키, 티켓, 사용자 작업 내용과 실행 로그를 저장소나 이슈에 올리지 않습니다.

[GitHub Actions](.github/workflows/checks.yml)는 푸시와 풀 리퀘스트마다 Windows 및 Linux 테스트와 Gitleaks 이력 검사를 실행합니다.

## 연결 상태와 입력창 복구

평소에는 `sh ./wsl-client.sh status`로 확인하고 오프라인일 때만 `start`를 한 번 실행한 뒤 `submit "요청 내용"`을 한 번 사용합니다. `authenticated`는 서버 인증, `ui_access`는 앱의 Windows UIAccess 토큰, `composer`는 입력창 탐색 결과입니다. `accepting`은 대기열 접수 여부입니다. 즉시 제출 가능 여부는 외부 CLI의 `ready`와 별도로 `can_submit`에 표시합니다.

보호 모드의 `submit`은 입력창이 일시적으로 사라졌을 때 티켓 생성 전에 상태를 다시 확인합니다. 작업 표시줄용 창만 보이면 공식 Skydive 앱을 활성화하고, 알려진 펼치기 버튼만 확인되면 패널을 엽니다. 각 동작은 요청당 최대 한 번입니다. 기존 작업, 초안, 접근 제한이나 모호한 대상이 확인되면 임의로 조작하지 않습니다.

- `status`는 화면을 바꾸지 않습니다. `reason`과 한국어 `hint`를 확인하세요. `composer_missing`은 입력창을 찾지 못한 상태이고 `unrecognized_editor`는 다른 입력란만 보인다는 뜻입니다. UI 변경 여부는 별도로 확인해야 합니다.
- 인수 없는 `prepare`는 제출 없이 복구만 시도합니다. `wait`는 화면을 조작하지 않고 기다립니다. 둘 다 `can_submit=true`일 때만 종료 코드 0입니다. 재확인 시간은 약 5초이며 개별 호출 시간과 `wait`의 서버 사용 중 대기(최대 5초)는 별도입니다. 외부 skydive.exe의 동명 명령과 용도가 다릅니다.
- `not_ready`와 `submitted=false`이면 해당 요청은 전달되지 않았습니다. 연결 단절이나 미확정 상태에서는 재제출하지 마세요. `legacy_server`이면 기존 작업과 다른 세션을 확인하고 모두 끝난 뒤 이전 서버를 종료하고 업데이트된 패키지에서 시작하세요.

## 전송하지 않고 UI Automation 확인하기

독립 검토와 별도 승인을 거친 1.3.1 후보 서버와 어댑터를 함께 사용해야 합니다. 배포 해시는 1.2.0 그대로입니다. 구 서버는 `denied`, 새 서버와 구 어댑터 조합은 `legacy_adapter`를 반환할 수 있습니다. 거부 시 중단하세요.

승인 후 WSL에서 `sh ./wsl-client.sh diagnose`로 현재 패널만 읽습니다. 창 활성화, 패널 확장, 입력, 전송, 티켓 생성은 하지 않습니다. `before`의 `editor`, `value_pattern`, `hidden_edits`, `other_edit`로 편집기 노출과 필터 결과를 확인하세요. `id_only`, `name_only`는 부분 일치 수이고 `send`, `enabled`, `invoke`, `direct`는 현재 버튼과 일반 전송 조건입니다. 두 탐색은 원자적이지 않으며 패턴 노출만으로 쓰기나 전송 성공을 입증할 수 없습니다.

입력 감지, 포커스 변경 또는 확인 불가, 거부, 시간 초과, 연결 단절 시 즉시 중단하세요. 약 15ms 간격의 표본은 짧은 전환을 놓칠 수 있습니다. 동시 타이핑 보존은 검증되지 않았습니다. 값 비교와 변경을 원자적으로 수행할 수 없어 `diagnose-write`는 비활성화했습니다. 1.3.0 시험본은 사용하지 마세요. 미확인 작업이 있으면 재시도, 삭제, 제출을 중단하세요. 테스트용 원자적 처리 모형도 시도 전에 세션 옆에 `skydive-server.diagnostic-pending`을 남깁니다. 서버가 완전히 종료된 후 사용자가 편집기와 대기 작업을 직접 확인하고 명시적으로 승인할 때까지 이 파일을 보존하세요. 자동 해제는 없습니다.

## 초안이 있는 경우

status의 can_submit을 확인합니다. guarded=true이면 기존 CLI가 초안 때문에 ready=false를 반환하더라도 유휴 상태에서 변경 없는 텍스트를 보관하고 새 요청만 전송할 수 있습니다. 패널을 펼친 뒤 처음 보이는 초안에도 같은 기준을 적용합니다. `status`, `wait`, `prepare`는 입력을 바꾸지 않습니다. 제출할 때만 입력창과 내용이 그대로인지 재확인한 뒤 기존 텍스트 전체를 새 요청으로 교체해 한 번 전송합니다. 원문은 티켓별로 Windows DPAPI로 암호화해 로컬에 보관합니다. 기본 `submit` 성공을 해당 티켓과 대조하면 입력창에는 손대지 않고 검증한 백업만 삭제합니다(`draft_cleanup=discarded`, 백업이 없으면 `no_backup`). 이전 초안은 복원하지 않습니다. 전송 여부가 불명확하면 백업과 잠금을 유지합니다. 실패가 확인된 경우에는 새 입력을 보호하며 기존 복원 절차를 따릅니다. 서식, 선택 범위와 첨부 파일은 보장하지 않습니다. 제출 중에는 입력창 편집을 피하세요.

첫 입력 전 `draft_text_changed`는 같은 편집 요소에서 값이 달라졌다는 뜻입니다. 변경 주체는 알 수 없습니다. `editor_collapsed`, `editor_replaced`, `editor_unavailable`, `editor_busy`는 각각 패널 접힘, 편집 요소 교체, 편집 불가, 작업 중을 나타냅니다. 이전 `draft_changed`만으로는 이를 구별할 수 없습니다. 새 입력을 보존하고 자동으로 재시도하지 마세요. `queue_wait_ms`에는 어댑터 전송 시간이 포함되지 않습니다.

작업 중 다른 문장이 생기면 덮어쓰지 않습니다. restore_pending이나 비정상 종료 후에는 원래 티켓의 전송 상태를 확인하고 미결 작업을 해소한 뒤 빈 입력창에서 restore ID로 복원합니다. 이 명령은 전송하지 않습니다. 보호 모드가 없으면 기존처럼 초안을 유지하고 작업을 거부합니다.

run check-draft는 무해한 응답 테스트 한 건을 실행합니다. 빈 창이면 테스트 초안을 넣고 복원 확인 후 그 문장만 정리합니다. 기존 초안이 있으면 해당 원문을 복원합니다. draft_cleanup에서 restored 또는 test_restored_and_cleared를 확인합니다.

## 여러 세션에서 쓰고 제때 끝내기

1. `sh ./wsl-client.sh start`로 서버를 실행합니다. Windows UI 어댑터가 있으면 기본적으로 5초마다 활동을 확인합니다. `start --activity-timeout 180 --activity-check-interval 5`로 시간을 지정하고 `--activity-timeout 0`으로 앱 자동 중지를 끕니다. 변경한 설정은 다음 시작부터 적용됩니다. 어댑터가 없는 경우와 일반 `serve` 실행에서는 자동으로 앱을 제어하지 않습니다.
   - 새 작업, 명령·결과 기록, 사용자 입력 기록, 서버 작업, 마이크 소리가 감지되면 시간을 다시 셉니다. 내부 reasoning만으로는 연장하지 않습니다. 직접 연 세션도 대상입니다. 진행·대기·미확정 작업, 미완료 작업 기록, 초안이 있거나 상태가 불확실하면 중지를 보류합니다.
   - 음성 세션에서는 Windows의 마이크 사용 기록과 실제 입력 세션 소유자를 대조합니다. 측정 구간에 입력 크기가 두 번 이상 2%를 넘거나 같으면 소리로 간주합니다. 녹음하지 않습니다. 주변 소음이 시간을 연장하거나 작은 목소리를 놓칠 수 있습니다. 무음과 작업 부재가 3분 이어지면 Stop을 한 번 요청하고 마이크 종료를 최대 세 번 확인합니다. Skydive가 마이크를 수신하는 동안에만 시간을 셉니다. 수신이 꺼지면 타이머를 초기화하고 창을 그대로 둡니다. 서버는 창을 닫거나 앱을 강제 종료하지 않습니다. 창이 숨겨졌거나 최소화되면 상태를 확인할 수 없어 중지를 보류할 수 있습니다. 실제 과금 중단은 확인할 수 없습니다.
   - `%LOCALAPPDATA%\skydive-activity.log`는 최대 1MiB이며 UTC 시각과 이벤트, 반복 횟수를 기록합니다. `halt_confirmed`는 중지 요청 후 마이크 종료 확인, `microphone_off`는 Skydive 마이크 수신 꺼짐, `*_unconfirmed`는 미확인, `protected_*`는 보호 사유입니다. 작업 내용, 식별자, 음성은 저장하지 않습니다.
2. 요청에 종료 조건을 넣으세요. 예를 들어 “현재 창 제목을 한 번 읽고 답한 뒤 즉시 종료해. 추가 감시나 반복은 하지 마.”처럼 범위와 횟수를 정합니다.
3. 세션마다 한 번만 제출하고 연결을 유지하세요. 인증 후 대기열에 들어간 순서대로 하나씩 실행합니다. Windows 클라이언트의 `queue` 또는 WSL의 `sh ./wsl-client.sh queue`로 실행 여부와 대기 건수를 봅니다. 최대 16건 대기하며 15분을 넘기면 미제출로 반환합니다. 대기 중 연결이 끊긴 요청은 건너뜁니다.
4. 각 연결에 결과와 request_id, queue_wait_ms를 돌려줍니다. 결과가 확인되면 바로 보고하고 감시를 끝내세요. 같은 티켓에서 새 진행 신호가 관찰될 때마다 3분 대기를 다시 시작합니다. 개별 CLI 호출 때문에 더 걸릴 수 있습니다. 미확정이면 원래 세션에 상태와 가능한 경우 티켓을 알리고 재제출하지 마세요. 후속 제출은 보류되며 `result ID`로 확인합니다.
5. 앱이 계속 실행 중인데 3분 이상 진전이 없다면 사용자가 해당 작업을 확인하고 앱에서 직접 중지하세요. 서버의 유휴 만료나 `stop`은 앱 작업을 취소하거나 사용량 중단을 보장하지 않습니다. 다른 세션이 없고 running=false, queued=0일 때만 서버를 종료하세요. 강제로 stop을 요청하면 대기 건은 제출하지 않습니다.

보호 모드에서는 요청 해시와 제출 정보를 확인한 작업에 한해 로컬 작업 기록의 이벤트 수와 개정 번호를 읽기 전용으로 집계합니다. 명령, 실행 결과, 추론 이벤트의 집계가 이전 최댓값보다 증가하면 대기를 연장합니다. 이벤트 본문은 반환하거나 기록하지 않습니다. 단순 working 표시, 다른 작업, 상태 조회는 연장 사유가 아닙니다. progress_updates는 증가를 관측한 횟수입니다.

어댑터가 없거나 기록을 읽을 수 없으면 마지막 관측 시점(없으면 제출 시도)부터 약 3분 후 idle_timeout=true로 미확정 결과를 반환합니다. 긴 단일 명령처럼 중간 기록이 없는 작업도 해당합니다. 이는 앱 중지와 별개이며 대기열 15분 제한과 서버의 --idle-seconds 설정은 그대로입니다.

## APM 패키지 관리

사용 지침은 `.apm/skills/skydive-server/SKILL.md`에서 수정합니다. 서버 코드나 배포 파일을 수정하면 `python -B test_package.py --refresh`로 패키지 사본을 갱신하고 `python -B -m unittest discover`로 확인합니다.

## 시작 문제 해결

`start`는 인증된 서버를 재사용합니다. 기존 키가 있어도 연결이 거부되고 포트가 비었으면 새 서버가 포트를 확보한 뒤 키를 교체합니다. 동시 시작, 인증 실패, 불완전한 파일이나 포트 충돌이 감지되면 상태와 47826 포트의 소유자를 확인합니다. 이전 세션에서 미확정인 작업은 앱에서 확인하고 재전송하지 마세요.
