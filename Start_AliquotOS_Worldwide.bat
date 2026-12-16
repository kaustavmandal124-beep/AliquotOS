@echo off
title AliquotOS - Direct F:\ Server ^& Worldwide Tunnel
cd /d F:\Biosync_platform
set LAB_ACCESS_PASSCODE=Plasmadtect25
set VISITOR_ACCESS_PASSCODE=Plasmadtect25
set ARCHITECT_PURGE_PASSCODE=Plasmadtect25
echo Starting AliquotOS directly on F:\AliquotOS_Vault...
start "AliquotOS Local Server" cmd /k "set LAB_ACCESS_PASSCODE=Plasmadtect25 && set VISITOR_ACCESS_PASSCODE=Plasmadtect25 && .\.venv\Scripts\python.exe -m streamlit run app\main.py --server.port 8501 --server.headless true"
timeout /t 4 /nobreak >nul
echo Starting Worldwide HTTPS Tunnel (copy the https://....trycloudflare.com URL below)...
.\cloudflared.exe tunnel --url http://localhost:8501
pause
