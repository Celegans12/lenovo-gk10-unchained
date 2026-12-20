# GK10 offline test bench runner. Opens the GK10Full project read-only (no analysis, nothing saved) and runs
# GK10Emu.java on each spec file; results go to emu\results\<spec>.out.txt. -Scan also runs GK10EmuScan.java
# (static list of the SLEIGH gaps the bench corrects) into emu\results\static-scan.txt.
#   & .\run-emu.ps1 tests\battery.txt tests\libc.txt
#   & .\run-emu.ps1 -Scan
# Offline only: nothing here talks to the keyboard. Ghidra's log/console go to %TEMP% (they are large).
param([switch]$Scan, [Parameter(ValueFromRemainingArguments = $true)][string[]]$Specs)
$k = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path; $o = "$k\research\full-decompile-20261204"; $e = "$o\emu"
$env:JAVA_HOME = (Get-ChildItem "$k\tools\jdk-25" -Directory | Select-Object -First 1).FullName
if (-not (Test-Path "$env:JAVA_HOME\bin\java.exe")) { $env:JAVA_HOME = "$k\tools\jdk-25" }
$env:APPDATA = "$o\ghidra-profile\Roaming"; $env:LOCALAPPDATA = "$o\ghidra-profile\Local"
$scriptArgs = @()
foreach ($s in $Specs) {
  $p = (Resolve-Path (Join-Path $e $s) -ErrorAction SilentlyContinue)
  if (-not $p) { $p = Resolve-Path $s }
  $scriptArgs += @("-postScript", "GK10Emu.java", "$p")
}
if ($Scan) { $scriptArgs += @("-postScript", "GK10EmuScan.java", "$e\results\static-scan.txt") }
if ($scriptArgs.Count -eq 0) { Write-Output "nothing to run: give spec files and/or -Scan"; return }
New-Item -ItemType Directory -Force "$e\results" | Out-Null
$console = "$env:TEMP\gk10-emu-console.txt"
& "$k\tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC\support\analyzeHeadless.bat" $o GK10Full `
  -process GK10-Lite-98-app.bin -noanalysis -readOnly -scriptPath $e @scriptArgs `
  -log "$env:TEMP\gk10-emu.log" *> $console
Select-String -Path $console -Pattern "SUMMARY|SCAN |Exception|error:" | ForEach-Object { $_.Line }
