$ErrorActionPreference = 'Stop'
$root = [System.IO.Path]::GetFullPath('.')
Set-Location $root
$img = 'gsi-step0a:0.1.0'
$runtimeVol = 'tsi-step0a-runtime-persist-final'
$dataVol = 'tsi-step0a-data-persist-final'
$sampleDate = '2026-12-23'
$archiveDir = "/app/data/simulated/daily/$sampleDate"

function log { param([string]$msg) Write-Host $msg }
function Check-Exit { param([string]$what)
  if ($LASTEXITCODE -ne 0) { throw "$what failed with exit code $LASTEXITCODE" }
}

function Cleanup {
  log '--- cleanup ---'
  docker volume rm $runtimeVol $dataVol 2>$null | Out-Null
}
trap { Cleanup; exit 1 }

log '=== build ==='
docker build -t $img . | Out-Null
Check-Exit 'docker build'

log '=== create named volumes ==='
docker volume create $runtimeVol | Out-Null
docker volume create $dataVol | Out-Null

log '=== generate simulated store and archive onto the data volume ==='
# Mount the data volume at /app/data (where the archive writes) instead of /data.
# /app/runtime is mounted separately for the simulated SQLite store.
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" $img `
  python run.py simulate --minutes 300 --seed 20261223 --end '2026-12-23T21:00:00Z' --export
Check-Exit 'simulate generation'

log '=== list data volume contents BEFORE recreation ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'echo /app/data contents: && ls -la /app/data && echo "--- /app/data/simulated/daily ---" && ls -la /app/data/simulated/daily'
Check-Exit 'list before'

log "=== check exact archive date folder exists BEFORE recreation: $archiveDir ==="
docker run --rm -v "${dataVol}:/app/data" $img sh -c "test -d '$archiveDir' && echo 'archive exists: $archiveDir'"
Check-Exit 'archive date check before'

log '=== verify archive BEFORE recreation (container-side) ==='
docker run --rm -v "${dataVol}:/app/data" $img python tools/verify_archive.py $archiveDir
Check-Exit 'verify before'

$before = docker run --rm -v "${dataVol}:/app/data" $img sh -c "sha256sum '$archiveDir/manifest.json' '$archiveDir/checksums.sha256'"
Check-Exit 'fingerprint before'
log '=== manifest/checksums sha256 BEFORE recreation ==='
$before | ForEach-Object { log $_ }

log '=== recreate container with same named volumes ==='
docker run --rm -v "${runtimeVol}:/app/runtime" -v "${dataVol}:/app/data" $img sh -c 'echo alive' | Out-Null
Check-Exit 'recreate run'

log '=== list data volume contents AFTER recreation ==='
docker run --rm -v "${dataVol}:/app/data" $img sh -c 'echo /app/data contents: && ls -la /app/data && echo "--- /app/data/simulated/daily ---" && ls -la /app/data/simulated/daily'
Check-Exit 'list after'

log "=== check exact archive date folder exists AFTER recreation: $archiveDir ==="
docker run --rm -v "${dataVol}:/app/data" $img sh -c "test -d '$archiveDir' && echo 'archive exists: $archiveDir'"
Check-Exit 'archive date check after'

log '=== verify archive AFTER recreation (container-side) ==='
docker run --rm -v "${dataVol}:/app/data" $img python tools/verify_archive.py $archiveDir
Check-Exit 'verify after'

$after = docker run --rm -v "${dataVol}:/app/data" $img sh -c "sha256sum '$archiveDir/manifest.json' '$archiveDir/checksums.sha256'"
Check-Exit 'fingerprint after'
log '=== manifest/checksums sha256 AFTER recreation ==='
$after | ForEach-Object { log $_ }

log '=== compare manifest/checksum content before vs after ==='
if (($before -join "`n") -ne ($after -join "`n")) {
  Write-Error 'manifest/checksums content changed across container recreation'
  exit 1
}
log 'IDENTICAL: manifest.json and checksums.sha256 hashes match before and after recreation'

log '=== image-exclusion check ==='
docker run --rm $img sh -c "echo 'data tree files in image:'; find /app/data -maxdepth 4 -type f | sort; echo 'file count under /app/data/daily (0 required):'; find /app/data/daily -type f | wc -l; echo 'file count under /app/data/simulated/daily (0 required):'; find /app/data/simulated/daily -type f | wc -l; echo 'sample archive files (allowed):'; find /app/data/sample -type f | sort"
Check-Exit 'image exclusion check'

Cleanup
log '=== done ==='
