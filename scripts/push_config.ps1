<#
.SYNOPSIS
  Push API keys, provider presets, and custom Qwen voice IDs from Windows PC to CardputerZero over SSH.
.DESCRIPTION
  Interactive or scripted helper that writes ZERO secrets to Windows disk and streams a UTF-8 JSON patch
  over encrypted SSH stdin straight into `cp0-amadeus set-config --json-stdin` on CardputerZero.
#>
param(
    [string]$HostName = "cardputerzero.local",
    [string]$UserName = "pi",
    [ValidateSet("", "qwen", "deepseek-qwen", "deepseek-fish")]
    [string]$Preset = "",
    [string]$QwenKey = "",
    [string]$DeepSeekKey = "",
    [string]$QwenTtsModel = "",
    [string]$QwenVoiceId = "",
    [string]$ConfigDir = "",
    [switch]$SkipDoctor
)

$ErrorActionPreference = "Stop"

function Read-PlainSecret {
    param([string]$PromptText)
    $sec = Read-Host -Prompt $PromptText -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec)
    try {
        return [Runtime.InteropServices.Marshal]::PtrToStringAuto($ptr).Trim()
    } finally {
        if ($ptr -ne [IntPtr]::Zero) {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
        }
    }
}

$patch = @{}

if (-not $Preset -and -not $QwenKey -and -not $DeepSeekKey -and -not $QwenVoiceId -and -not $QwenTtsModel) {
    Write-Host "=== Amadeus Zero 远程 SSH 配置向导 ($UserName@$HostName) ===" -ForegroundColor Cyan
    Write-Host "  [1] 仅千问一个 Key 全包 (LLM=qwen-plus + TTS=qwen3-tts-flash/vc + STT=qwen3-asr-flash)"
    Write-Host "  [2] DeepSeek 对话 + 千问语音/识别 (DeepSeek Key + 千问 Key)"
    Write-Host "  [3] 仅更新部分参数 (自定义音色模型 / Voice ID / 单独更换 Key，回车跳过不改)"
    $choice = (Read-Host "请选择模式 (1/2/3)").Trim()
    if ($choice -eq "1") {
        $Preset = "qwen"
    } elseif ($choice -eq "2") {
        $Preset = "deepseek-qwen"
    }

    if ($choice -eq "2" -or $choice -eq "3") {
        $dsIn = Read-PlainSecret "DeepSeek API Key (不改请直接回车)"
        if ($dsIn) { $DeepSeekKey = $dsIn }
    }
    $qwIn = Read-PlainSecret "阿里云百炼/千问 API Key (不改请直接回车)"
    if ($qwIn) { $QwenKey = $qwIn }

    $mIn = (Read-Host "千问 TTS 模型 (默认 qwen3-tts-flash；复刻音色填如 qwen3-tts-vc-2026-01-22，回车跳过)").Trim()
    if ($mIn) { $QwenTtsModel = $mIn }
    $vIn = (Read-Host "千问 音色ID (默认 Cherry；复刻音色填生成的 voice_id，回车跳过)").Trim()
    if ($vIn) { $QwenVoiceId = $vIn }
}

if ($Preset) {
    $patch["preset"] = $Preset
}
if ($DeepSeekKey) {
    $patch["llm"] = @{ "api_key" = $DeepSeekKey.Trim() }
}
if ($QwenKey -or $QwenTtsModel -or $QwenVoiceId) {
    $qwenBlock = @{}
    if ($QwenKey) { $qwenBlock["api_key"] = $QwenKey.Trim() }
    if ($QwenTtsModel) { $qwenBlock["model"] = $QwenTtsModel.Trim() }
    if ($QwenVoiceId) { $qwenBlock["voice_id"] = $QwenVoiceId.Trim() }
    $patch["tts"] = @{ "qwen" = $qwenBlock }
    if ($QwenKey -and $Preset -eq "qwen") {
        if (-not $patch.ContainsKey("llm")) { $patch["llm"] = @{} }
        $patch["llm"]["api_key"] = $QwenKey.Trim()
    }
}

if ($patch.Count -eq 0) {
    Write-Host "未填写任何修改，已退出。" -ForegroundColor Yellow
    exit 0
}

$jsonPayload = ($patch | ConvertTo-Json -Depth 6 -Compress)
$target = "$UserName@$HostName"
$cfgFlag = if ($ConfigDir) { "--config-dir `"$ConfigDir`" " } else { "" }
$remoteCmd = "tr -d '\r' | cp0-amadeus ${cfgFlag}set-config --json-stdin"
if (-not $SkipDoctor) {
    $remoteCmd = "$remoteCmd && cp0-amadeus ${cfgFlag}doctor"
}

$askFile = $null
$prevAsk = $env:SSH_ASKPASS
$prevReq = $env:SSH_ASKPASS_REQUIRE
$prevDisp = $env:DISPLAY
$prevTmpPass = $env:_CP0_TMP_ASKPASS
try {
    # Probe SSH key auth via ProcessStartInfo so ssh.exe stderr banners never trip $ErrorActionPreference='Stop'
    $probePsi = [System.Diagnostics.ProcessStartInfo]::new(
        "ssh",
        "-o BatchMode=yes -o ConnectTimeout=4 -o StrictHostKeyChecking=accept-new $target `"echo ok`""
    )
    $probePsi.UseShellExecute = $false
    $probePsi.RedirectStandardOutput = $true
    $probePsi.RedirectStandardError = $true
    $probeProc = [System.Diagnostics.Process]::Start($probePsi)
    $null = $probeProc.StandardError.ReadToEndAsync()
    $null = $probeProc.StandardOutput.ReadToEnd()
    $probeProc.WaitForExit()
    $useAskPass = ($probeProc.ExitCode -ne 0)

    if ($useAskPass) {
        $sshPass = if ($env:CP0_SSH_PASS) { $env:CP0_SSH_PASS } else { Read-PlainSecret "CardputerZero SSH 登录密码 ($target)" }
        $askFile = Join-Path $env:TEMP ("cp0_askpass_{0}.cmd" -f [guid]::NewGuid().ToString("N"))
        $env:_CP0_TMP_ASKPASS = $sshPass
        "@echo off`r`nsetlocal EnableDelayedExpansion`r`necho(!_CP0_TMP_ASKPASS!" | Set-Content -Encoding ASCII $askFile
        $env:SSH_ASKPASS = $askFile
        $env:SSH_ASKPASS_REQUIRE = "force"
        $env:DISPLAY = "1"
    }

    Write-Host "正在通过加密 SSH 推送配置至 $target ..." -ForegroundColor Cyan
    $psi = [System.Diagnostics.ProcessStartInfo]::new("ssh", "-o StrictHostKeyChecking=accept-new -o ConnectTimeout=8 $target `"$remoteCmd`"")
    $psi.UseShellExecute = $false
    $psi.RedirectStandardInput = $true
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $utf8NoBom = [System.Text.UTF8Encoding]::new($false)
    $proc = [System.Diagnostics.Process]::Start($psi)
    $payloadBytes = $utf8NoBom.GetBytes($jsonPayload + "`n")
    $proc.StandardInput.BaseStream.Write($payloadBytes, 0, $payloadBytes.Length)
    $proc.StandardInput.BaseStream.Flush()
    $proc.StandardInput.Close()
    $outReader = [System.IO.StreamReader]::new($proc.StandardOutput.BaseStream, $utf8NoBom)
    $errReader = [System.IO.StreamReader]::new($proc.StandardError.BaseStream, $utf8NoBom)
    $errTask = $errReader.ReadToEndAsync()
    $stdout = $outReader.ReadToEnd()
    $stderr = $errTask.GetAwaiter().GetResult()
    $proc.WaitForExit()
    if ($stdout) { Write-Output $stdout }
    if ($stderr) { Write-Host $stderr -ForegroundColor DarkYellow }
    if ($proc.ExitCode -ne 0) {
        throw "SSH set-config exited with code $($proc.ExitCode)"
    }
    Write-Host "完成：设备配置已生效。" -ForegroundColor Green
} finally {
    if ($askFile) { Remove-Item -Force -ErrorAction SilentlyContinue $askFile }
    $env:_CP0_TMP_ASKPASS = $prevTmpPass
    $env:SSH_ASKPASS = $prevAsk
    $env:SSH_ASKPASS_REQUIRE = $prevReq
    $env:DISPLAY = $prevDisp
}
