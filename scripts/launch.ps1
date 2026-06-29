# Ralph Engine Launcher v2
param([string]$Task="", [switch]$Resume, [switch]$Build, [switch]$Fast, [switch]$Health, [switch]$Version, [switch]$Help)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path $PSScriptRoot -Parent
Set-Location $ProjectRoot

# Load API key — try Ralph's configs, NEVER Claude's settings.json
$ralphConfigs = @(
    "$env:USERPROFILE\.ralph\config.json",
    "$ProjectRoot\config\config.json"
)
if (-not $env:DEEPSEEK_API_KEY) {
    foreach ($cfg in $ralphConfigs) {
        if (Test-Path $cfg) {
            try {
                $rc = Get-Content $cfg -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
                $key = $rc.api_key
                if (-not $key) { $key = $rc.api.api_key }
                if ($key) {
                    $env:DEEPSEEK_API_KEY = $key
                    break
                }
            } catch {
                Write-Host "  [WARN: $cfg is invalid JSON]" -ForegroundColor Yellow
            }
        }
    }
}
if (-not $env:DEEPSEEK_API_KEY) {
    Write-Host "API key not set." -ForegroundColor Yellow
    Write-Host "  Put your key in $($ralphConfigs[0])" -ForegroundColor Yellow
    Write-Host "  Format: {`"api`": {`"api_key`": `"sk-...`"}}" -ForegroundColor Yellow
    pause; exit 1
}

if ($Fast) { $env:RALPH_MODEL = "deepseek-v4-flash" }
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "python3" }

if ($Help) {
    Write-Host "Ralph Engine v2" -ForegroundColor Cyan
    Write-Host "  launch.ps1                  Interactive REPL"
    Write-Host "  launch.ps1 -Task fix_bug     Single task"
    Write-Host "  launch.ps1 -Resume           Resume session"
    Write-Host "  launch.ps1 -Fast             Fast model"
    Write-Host "  launch.ps1 -Build            Index files"
    Write-Host "  launch.ps1 -Health           Health check"
    Write-Host "  launch.ps1 -Version          Version"
    pause; exit 0
}

if ($Version) {
    Write-Host "Ralph Engine v2.0.0" -ForegroundColor Cyan
    & $py --version 2>&1
    pause; exit 0
}

if ($Build) {
    Write-Host "Building file index..." -ForegroundColor Yellow
    & $py -c "from src.tools.parallel import FileIndex; n=FileIndex().build(); print(f'Indexed {n} files')"
}

if ($Health) {
    Write-Host "Health check..." -ForegroundColor Yellow
    & $py -c "from src.heartbeat import HealthMonitor; f=HealthMonitor().run_all(); print('All healthy') if not f else [print('  ['+x.get('severity','?')+'] '+str(x)[:120]) for x in f]"
    if (-not $Task) { pause; exit 0 }
}

try {
    if ($Task)      { & $py core\ralph.py $Task }
    elseif ($Resume) { & $py core\ralph.py --resume }
    else             { & $py core\ralph.py }
} catch {
    Write-Host "`n  Engine crashed: $_" -ForegroundColor Red
    Write-Host "  Try: python -B core\ralph.py  (skip bytecode cache)" -ForegroundColor DarkGray
}
if (-not $Task -or $LASTEXITCODE -ne 0) { pause }
