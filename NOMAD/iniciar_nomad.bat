@echo off
REM Nomad - atalho de inicializacao.
REM -I : Python isolado (ignora variaveis PYTHON* e nao poe pastas do Nomad no sys.path)
REM -B : nunca grava arquivos .pyc
chcp 65001 >nul
cd /d "%~dp0"
if exist "python\python.exe" (
    set "PY=python\python.exe"
) else (
    set "PY=python"
)
"%PY%" -I -B -X utf8 "nomad\inicio.py" %*
echo.
pause
