@echo off
chcp 65001 >nul
cd /d "%~dp0"
python launch_logocut.py %*
