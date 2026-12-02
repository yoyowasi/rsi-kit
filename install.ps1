# Installs the RSI kit for Claude Code and/or Codex: copies the hooks to ~/.rsi-kit/hooks, writes ~/.rsi-kit/config.json
# and registers two hooks (session start, lock) for the agents you pick. second-brain-kit (a vault) must be installed
# first: https://github.com/yoyowasi/second-brain-kit
# It finds Python 3.9+ and runs tools\setup.py, which detects your setup, asks a few questions, shows what will
# change and applies it.
# Usage: powershell -ExecutionPolicy Bypass -File install.ps1 [-Yes] [-Agents claude,codex]
#        [-JudgeBackend claude|codex] [-JudgeModel NAME] [-Remove]
# -Yes answers no questions (defaults: previous ~/.rsi-kit/config.json, then ~/.second-brain/config.json, then detected).
# -Agents skips the first question. -JudgeBackend and -JudgeModel preset the judge. -Remove only unregisters the hooks
# from both agents (files and ~/.rsi-kit are never deleted). Files are edited only after a .bak-<timestamp> copy.
# Exit codes are setup.py's: 0 ok or cancelled, 2 input or prerequisite error, 3 some step failed, 1 other stop.
[CmdletBinding(PositionalBinding=$false)]
param([switch]$Yes, [switch]$Remove, [string[]]$Agents, [string]$JudgeBackend, [string]$JudgeModel)
$ErrorActionPreference = 'Stop'

# Native calls run with ErrorActionPreference 'Continue': when the caller redirects stderr (2>&1, *>), each stderr line
# (the Store alias notice, argparse usage) becomes an error record, and 'Stop' would end the script before the exit code.
$python = $null
foreach ($candidate in 'python', 'py -3') {  # python.org's default install may leave only the py launcher on PATH
    # The extra arguments must be an array: splatting the plain string '-3' passes '-' and '3' (py then starts a REPL)
    $parts = @($candidate -split ' ')
    $exe = $parts[0]
    $exeArgs = @($parts | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    $ErrorActionPreference = 'Continue'
    & $exe @exeArgs -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
    $found = $LASTEXITCODE -eq 0
    $ErrorActionPreference = 'Stop'
    if ($found) { $python = $candidate; break }
}
if (-not $python) { throw 'Python 3.9+ not found as "python" or "py -3" (the Microsoft Store alias does not count). Install it and run again.' }
$parts = @($python -split ' ')
$exe = $parts[0]
$exeArgs = @($parts | Select-Object -Skip 1)

$action = if ($Remove) { 'remove' } else { 'install' }
$flags = @()
if ($Yes) { $flags += '--yes' }
if ($Agents) { $flags += '--agents', ($Agents -join ',') }
if ($JudgeBackend) { $flags += '--judge-backend', $JudgeBackend }
if ($JudgeModel) { $flags += '--judge-model', $JudgeModel }
$setup = Join-Path $PSScriptRoot 'tools\setup.py'
$claudeDir = Join-Path $HOME '.claude'
# setup.py writes UTF-8. When the caller captures the output (2>&1, $x = ..., Tee-Object), PowerShell decodes it with
# [Console]::OutputEncoding (code page 949 on a Korean console), so use UTF-8 during the call and restore it afterwards.
# Setting it fails when there is no console; then nothing is changed.
$savedEncoding = $null
try {
    $savedEncoding = [Console]::OutputEncoding
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false
} catch { $savedEncoding = $null }
$ErrorActionPreference = 'Continue'
try {
    & $exe @exeArgs $setup $action --python $python --home $HOME --claude-dir $claudeDir @flags
    $code = $LASTEXITCODE
} finally {
    $ErrorActionPreference = 'Stop'
    if ($savedEncoding) { try { [Console]::OutputEncoding = $savedEncoding } catch { } }
}
# Pass setup.py's exit code through unchanged. setup.py already printed why and what to do, so no PowerShell error
# block is added (a throw would also turn every code into 1)
if ($code -ne 0) { exit $code }
