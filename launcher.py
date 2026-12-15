import os
import sys
import threading
import time
import webview
from streamlit.web import cli as stcli

def run_streamlit():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    os.chdir(base)
    sys.argv = [
        "streamlit", "run", os.path.join(base, "app", "main.py"),
        "--server.port=8599", "--server.headless=true", "--global.developmentMode=false"
    ]
    stcli.main()

if __name__ == "__main__":
    threading.Thread(target=run_streamlit, daemon=True).start()
    time.sleep(3)
    webview.create_window("AliquotOS — PlasmaDtect LIMS", "http://localhost:8599", width=1366, height=850)
    webview.start()