$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = if ($env:CP0_PYTHON) {
    $env:CP0_PYTHON
} elseif (Test-Path "D:\Software\anaconda3\envs\cp0_ngspice\python.exe") {
    $env:PATH = "D:\Software\anaconda3\envs\cp0_ngspice;D:\Software\anaconda3\envs\cp0_ngspice\Library\bin;$env:PATH"
    "D:\Software\anaconda3\envs\cp0_ngspice\python.exe"
} else {
    "python"
}
Push-Location $Root
try {
    $env:CP0_WINDOWED = "1"
    & $Py -m cp0_amadeus.cli ui
} finally {
    Pop-Location
}
