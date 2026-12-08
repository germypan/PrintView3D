@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Disinstalla_PrintView3D.ps1"
if errorlevel 1 pause

