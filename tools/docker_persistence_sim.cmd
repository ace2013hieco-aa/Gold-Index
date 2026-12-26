@echo off
setlocal

set "ROOT=%CD%"
set "IMG=gsi-step0a:0.1.0"
set "DATA_VOL=gsi-step0a-data-cmd-%RANDOM%%RANDOM%"
set "RUNTIME_VOL=gsi-step0a-runtime-cmd-%RANDOM%%RANDOM%"
set "SAMPLE_DATE=2026-12-23"
set "ARCHIVE_DIR=/app/data/simulated/daily/%SAMPLE_DATE%"

echo === build ===
docker build -t "%IMG%" . >nul || goto :err_build

echo === create named volumes ===
docker volume create "%DATA_VOL%" >nul || goto :err_volume
docker volume create "%RUNTIME_VOL%" >nul || goto :err_volume

echo === generate simulated store + archive onto data volume ===
docker run --rm ^
  -v "%RUNTIME_VOL%:/app/runtime" ^
  -v "%DATA_VOL%:/app/data" ^
  "%IMG%" python run.py simulate ^
    --minutes 300 ^
    --seed 20261223 ^
    --end 2026-12-23T21:00:00Z ^
    --export
if errorlevel 1 goto :err_simulate

echo === list data volume contents BEFORE recreation ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "echo '/app/data contents:'; ls -la /app/data; echo '/app/data/simulated/daily:'; ls -la /app/data/simulated/daily"
if errorlevel 1 goto :err_list

echo === check exact archive date folder exists BEFORE recreation: %ARCHIVE_DIR% ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "test -d '%ARCHIVE_DIR%' && echo 'archive exists: %ARCHIVE_DIR%'"
if errorlevel 1 goto :err_check

echo === verify archive BEFORE recreation (container-side) ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "python tools/verify_archive.py '%ARCHIVE_DIR%'"
if errorlevel 1 goto :err_verify

docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "sha256sum '%ARCHIVE_DIR%/manifest.json' '%ARCHIVE_DIR%/checksums.sha256'" > "%TEMP%\gsi_docker_cmd_before.txt"
if errorlevel 1 goto :err_fingerprint
echo === manifest/checksums sha256 BEFORE recreation ===
type "%TEMP%\gsi_docker_cmd_before.txt"

echo === recreate container with same named volumes ===
docker run --rm -v "%RUNTIME_VOL%:/app/runtime" -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "echo alive" >nul
if errorlevel 1 goto :err_recreate

echo === list data volume contents AFTER recreation ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "echo '/app/data contents:'; ls -la /app/data; echo '/app/data/simulated/daily:'; ls -la /app/data/simulated/daily"
if errorlevel 1 goto :err_list

echo === check exact archive date folder exists AFTER recreation: %ARCHIVE_DIR% ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "test -d '%ARCHIVE_DIR%' && echo 'archive exists: %ARCHIVE_DIR%'"
if errorlevel 1 goto :err_check

echo === verify archive AFTER recreation (container-side) ===
docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "python tools/verify_archive.py '%ARCHIVE_DIR%'"
if errorlevel 1 goto :err_verify

docker run --rm -v "%DATA_VOL%:/app/data" "%IMG%" sh -c "sha256sum '%ARCHIVE_DIR%/manifest.json' '%ARCHIVE_DIR%/checksums.sha256'" > "%TEMP%\gsi_docker_cmd_after.txt"
if errorlevel 1 goto :err_fingerprint
echo === manifest/checksums sha256 AFTER recreation ===
type "%TEMP%\gsi_docker_cmd_after.txt"

echo === compare manifest/checksum content before vs after ===
fc /b "%TEMP%\gsi_docker_cmd_before.txt" "%TEMP%\gsi_docker_cmd_after.txt" >nul || goto :err_mismatch
echo IDENTICAL: manifest.json and checksums.sha256 hashes match before and after recreation

echo === image-exclusion check ===
docker run --rm "%IMG%" sh -c "echo 'data tree files in image:'; find /app/data -maxdepth 4 -type f | sort; echo 'file count under /app/data/daily (0 required):'; find /app/data/daily -type f | wc -l; echo 'file count under /app/data/simulated/daily (0 required):'; find /app/data/simulated/daily -type f | wc -l; echo 'sample archive files (allowed):'; find /app/data/sample -type f | sort"
if errorlevel 1 goto :err_exclusion

call :cleanup
echo === done ===
exit /b 0

:cleanup
docker volume rm "%DATA_VOL%" "%RUNTIME_VOL%" >nul 2>&1
del "%TEMP%\gsi_docker_cmd_before.txt" "%TEMP%\gsi_docker_cmd_after.txt" >nul 2>&1
exit /b 0

:err_build
echo ERROR: docker build failed
goto :fail
:err_volume
echo ERROR: could not create named volumes
goto :fail
:err_simulate
echo ERROR: simulate generation failed
goto :fail
:err_list
echo ERROR: listing data volume failed
goto :fail
:err_check
echo ERROR: archive date folder check failed
goto :fail
:err_verify
echo ERROR: archive verification failed
goto :fail
:err_fingerprint
echo ERROR: fingerprint calculation failed
goto :fail
:err_recreate
echo ERROR: container recreation failed
goto :fail
:err_mismatch
echo ERROR: manifest/checksum content changed across container recreation
goto :fail
:err_exclusion
echo ERROR: image-exclusion check failed
goto :fail
:fail
call :cleanup
exit /b 1
