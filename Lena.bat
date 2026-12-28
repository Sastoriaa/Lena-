@echo off
cd /d "%~dp0"
set "LENA=%USERPROFILE%\.lena"
if not exist "%LENA%\venv\Lib\site-packages\claude_agent_sdk" (
  echo Instalando las librerias, solo la primera vez. Puede tardar varios minutos...
  py -3 -m venv "%LENA%\venv" || goto error
  "%LENA%\venv\Scripts\python" -m pip install -q -r requirements.txt || goto error
)
"%LENA%\venv\Scripts\python" modelos.py || goto error
start "" "%LENA%\venv\Scripts\pythonw.exe" lena.py
goto :eof
:error
echo No se pudo preparar. Revisa que Python 3.12 o mas nuevo este instalado y que haya internet.
pause
