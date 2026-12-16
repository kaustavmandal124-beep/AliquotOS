@echo off
cd /d F:\Biosync_platform
if exist "F:\" (
    if not exist "F:\AliquotOS_Vault\temp" mkdir "F:\AliquotOS_Vault\temp"
    set TEMP=F:\AliquotOS_Vault\temp
    set TMP=F:\AliquotOS_Vault\temp
) else (
    if not exist "E:\AliquotOS_Temp_Vault\temp" mkdir "E:\AliquotOS_Temp_Vault\temp"
    set TEMP=E:\AliquotOS_Temp_Vault\temp
    set TMP=E:\AliquotOS_Temp_Vault\temp
)
set STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
call .venv\Scripts\activate.bat
streamlit run app\main.py --server.port 8501 --server.address 0.0.0.0
pause

