@echo off
title Publicar Radar de Startups en GitHub
cd /d "%~dp0"
set REPO=juanpradomts-dev/radar-startups
echo.
echo   1/3  Creando el repo publico %REPO% y subiendo el codigo...
gh repo create %REPO% --public --description "Radar de Startups: startups de Peru, Latinoamerica y el mundo, se actualiza solo cada 3 h" --homepage "https://juanpradomts-dev.github.io/radar-startups/" --source . --push
if errorlevel 1 goto soloPush
goto pages

:soloPush
echo   [!] No se pudo crear. Si el repo ya existe, se intenta solo el push.
git push -u origin main

:pages
echo.
echo   2/3  Activando GitHub Pages - publicado por GitHub Actions...
gh api -X POST repos/%REPO%/pages -f build_type=workflow >nul 2>&1
gh api -X PUT repos/%REPO%/pages -f build_type=workflow >nul 2>&1

echo.
echo   3/3  Lanzando la primera actualizacion...
gh workflow run actualizar.yml -R %REPO%
echo.
echo   Creando el acceso directo del escritorio a la pagina publicada...
for /f "usebackq delims=" %%D in (`powershell -NoProfile -Command "[Environment]::GetFolderPath('Desktop')"`) do set ESCRITORIO=%%D
> "%ESCRITORIO%\Radar de Startups.url" echo [InternetShortcut]
>> "%ESCRITORIO%\Radar de Startups.url" echo URL=https://juanpradomts-dev.github.io/radar-startups/
echo.
echo   Listo. En unos 5 minutos queda en:
echo   https://juanpradomts-dev.github.io/radar-startups/
echo.
pause
