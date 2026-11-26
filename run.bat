@echo off
REM Double-click to start the Web Image Optimiser.
REM Runs Streamlit through python.exe, which avoids Windows "Action blocked"
REM errors on the unsigned streamlit.exe launcher.
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo First run: setting up the environment. This takes a minute...
    py -m venv .venv || python -m venv .venv
    if errorlevel 1 (
        echo.
        echo Could not create the environment. Is Python installed? See README.md
        pause
        exit /b 1
    )
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

".venv\Scripts\python.exe" -m streamlit run app.py
pause
