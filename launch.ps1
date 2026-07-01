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
            Write-Output "  [WARN: $configPath is invalid JSON]"
        }
    }
}
if (-not $env:DEEPSEEK_API_KEY) {
    Write-Output "API key not set."
    Write-Output "  Put your key in src\config\config.json"
    Write-Output '  Format: {"api": {"api_key": "sk-..."}}'
    pause; exit 1
}

if ($Fast) { $env:RALPH_MODEL = "deepseek-v4-flash" }
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "python3" }

if ($Help) {
    Write-Output "Ralph Engine v2"
    Write-Output "  launch.ps1                  Interactive REPL"
    Write-Output "  launch.ps1 -Task fix_bug     Single task"
    Write-Output "  launch.ps1 -Resume           Resume session"
    Write-Output "  launch.ps1 -Fast             Fast model"
    Write-Output "  launch.ps1 -Build            Index files"
    Write-Output "  launch.ps1 -Health           Health check"
    Write-Output "  launch.ps1 -Version          Version"
    pause; exit 0
}

if ($Version) {
    Write-Output "Ralph Engine v2.0.0"
    & $py --version 2>&1
    pause; exit 0
}

if ($Build) {
    Write-Output "Building file index..."
    & $py -c "from src.tools.parallel import FileIndex; n=FileIndex().build(); print(f'Indexed {n} files')"
}

if ($Health) {
    Write-Output "Health check..."
    & $py -c "from src.engine.heartbeat import HealthMonitor; f=HealthMonitor().run_all(); print('All healthy') if not f else [print('  ['+x.get('severity','?')+'] '+str(x)[:120]) for x in f]"
    if (-not $Task) { pause; exit 0 }
}

try {
    if ($Task)      { & $py src\ralph.py $Task }
    elseif ($Resume) { & $py src\ralph.py --resume }
    else             { & $py src\ralph.py }
} catch {
    Write-Output "`n  Engine crashed: $_"
    Write-Output "  Try: python -B src\ralph.py  (skip bytecode cache)"
}
if (-not $Task -or $LASTEXITCODE -ne 0) { pause }
