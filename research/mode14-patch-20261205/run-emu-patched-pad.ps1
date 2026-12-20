# Import emu-image-pad.bin (patched plaintext) into a throwaway project (no analysis) and run mode14-test.txt on it.
$k = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path; $o = "$k\research\full-decompile-20261204"; $p = "$k\research\mode14-patch-20261205"
$env:JAVA_HOME = (Get-ChildItem "$k\tools\jdk-25" -Directory | Select-Object -First 1).FullName
if (-not (Test-Path "$env:JAVA_HOME\bin\java.exe")) { $env:JAVA_HOME = "$k\tools\jdk-25" }
$env:APPDATA = "$o\ghidra-profile\Roaming"; $env:LOCALAPPDATA = "$o\ghidra-profile\Local"
New-Item -ItemType Directory -Force "$p\emu-project" | Out-Null
& "$k\tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC\support\analyzeHeadless.bat" "$p\emu-project" Mode14Pad `
  -import "$p\emu-image-pad.bin" -overwrite -noanalysis `
  -processor "pi32v2:LE:32:default" -loader BinaryLoader -loader-baseAddr 0x1E00120 `
  -scriptPath "$p\scripts" `
  -preScript GK10SetupMemory.java "$k\firmware\GK10-Lite-98-mask-rom-110000-1127FF.bin" `
  -postScript GK10Emu.java "$p\mode14-test.txt" "$p\mode14-test-pad.out.txt" `
  -log "$env:TEMP\mode14-emu.log" *> "$p\emu-console.txt"
Select-String -Path "$p\emu-console.txt" -Pattern "SUMMARY|Exception|error:|results" | ForEach-Object { $_.Line }
