@echo off
title Parsonix Client Hub - LAN Server
cd /d "%~dp0"
echo Starting Parsonix Client Hub for devices on the same Wi-Fi...
echo.
python run_lan.py
if errorlevel 1 (
  echo.
  echo Could not start. Check that Python and the requirements are installed.
  pause
)
