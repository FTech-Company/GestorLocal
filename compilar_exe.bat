@echo off
setlocal
cd /d "%~dp0"
title Compilar GestorLocal

echo [1/4] Buscando Python 3.11 o superior...
set "PY=py -3"
%PY% -c "pass" >nul 2>&1 || set "PY=python"
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if errorlevel 1 goto sin_python
%PY% -c "import tkinter" >nul 2>&1
if errorlevel 1 goto sin_tkinter

echo [2/4] Preparando el entorno virtual .venv...
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
if errorlevel 1 goto error
set "VPY=.venv\Scripts\python.exe"

echo [3/4] Instalando dependencias (se necesita internet)...
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto error

echo [4/4] Compilando el ejecutable (puede tardar unos minutos)...
set "ICONO="
if exist "icono.ico" set ICONO=--icon "icono.ico" --add-data "icono.ico;."
"%VPY%" -m PyInstaller --noconfirm --clean --onefile --windowed --collect-all customtkinter --collect-all reportlab %ICONO% --name "GestorLocal" main.py
if errorlevel 1 goto error

echo.
echo LISTO. El ejecutable quedo en:
echo   %~dp0dist\GestorLocal.exe
echo.
pause
exit /b 0

:sin_python
echo.
echo No se encontro Python 3.11 o superior.
echo Instalalo desde https://www.python.org/downloads/ marcando "Add python.exe to PATH".
pause
exit /b 1

:sin_tkinter
echo.
echo Tu instalacion de Python no incluye Tkinter.
echo Volve a ejecutar el instalador, elegi Modify y marca "tcl/tk and IDLE".
pause
exit /b 1

:error
echo.
echo Hubo un error. Revisa los mensajes de arriba.
echo Si GestorLocal.exe esta abierto, cerralo y volve a intentar.
pause
exit /b 1

reportlab
