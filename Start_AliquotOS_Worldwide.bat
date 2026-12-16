@echo off
title AliquotOS - Direct F:\ Server & Worldwide Tunnel
cd /d F:\Biosync_platform
echo Starting AliquotOS directly on F:\AliquotOS_Vault...
start "AliquotOS Local Server" cmd /k ".\.venv\Scripts\python.exe -m streamlit run app\main.py --server.port 8501"
timeout /t 4 /nobreak >nul
echo Starting Worldwide HTTPS Tunnel (copy the https://....trycloudflare.com URL below)...
.\cloudflared.exe tunnel --url http://localhost:8501
pause
