#Requires -Version 5.1
# From PowerShell in your trusted feature checkout: .\qualify.ps1
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($args.Count -ne 0 -or $env:OS -ne 'Windows_NT' -or -not [Environment]::Is64BitProcess) {
    Write-Host 'BLOCKED: use 64-bit Windows PowerShell or PowerShell 7 with no arguments. No ZIP.'
    exit 2
}

# Use an installed base interpreter. Never activate or install into the caller's environment.
function Find-ChroniclePython {
    foreach ($version in '3.13', '3.14', '3.15') {
        foreach ($hive in 'HKCU:', 'HKLM:') {
            $key = Get-Item -LiteralPath "$hive\Software\Python\PythonCore\$version\InstallPath" -ErrorAction SilentlyContinue
            if ($key) {
                $exe = $key.GetValue('ExecutablePath')
                if (-not $exe -and $key.GetValue('')) {
                    $exe = Join-Path ($key.GetValue('')) 'python.exe'
                }
                if ($exe -and (Test-Path -LiteralPath $exe -PathType Leaf)) { return $exe }
            }
        }
    }
    $app = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($app -and $app.Source -notmatch '\\WindowsApps\\') { return $app.Source }
}

$basePython = Find-ChroniclePython
if (-not $basePython) {
    Write-Host 'BLOCKED: approved x64 CPython 3.13-3.15 with Tcl/Tk and venv is required. No ZIP.'
    exit 2
}
$revision = '970a25e4437a317c000f8518b240558651c43cfc'
$session = Join-Path ([Environment]::GetFolderPath('UserProfile')) ('CQ-' + [guid]::NewGuid().ToString('N').Substring(0,16))
& $basePython -I -B -S (Join-Path $PSScriptRoot 'tools\prepare_storage.py') $session $revision
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

# Stay out of the runner's terminal and signal handling. It is the sole ZIP publisher.
$python = Join-Path $session 'v\Scripts\python.exe'
$work = Join-Path $session 'work'
Push-Location -LiteralPath (Join-Path $session 'source')
try {
    & $python -I -B -S '.\scripts\qualify_windows_storage.py' --expected-revision $revision --work-root $work
    $result = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $result
