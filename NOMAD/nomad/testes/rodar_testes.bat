@echo off
REM Roda todos os testes do Nomad. Os testes de Windows real so rodam aqui (no Windows).
REM -B: nao grava arquivos .pyc (eles quebrariam a verificacao de integridade).
chcp 65001 >nul
set PYTHONDONTWRITEBYTECODE=1
cd /d "%~dp0..\.."
if exist "python\python.exe" (
    set "PY=python\python.exe"
) else (
    set "PY=python"
)
"%PY%" -B -m unittest discover -s nomad\testes -t . -v
echo.
pause
