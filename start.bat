@echo off
chcp 65001 >nul
title 晓事 SEU 本地服务
cd /d "%~dp0"
echo ==========================================
echo   晓事 SEU  -  东南大学通知聚合与事务助手
echo   正在启动本地服务，请不要关闭本窗口
echo   浏览器打开： http://127.0.0.1:8765
echo ==========================================
python -X utf8 -m app.server
if errorlevel 1 (
  echo.
  echo 启动失败：请确认已安装 Python 3.10+ 并在 PATH 中。
  pause
)
