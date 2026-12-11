@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dpn0.ps1" %*
set "SM_RESULT=%ERRORLEVEL%"
if not "%~1"=="" exit /b %SM_RESULT%
echo.
echo Pressione qualquer tecla para fechar.
pause >nul
exit /b %SM_RESULT%
