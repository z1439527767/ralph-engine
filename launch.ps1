# Ralph Engine Launcher v2
param([string]$Task="", [switch]$Resume, [switch]$Build, [switch]$Fast, [switch]$Health, [switch]$Version, [switch]$Help)

$ErrorActionPreference = "Stop"
$ProjectRoot = $PSScriptRoot  # script IS in project root now
Set-Location $ProjectRoot

# ── UTF-8: must be set BEFORE Python starts, or console encoding breaks on CJK/emoji ──
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

# Load API key from project config (ONE config folder: src/config/)
if (-not $env:DEEPSEEK_API_KEY) {
    $configPath = "$ProjectRoot\src\config\config.json"
    if (Test-Path $configPath) {
        try {
            $rc = Get-Content $configPath -Raw -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop
            $key = $rc.api.api_key
            if ($key) {
                $env:DEEPSEEK_API_KEY = $key
            }
        } catch {
            Write-Host "  [WARN: $configPath is invalid JSON]" -ForegroundColor Yellow
        }
    }
}
if (-not $env:DEEPSEEK_API_KEY) {
    Write-Host "API key not set." -ForegroundColor Yellow
    Write-Host "  Put your key in src\config\config.json" -ForegroundColor Yellow
    Write-Host '  Format: {"api": {"api_key": "sk-..."}}' -ForegroundColor Yellow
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
    & $py -c "from src.engine.heartbeat import HealthMonitor; f=HealthMonitor().run_all(); print('All healthy') if not f else [print('  ['+x.get('severity','?')+'] '+str(x)[:120]) for x in f]"
    if (-not $Task) { pause; exit 0 }
}

try {
    if ($Task)      { & $py src\ralph.py $Task }
    elseif ($Resume) { & $py src\ralph.py --resume }
    else             { & $py src\ralph.py }
} catch {
    Write-Host "`n  Engine crashed: $_" -ForegroundColor Red
    Write-Host "  Try: python -B src\ralph.py  (skip bytecode cache)" -ForegroundColor DarkGray
}
if (-not $Task -or $LASTEXITCODE -ne 0) { pause }
