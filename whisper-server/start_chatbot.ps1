$ErrorActionPreference = 'Stop'
& 'C:\Users\Paul Braganza\OneDrive\Documents\ChatGPT\NEW BOSES BANTAY\scale\start_retrieval.ps1'
$taskServer = $PSScriptRoot
$taskRuntime = 'C:\Users\Paul Braganza\OneDrive\Documents\ChatGPT\NEW BOSES BANTAY\runtime'
$taskMobile = Join-Path (Split-Path $taskServer -Parent) 'boses-bantay-mobile'
$taskConfig = @{}
Get-Content -LiteralPath (Join-Path $taskMobile '.env') | ForEach-Object {
    if ($_ -match '^([^#=]+)=(.*)$') { $taskConfig[$matches[1].Trim()] = $matches[2].Trim() }
}
$env:OLLAMA_MODELS = Join-Path $taskRuntime 'models'
$env:CHAT_MODEL = 'qwen2.5:3b-instruct-q4_K_M'
$env:WHISPER_API_KEY = $taskConfig['EXPO_PUBLIC_WHISPER_API_KEY']
try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3 }
catch {
    Start-Process -FilePath (Join-Path $taskRuntime 'ollama\ollama.exe') -ArgumentList 'serve' -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRuntime 'ollama-server.log') -RedirectStandardError (Join-Path $taskRuntime 'ollama-server-error.log')
}
try { $null = Invoke-RestMethod 'http://127.0.0.1:8000/health' -TimeoutSec 3 }
catch {
    Start-Process -FilePath (Join-Path $taskServer 'venv\Scripts\python.exe') -ArgumentList '-m','uvicorn','app:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $taskServer -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRuntime 'api.log') -RedirectStandardError (Join-Path $taskRuntime 'api-error.log')
}
try { $taskTunnels = Invoke-RestMethod 'http://127.0.0.1:4040/api/tunnels' -TimeoutSec 3 }
catch { $taskTunnels = $null }
if (-not ($taskTunnels.tunnels | Where-Object { $_.public_url -eq $taskConfig['EXPO_PUBLIC_WHISPER_API_URL'] })) {
    $taskDomain = ([uri]$taskConfig['EXPO_PUBLIC_WHISPER_API_URL']).Host
    Start-Process -FilePath (Get-Command ngrok).Source -ArgumentList 'http',"--domain=$taskDomain",'8000','--log=stdout' -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskRuntime 'ngrok.log') -RedirectStandardError (Join-Path $taskRuntime 'ngrok-error.log')
}
Write-Output 'Boses Bantay services started. Keep this computer connected while testing in Expo Go.'
