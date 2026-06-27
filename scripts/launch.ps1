# Ralph Engine Launcher
param([string]$Task="", [switch]$Resume, [switch]$Build, [switch]$Fast)
$ErrorActionPreference = "Stop"

# Auto-detect API key
$settingsPath = "$env:USERPROFILE\.claude\settings.json"
if (Test-Path $settingsPath) {
    $settings = Get-Content $settingsPath -Raw | ConvertFrom-Json
    $env:DEEPSEEK_API_KEY = $settings.env.DEEPSEEK_API_KEY
    $env:DEEPSEEK_BASE_URL = "https://api.deepseek.com/v1"
}
if ($Fast) { $env:RALPH_MODEL = "deepseek-v4-flash" }

# Find python
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "python3" }
Write-Output "Ralph Engine"

# Launch — navigate to project root (parent of scripts/)
$projectRoot = Split-Path $PSScriptRoot -Parent
Set-Location $projectRoot
if ($Build) { & $py -c "from src.tools.parallel import FileIndex; idx = FileIndex(); print(f'Indexed {idx.build()} files')" }
if ($Task) { & $py ralph.py $Task }
elseif ($Resume) { & $py ralph.py --resume }
else { & $py ralph.py }