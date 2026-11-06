@echo off
rem Shortcut for the job-engine commands on Windows. Usage:  job <command>
rem Example:  job cv build 3_tailored_cvs_and_letters\master_cv_en\cv_content.yaml
rem Keeps the Python environment outside OneDrive (OneDrive locks files and breaks installs).
if not defined UV_PROJECT_ENVIRONMENT set "UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.venvs\swiss-job-engine"
if not defined UV_LINK_MODE set "UV_LINK_MODE=copy"
set "PYTHONIOENCODING=utf-8"
cd /d "%~dp0"
python -m uv run python -m swiss_job_engine.cli %*
