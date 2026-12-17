@echo off
rem Override GEOSPACE_WSL_ROOT for a checkout inside the WSL filesystem.
if not defined GEOSPACE_WSL_ROOT set "GEOSPACE_WSL_ROOT=%~dp0.."
start "" /min wsl.exe --distribution Ubuntu --cd "%GEOSPACE_WSL_ROOT%" --exec /bin/bash scripts/gis_service_wsl.sh --port 18768 --state-dir .state/c1-api-evidence
if errorlevel 1 (
    echo GIS service launcher failed. Please check WSL Ubuntu and the service log.
    pause
)
