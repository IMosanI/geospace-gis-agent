@echo off
rem Current development machine: keep the Ubuntu GIS service available to DSH.
powershell.exe -NoProfile -Command "Start-Process -FilePath 'wsl.exe' -ArgumentList '--distribution','Ubuntu','--cd','/home/mosan/geospace','--exec','/bin/bash','scripts/gis_service_wsl.sh','--port','18768','--state-dir','.state/c1-api-evidence','--qgis-executable','/mnt/e/QGIS/bin/qgis_process-qgis.bat' -WindowStyle Hidden"
if errorlevel 1 (
    echo GIS service launcher failed. Please check WSL Ubuntu and the service log.
    pause
)
