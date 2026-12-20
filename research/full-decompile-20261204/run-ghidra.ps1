# Rebuilds the GK10Full Ghidra project and re-exports the decompile into .\output.
# Takes about a minute. Applies naming\names.tsv (built by naming\merge_names.py).
# Overwrites the GK10Full project's program each run, so make name changes in the .tsv files, not in the GUI.
$k = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path; $o = "$k\research\full-decompile-20261204"
$env:JAVA_HOME = (Get-ChildItem "$k\tools\jdk-25" -Directory | Select-Object -First 1).FullName
if (-not (Test-Path "$env:JAVA_HOME\bin\java.exe")) { $env:JAVA_HOME = "$k\tools\jdk-25" }
$env:APPDATA = "$o\ghidra-profile\Roaming"; $env:LOCALAPPDATA = "$o\ghidra-profile\Local"
& "$k\tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC\support\analyzeHeadless.bat" $o GK10Full `
  -import "$k\firmware\GK10-Lite-98-app.bin" -overwrite `
  -processor "pi32v2:LE:32:default" -loader BinaryLoader -loader-baseAddr 0x1E00120 `
  -scriptPath "$o\scripts" `
  -preScript GK10SetupMemory.java "$k\firmware\GK10-Lite-98-mask-rom-110000-1127FF.bin" `
  -preScript GK10SeedFunctions.java "$o\scripts\seeds.txt" `
  -postScript GK10ApplyNames.java "$o\naming\names.tsv" `
  -postScript GK10ApplyTypes.java "$o\sdkapp\sdk-types.gdt" `
  -postScript GK10Export.java "$o\output" `
  -log "$o\ghidra-run.log" -analysisTimeoutPerFile 1500 *> "$o\ghidra-console.txt"
Get-Content "$o\naming\apply-log.txt" -Tail 1
Get-Content "$o\sdkapp\types-log.txt" -Tail 1
Get-Content "$o\output\stats.txt"
