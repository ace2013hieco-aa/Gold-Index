$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath('.')
$img = 'gsi-step0a:0.1.0'
$runtimeVol = 'tsi-step0a-runtime-persist-final'
$dataVol = 'tsi-step0a-data-persist-final'
$sampleDate = '2026-12-23'

function log { Write-Host $args[0] }

function Cleanup {
  log '--- cleanup ---'
  docker volume rm $runtimeVol $dataVol 2>$null
}
trap { Cleanup; exit 1 }

log '=== build ==='
docker build -t $img . | Out-Null

log '=== create named volumes ==='
docker volume create $runtimeVol | Out-Null
docker volume create $dataVol | Out-Null

log '=== generate simulated store and archive onto the data volume ==='
# Mount the data volume at /app/data (where the archive writes) instead of /data.
# /app/runtime is mounted separately for the simulated SQLite store.
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" $img `
  python run.py simulate --minutes 300 --seed 20261223 --end '2026-12-23T21:00:00Z' --export

log '=== list data volume contents BEFORE recreation ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'echo /app/data contents: && ls -la /app/data && echo "--- /app/data/daily ---" && ls -la /app/data/daily 2>&1 && echo "--- /app/data/simulated/daily ---" && ls -la /app/data/simulated/daily 2>&1'

log '=== check archive folder exists BEFORE verify ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'if [ -d "/app/data/simulated/daily/${sampleDate}" ]; then echo "archive exists: /app/data/simulated/daily/${sampleDate}"; else echo "archive missing: /app/data/simulated/daily/${sampleDate}"; fi'

log '=== verify archive BEFORE recreation (container-side) ==='
docker run --rm -v "${dataVol}:/app/data" $img python tools/verify_archive.py "/app/data/simulated/daily/${sampleDate}"

log '=== stop and recreate container with same volumes (simulates --rm restart) ==='
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" $img cmd /c 'echo alive' | Out-Null

log '=== list data volume contents AFTER recreation ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'echo /app/data contents: && ls -la /app/data && echo "--- /app/data/daily ---" && ls -la /app/data/daily 2>&1 && echo "--- /app/data/simulated/daily ---" && ls -la /app/data/simulated/daily 2>&1'

log '=== check archive folder exists AFTER verify ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'if [ -d "/app/data/simulated/daily/${sampleDate}" ]; then echo "archive exists: /app/data/simulated/daily/${sampleDate}"; else echo "archive missing: /app/data/simulated/daily/${sampleDate}"; fi'

log '=== verify archive AFTER recreation (container-side) ==='
docker run --rm -v "${dataVol}:/app/data" $img python tools/verify_archive.py "/app/data/simulated/daily/${sampleDate}"

log '=== image-exclusion check ==='
docker run --rm $img cmd /c 'echo data tree in image: & dir /b /s /a-d C:\app\data & echo daily/ in image & dir C:\app\data\daily & echo simulated/daily/ in image & dir C:\app\data\simulated\daily & echo sample/ in image & dir C:\app\data\sample'

log '=== done ==='
Cleanup
