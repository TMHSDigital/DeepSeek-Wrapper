@echo off
rem Starts the chat page and opens it in your browser. Double-click it, or make a shortcut to it.
rem Options are passed on, for example: "DeepSeek Chat.cmd" --port 9000
setlocal EnableExtensions DisableDelayedExpansion
title DeepSeek Chat
set "PYTHONDONTWRITEBYTECODE=1"
set "BASE="

if not exist "%~dp0scripts\launch_chat.py" goto moved
pushd "%~dp0" || goto moved

echo Starting the chat...
rem Try each Python until one can really run the chat.
call :try ".venv-chat\Scripts\python.exe" %*
if not errorlevel 3 goto end
call :try ".venv\Scripts\python.exe" %*
if not errorlevel 3 goto end
call :try "venv\Scripts\python.exe" %*
if not errorlevel 3 goto end
call :try "python.exe" %*
if not errorlevel 3 goto end
for %%V in (3 3.14 3.13 3.12 3.11 3.10) do (
    call :trypy %%V %*
    if not errorlevel 3 goto end
)

echo.
if not defined BASE goto nopython
echo Python is installed, but it lacks some parts the chat needs.
echo They can be downloaded into a new folder named .venv-chat, next to this file.
echo Nothing else on this computer is changed.
echo.
set "ANSWER="
set /p "ANSWER=Download and install them now? Type Y or N, then Enter: "
if /i not "%ANSWER%"=="Y" goto declined
echo.
echo Installing. This can take a few minutes.
%BASE% -m venv .venv-chat || goto installfailed
".venv-chat\Scripts\python.exe" -m pip install --quiet --disable-pip-version-check -e ".[web,files]" || goto installfailed
call :try ".venv-chat\Scripts\python.exe" %*
if not errorlevel 3 goto end
goto installfailed

rem Returns 3 when this Python is missing, too old or cannot run the chat.
:try
set "EXE=%~1"
"%EXE%" -c "import sys, venv; sys.exit(sys.version_info[:2] < (3, 10))" >nul 2>&1
if %errorlevel% neq 0 exit /b 3
if /i "%EXE%"=="python.exe" if not defined BASE set "BASE=python.exe"
shift
"%EXE%" "scripts\launch_chat.py" %1 %2
exit /b %errorlevel%

:trypy
py -%1 -c "import sys, venv; sys.exit(sys.version_info[:2] < (3, 10))" >nul 2>&1
if %errorlevel% neq 0 exit /b 3
if not defined BASE set "BASE=py -%1"
py -%1 "scripts\launch_chat.py" %2 %3
exit /b %errorlevel%

:moved
echo This file has to stay in the DeepSeek-Wrapper folder.
echo To start the chat from the desktop, right-click the original file and
echo choose "Show more options", "Send to", "Desktop (create shortcut)".
goto failed

:nopython
echo The chat needs Python 3.10 or newer, and none was found.
echo.
echo 1. Download it from https://www.python.org/downloads/
echo 2. In its installer, tick "Add python.exe to PATH".
echo 3. Start this file again.
goto failed

:declined
echo.
echo Nothing was installed. Start this file again if you change your mind.
goto failed

:installfailed
echo.
echo The installation did not work. Check your internet connection, delete the
echo folder .venv-chat next to this file, and start this file again.
goto failed

:end
if %errorlevel% neq 0 goto failed
exit /b 0

:failed
echo.
echo Press any key to close this window.
pause >nul
exit /b 1
