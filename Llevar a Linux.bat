@echo off
cd /d "%~dp0"
echo Armando el paquete de Lena para Linux. Son 1,2 GB, un momento...
"%USERPROFILE%\.lena\venv\Scripts\python" -X utf8 empacar.py
pause
