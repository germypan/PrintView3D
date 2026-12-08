@echo off
cd /d "%~dp0"
py -3 stl_3mf_preview.py
if errorlevel 1 python stl_3mf_preview.py

