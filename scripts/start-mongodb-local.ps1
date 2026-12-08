# Starts a local MongoDB server for development, storing data in .localdb\ inside
# the project. Use this if you are not using MongoDB Atlas and the Windows
# "MongoDB" service does not start.
#
# Usage (from the project root):  .\scripts\start-mongodb-local.ps1
# Stop with Ctrl+C.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dataDir = Join-Path $root ".localdb\data"
$logFile = Join-Path $root ".localdb\mongod.log"
New-Item -ItemType Directory -Force $dataDir | Out-Null

$mongod = Get-Command mongod.exe -ErrorAction SilentlyContinue
if ($mongod) {
    $mongodPath = $mongod.Source
} else {
    $mongodPath = Get-ChildItem "C:\Program Files\MongoDB\Server\*\bin\mongod.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $mongodPath) {
    Write-Error "mongod.exe not found. Install MongoDB Community Server or use MongoDB Atlas."
}

Write-Host "Starting MongoDB ($mongodPath) on 127.0.0.1:27017"
Write-Host "Data: $dataDir"
Write-Host "Log:  $logFile"
# diagnosticDataCollectionEnabled=false avoids a crash seen in the FTDC collector on this machine.
& $mongodPath --dbpath $dataDir --port 27017 --bind_ip 127.0.0.1 `
    --setParameter diagnosticDataCollectionEnabled=false --logpath $logFile
