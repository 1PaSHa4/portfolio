@echo off
setlocal DisableDelayedExpansion
title Wiki Manager - MCP tunnel
cd /d "C:\wiki-manager" || (echo Wiki Manager folder not found. & pause & exit /b 1)
if not exist "tunnel-client.exe" (echo tunnel-client.exe not found. & pause & exit /b 1)
if not exist "wiki_server.py" (echo wiki_server.py not found. & pause & exit /b 1)
if /i "%~1"=="reset" (
  if exist "%LOCALAPPDATA%\WikiManager\credentials.xml" del /q "%LOCALAPPDATA%\WikiManager\credentials.xml"
)
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; try { $null=Get-Command python -ErrorAction Stop; $dir=Join-Path $env:LOCALAPPDATA 'WikiManager'; $file=Join-Path $dir 'credentials.xml'; if (-not (Test-Path -LiteralPath $file)) { Write-Host 'First run: enter your existing Wiki Manager credentials.'; $tid=Read-Host 'Tunnel ID'; $key=Read-Host 'Control plane API key' -AsSecureString; $user=Read-Host 'Wikipedia bot login (including @BotName)'; $pass=Read-Host 'Wikipedia bot password (without @BotName prefix)' -AsSecureString; if ([string]::IsNullOrWhiteSpace($tid) -or [string]::IsNullOrWhiteSpace($user) -or $key.Length -eq 0 -or $pass.Length -eq 0) { throw 'Empty credential. Run the launcher again.' }; $null=New-Item -ItemType Directory -Path $dir -Force; @([pscredential]::new($tid,$key),[pscredential]::new($user,$pass)) | Export-Clixml -LiteralPath $file; Write-Host 'Credentials saved using Windows DPAPI.' }; $c=@(Import-Clixml -LiteralPath $file); if ($c.Count -ne 2 -or $c[0] -isnot [pscredential] -or $c[1] -isnot [pscredential]) { throw 'Invalid credential file. Run launcher with reset argument.' }; $env:CONTROL_PLANE_TUNNEL_ID=$c[0].UserName; $env:CONTROL_PLANE_API_KEY=$c[0].GetNetworkCredential().Password; $env:WIKI_USERNAME=$c[1].UserName; $env:WIKI_PASSWORD=$c[1].GetNetworkCredential().Password; Write-Host 'Starting Wiki Manager. Keep this window open.'; & '.\tunnel-client.exe' run --mcp.command 'python C:/wiki-manager/wiki_server.py' --health.listen-addr '127.0.0.1:0'; exit $LASTEXITCODE } catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 } finally { foreach ($n in @('CONTROL_PLANE_TUNNEL_ID','CONTROL_PLANE_API_KEY','WIKI_USERNAME','WIKI_PASSWORD')) { Remove-Item -LiteralPath ('Env:'+$n) -ErrorAction SilentlyContinue } }"
set "RC=%ERRORLEVEL%"
echo.
echo Wiki Manager stopped. Exit code: %RC%
pause
exit /b %RC%
