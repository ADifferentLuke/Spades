@echo off
rem Double-click this file in File Explorer to start the call agent and open it in your browser.
rem Leave the window it opens running while you use the page; close it to stop.
setlocal
title Call agent
cd /d "%~dp0" || (echo Couldn't open this folder. & pause & exit /b 1)

rem Keep a private Python environment in .venv with the one library we use: keyring, which
rem stores your API keys encrypted in Windows Credential Manager. If it can't be installed,
rem the app still runs and saves keys in a .env file instead (and tries again next launch).
set "VENV_PY=.venv\Scripts\python.exe"
"%VENV_PY%" -c "import keyring" >nul 2>&1 && goto :run

echo Setting up (first run only, takes a few seconds)...
if exist "%VENV_PY%" goto :install
call :find_python
if not defined PY goto :no_python
%PY% -m venv .venv
if errorlevel 1 goto :run

:install
"%VENV_PY%" -m pip install --quiet --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Couldn't install keyring; keys will be saved in .env for now.
) else (
  echo Done.
)

:run
if exist "%VENV_PY%" (
  "%VENV_PY%" webui.py
  goto :done
)
if not defined PY call :find_python
if not defined PY goto :no_python
%PY% webui.py

:done
rem Keep the window open if the app stopped with an error, so you can read it.
if errorlevel 1 pause
exit /b

rem Find Python 3.10 or newer: the "py" launcher from python.org first, then "python" on PATH.
:find_python
set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=py -3" && exit /b 0
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set "PY=python" && exit /b 0
exit /b 1

:no_python
echo.
echo The call agent needs Python 3.10 or newer, and it isn't installed yet.
echo Get it from https://www.python.org/downloads/ and, on the installer's first screen,
echo tick "Add python.exe to PATH". Then double-click this file again.
echo.
pause
exit /b 1
