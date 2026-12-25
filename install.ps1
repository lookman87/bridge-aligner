# Bridge Aligner: установка и запуск одной командой
#   irm https://raw.githubusercontent.com/lookman87/bridge-aligner/main/install.ps1 | iex
# Что делает: ставит Python, если его нет, скачивает программу с GitHub в
# %LOCALAPPDATA%\BridgeAligner, создаёт ярлык на рабочем столе и запускает.

$ErrorActionPreference = 'Stop'
$Repo   = 'lookman87/bridge-aligner'
$Branch = 'main'
$Dir    = Join-Path $env:LOCALAPPDATA 'BridgeAligner'

function Say($t, $c = 'Gray') { Write-Host $t -ForegroundColor $c }
Say ''
Say 'Bridge Aligner: установка' 'White'

# 1. Python
function Find-Python {
    foreach ($cmd in @('py', 'python')) {
        $p = Get-Command $cmd -ErrorAction SilentlyContinue
        if ($p -and $p.Source -notlike '*WindowsApps*') {
            try {
                $v = & $cmd -c "import sys;print(sys.version_info>=(3,8))" 2>$null
                if ($v -eq 'True') { return $cmd }
            } catch {}
        }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Say 'Python не найден, ставлю Python 3.12 через winget...' 'Yellow'
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Say 'winget нет. Поставь Python вручную с python.org (галочка Add Python to PATH) и запусти команду снова.' 'Red'
        return
    }
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'User') + ';' + [Environment]::GetEnvironmentVariable('Path', 'Machine')
    $py = Find-Python
    if (-not $py) { Say 'Python поставился, но пока не виден. Закрой PowerShell, открой заново и запусти команду ещё раз.' 'Red'; return }
}
Say "Python есть: $py" 'Green'

# 2. Скачать последнюю версию
Say 'Скачиваю программу с GitHub...'
$zip = Join-Path $env:TEMP 'bridge-aligner.zip'
$tmp = Join-Path $env:TEMP 'bridge-aligner-src'
Invoke-WebRequest "https://github.com/$Repo/archive/refs/heads/$Branch.zip" -OutFile $zip -UseBasicParsing
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
Expand-Archive $zip $tmp -Force
$src = Get-ChildItem $tmp -Directory | Select-Object -First 1
New-Item -ItemType Directory -Force $Dir | Out-Null
Copy-Item (Join-Path $src.FullName '*') $Dir -Recurse -Force
Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
Say "Установлено в $Dir" 'Green'

# 3. Ярлык на рабочем столе
$pyw = (Get-Command $py).Source
$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Bridge Aligner.lnk'
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = '"' + (Join-Path $Dir 'app.py') + '"'
$s.WorkingDirectory = $Dir
$s.Description = 'Bridge Aligner: наведение антенн Ubiquiti'
$s.Save()
Say 'Ярлык "Bridge Aligner" на рабочем столе создан.' 'Green'

# 4. Запуск
Say ''
Say 'Запускаю. Браузер откроется сам. Если Windows спросит про брандмауэр, разреши для частной сети.' 'White'
Start-Process $pyw -ArgumentList ('"' + (Join-Path $Dir 'app.py') + '"') -WorkingDirectory $Dir
