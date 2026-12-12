@echo off
REM Everything is also written to build.log, so a failed build can be read afterwards.
REM (No brackets here: inside a bracketed block %errorlevel% is read before the build runs.)
if "%~1"=="--logged" goto build
call "%~f0" --logged > build.log 2>&1
set NIL_RC=%errorlevel%
type build.log
if not "%NIL_RC%"=="0" exit /b %NIL_RC%
if not exist dist\Nil.exe (echo dist\Nil.exe was not made & exit /b 1)
exit /b 0
:build
REM Builds dist\Nil.exe on Windows.
REM Nil fetches its helper tools itself (adb for Android, smartctl for drive health, iPhone tools).
REM The build puts the current ones inside Nil.exe too, so it works even offline on first start.
python -m pip install -r requirements.txt || exit /b 1
python -m pytest -q tests || exit /b 1
python -m nil.tools tools
python -m PyInstaller --noconfirm --onefile --windowed --name Nil --uac-admin --icon assets\nil.ico ^
  --add-data "ui;ui" --add-data "assets;assets" --add-data "tools;tools" main.py || exit /b 1
copy /y ui\verify.html dist\verify.html >nul
if exist dist\..\dist\nil-boot.iso echo Found nil-boot.iso in dist.

REM Code signing: Windows warns loudly about unsigned apps that ask for administrator rights.
REM Set NIL_SIGN_CERT (path to your .pfx) and NIL_SIGN_PASS to sign automatically.
if defined NIL_SIGN_CERT (
  signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /f "%NIL_SIGN_CERT%" /p "%NIL_SIGN_PASS%" dist\Nil.exe || exit /b 1
  echo Signed dist\Nil.exe
) else (
  echo NOTE: dist\Nil.exe is NOT code-signed. Set NIL_SIGN_CERT to sign it before giving it to anyone.
)
echo.
echo Built dist\Nil.exe   (run "dist\Nil.exe --demo" to try it safely)
