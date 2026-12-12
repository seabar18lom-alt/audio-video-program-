# Windows 배치 파일 · requirements 인코딩 오류 수정

2026-12-12. 한국어 Windows(`cmd.exe` · cp949)에서 첫 설치와 실행이 실패하던 두 오류를 고쳤습니다. **파이썬 코드(`lyricsync/`, `main.py`, `tests/`)는 바꾸지 않았습니다.**

## 1. `requirements-ai.txt` — pip의 UnicodeDecodeError

- 증상: `install_ai.bat`이 `pip install -r requirements-ai.txt`에서
  `UnicodeDecodeError: 'cp949' codec can't decode byte 0xec in position 21`로 중단.
- 원인: 주석 두 줄이 UTF-8 한글이었고, pip는 requirements 파일을 BOM이 없으면 로캘 인코딩(한국어 Windows = cp949)으로 읽습니다.
- 수정: 주석을 영문 ASCII로 바꿨습니다. 파일 맨 위에 "ASCII만 쓸 것"이라는 주석을 남겨 같은 실수가 반복되지 않게 했습니다.

## 2. `run.bat` — cmd.exe가 한글 메시지를 잘못 나눔

- 증상: `Run "처음 설치 및 실행.bat" once first.` 줄에서 `'0"'은(는) 내부 또는 외부 명령...`, `'t'은(는) 내부 또는 외부 명령...` 오류로 종료.
- 원인: 배치 본문의 UTF-8 한글 바이트를 cp949로 읽으면 `ec b2 98 ec 9d 8c ...` 같은 배열이 여러 지점에서 잘못된 멀티바이트 시퀀스가 됩니다(position 7에서 이미 무효). 그러면 인용부호와 `&`의 경계가 밀려 `echo` 인자가 여러 명령으로 쪼개집니다.
- 수정: 메시지를 모두 영문으로 바꾸고, 한글 파일명을 문자열로 쓰지 않습니다. 안내는 `setup_and_run.bat`(새 영문 이름)으로 합니다.

## 3. 배치 파일 공통

- 8개 `.bat`(`run`, `install_ui`, `install_ai`, `diagnose`, `run_tests`, `run_using_v01`, `setup_and_run`, `처음 설치 및 실행`) 본문을 **ASCII만**으로 다시 썼습니다.
- 줄바꿈을 **CRLF**로 통일했습니다. `run.bat` · `install_ui.bat` · `install_ai.bat`은 LF였습니다.
- 파이썬·pip 호출 앞에 `set "PYTHONUTF8=1"`을 넣었습니다. pip가 UTF-8 requirements를 읽고, 파이썬이 cp949 콘솔에서 한글 출력 때문에 `UnicodeEncodeError`로 죽지 않습니다. 콘솔에 출력하는 배치(`run`, `setup_and_run`, `diagnose`, `run_tests`, `run_using_v01`)는 `chcp 65001 >nul`도 함께 씁니다(본문이 ASCII라 이 줄이 파싱을 깨뜨리지 않습니다).
- `if (...) ( ... )` 중첩 대신 `goto` 레이블 평면 구조로 바꿔, cmd 파서가 괄호 블록에서 어긋날 여지를 줄였습니다.
- 실패 안내를 원인별로 나눴습니다: Python 3.11 없음 / `.venv` 생성 실패 / UI 설치 실패 / AI 설치 실패. 실패해도 UI가 준비된 경우에는 앱을 바로 실행합니다.
- `setup_and_run.bat`를 새로 추가했습니다. `처음 설치 및 실행.bat`은 그 파일을 `call`하는 한 줄 래퍼로 남겨, 기존 바로가기와 `README-START.txt` 안내가 그대로 동작합니다.
- `.gitattributes`에 `*.bat -text`를 넣어 앞으로 git이 CRLF를 LF로 바꿔 저장하지 않게 했습니다.

## 검증

자세한 기록은 `TEST_RESULTS.md`의 "Windows 배치 · requirements 인코딩 수정 검증" 절에 있습니다. 요약하면 원 오류 재현 → 수정 후 cp949·utf-8 모두에서 읽힘, 8개 배치 ASCII/CRLF/레이블 정적 검사 통과, 단위 테스트는 수정 전후 동일(107개 중 실패 1개, 기존 QMediaPlayer 환경 문제)입니다. **실제 Windows cmd.exe 실행은 검증하지 못했습니다.**
