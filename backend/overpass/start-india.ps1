$ErrorActionPreference = "Stop"

$composeFile = Join-Path $PSScriptRoot "compose.yaml"
$apiEndpoint = "http://127.0.0.1:12345/api/interpreter"
$probeUrl = "$apiEndpoint`?data=%5Bout%3Ajson%5D%3Bnode%281%29%3Bout%3B"

function Test-IndiaOverpass {
    try {
        $response = Invoke-WebRequest -Uri $probeUrl -Method Get -TimeoutSec 8 -UseBasicParsing
        if ($response.StatusCode -ne 200) {
            return $false
        }
        $payload = $response.Content | ConvertFrom-Json
        $propertyNames = @($payload.PSObject.Properties | ForEach-Object { $_.Name })
        return ($propertyNames -contains "elements" -and $propertyNames -contains "osm3s")
    } catch {
        return $false
    }
}

if (-not (Test-Path $composeFile)) {
    throw "Overpass compose file is missing: $composeFile"
}

docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start Docker Desktop, wait until it says Engine running, then run this script again."
}

if (Test-IndiaOverpass) {
    Write-Host "The local India Overpass service is already responding at $apiEndpoint."
    exit 0
}

$serviceContainer = docker compose -f $composeFile ps -a -q overpass-india
if ([string]::IsNullOrWhiteSpace(($serviceContainer | Out-String).Trim())) {
    Write-Host "Starting the India OSM snapshot import. The first run downloads the public Geofabrik extract and may take several hours. Keep this terminal open."
    docker compose -f $composeFile run --rm --no-deps overpass-india
    if ($LASTEXITCODE -ne 0) {
        throw "The India OSM snapshot import failed. Review Docker output above before retrying."
    }
} else {
    Write-Host "An initialized India data volume already exists. Starting the service container."
}

Write-Host "Snapshot import completed. Starting the local API..."
docker compose -f $composeFile up -d overpass-india
if ($LASTEXITCODE -ne 0) {
    throw "The local Overpass container could not be started. Run docker compose logs overpass-india for details."
}

for ($attempt = 0; $attempt -lt 60; $attempt++) {
    if (Test-IndiaOverpass) {
        Write-Host "Local India Overpass is ready at $apiEndpoint."
        exit 0
    }
    Start-Sleep -Seconds 5
}

docker compose -f $composeFile logs --tail 60 overpass-india
throw "The local Overpass service did not become ready within five minutes. Review the container logs above."
