@echo off
setlocal enabledelayedexpansion

set "ROOT=%CD%"
if not exist "%ROOT%\tools\setenv.bat" goto :skip_env
call "%ROOT%\tools\setenv.bat"
:skip_env

set "IMG=gsi-step0a:0.1.0"
set "DATA_VOL=gsi-step0a-data-%DATE:~4%%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%"
set "RUNTIME_VOL=gsi-step0a-runtime-%DATE:~4%%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%"
set "SAMPLE_DATE=2026-12-23"
set "SYMLINK=%ROOT%\tools\.docker_volume_data"

echo === build ===
docker build -t "%IMG%" . >nul

echo === create named volumes ===
docker volume create "%DATA_VOL%" >nul
docker volume create "%RUNTIME_VOL%" >nul

echo === generate simulated store + archive onto data volume ===
docker run --rm ^
  -v "%RUNTIME_VOL%:/app/runtime" ^
  -v "%DATA_VOL%:/app/data" ^
  "%IMG%" python run.py simulate ^
    --minutes 300 ^
    --seed 20261223 ^
    --end 2026-12-23T21:00:00Z ^
    --export

echo === mount data volume so local tool can verify it ===
for /f "tokens=*" %%A in ('docker volume inspect -f '{{.Mountpoint}}' "%DATA_VOL%"') do set "HOST_DATA=%%A"
if not defined HOST_DATA goto :err_host_data
rmdir "%SYMLINK%" 2>nul
mklink /D "%SYMLINK%" "%HOST_DATA%" >nul || goto :err_mklink

echo === archive on volume BEFORE recreation ===
dir "%SYMLINK%\daily\%SAMPLE_DATE%" >nul 2>&1 || echo archive not found before recreation

echo === verify archive BEFORE recreation ===
python "%ROOT%\tools\verify_archive.py" "%SYMLINK%\daily\%SAMPLE_DATE%"

echo === remove throwaway container (same pattern as --rm recreation) ===
docker run --rm -v "%RUNTIME_VOL%:/app/runtime" -v "%DATA_VOL%:/app/data" "%IMG%" cmd /c "echo alive" >nul

echo === archive on volume AFTER recreation ===
dir "%SYMLINK%\daily\%SAMPLE_DATE%" >nul 2>&1 || echo archive not found after recreation

echo === verify archive AFTER recreation ===
python "%ROOT%\tools\verify_archive.py" "%SYMLINK%\daily\%SAMPLE_DATE%"

echo === image-exclusion check ===
docker run --rm "%IMG%" cmd /c "^
  echo data tree in image: ^
  & dir /b /s /a-d C:\app\data ^
  & echo daily/ in image ^
  & dir C:\app\data\daily ^
  & echo simulated/daily/ in image ^
  & dir C:\app\data\simulated\daily ^
  & echo sample/ in image ^
  & dir C:\app\data\sample
"

echo === done ===
rmdir "%SYMLINK%" 2>nul
goto :end

:err_host_data
echo ERROR: could not read host mountpoint for data volume
exit /b 1
:err_mklink
echo ERROR: could not create symlink at %SYMLINK%
exit /b 1
:end
