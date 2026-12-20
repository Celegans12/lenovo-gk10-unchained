<# Send the sibling updater's single boot-entry frame to exact B001 MI_00; do not run the updater. #>
param([string]$OutputPath = (Join-Path $PSScriptRoot 'boot-entry-receipt.json'))
$ErrorActionPreference = 'Stop'
if (-not ('Gk10BootProbe' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;
public static class Gk10BootProbe {
  [StructLayout(LayoutKind.Sequential)] struct Ov { public UIntPtr A,B; public uint C,D; public IntPtr Event; }
  public class Result { public string Error,SentHex,ReceivedHex; public bool Opened,WriteComplete,ReadComplete,TimedOut; public uint Written,Read; }
  [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern SafeFileHandle CreateFileW(string p,uint a,uint s,IntPtr x,uint d,uint f,IntPtr t);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool WriteFile(SafeFileHandle h,IntPtr b,uint n,out uint done,IntPtr ov);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool ReadFile(SafeFileHandle h,IntPtr b,uint n,out uint done,IntPtr ov);
  [DllImport("kernel32.dll",SetLastError=true)] static extern IntPtr CreateEventW(IntPtr a,bool manual,bool initial,string name);
  [DllImport("kernel32.dll",SetLastError=true)] static extern uint WaitForSingleObject(IntPtr h,uint ms);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool CancelIoEx(SafeFileHandle h,IntPtr ov);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool GetOverlappedResult(SafeFileHandle h,IntPtr ov,out uint done,bool wait);
  [DllImport("kernel32.dll",SetLastError=true)] static extern bool CloseHandle(IntPtr h);
  static string Hex(byte[] data,int len) { var b=new byte[len]; Array.Copy(data,b,len); return BitConverter.ToString(b).Replace("-"," "); }
  static bool Transfer(SafeFileHandle h,bool write,byte[] data,uint ms,out uint done,out string error,out bool timeout) {
    done=0; error=null; timeout=false; IntPtr b=IntPtr.Zero,ov=IntPtr.Zero,ev=IntPtr.Zero; bool reclaim=true;
    try {
      b=Marshal.AllocHGlobal(data.Length); if(write) Marshal.Copy(data,0,b,data.Length);
      ev=CreateEventW(IntPtr.Zero,true,false,null); if(ev==IntPtr.Zero) {error="CreateEvent "+Marshal.GetLastWin32Error();return false;}
      ov=Marshal.AllocHGlobal(Marshal.SizeOf(typeof(Ov))); Marshal.StructureToPtr(new Ov{Event=ev},ov,false);
      bool ok=write ? WriteFile(h,b,(uint)data.Length,out done,ov) : ReadFile(h,b,(uint)data.Length,out done,ov);
      if(!ok) {
        int code=Marshal.GetLastWin32Error(); if(code!=997) {error=(write?"WriteFile ":"ReadFile ")+code;return false;}
        uint w=WaitForSingleObject(ev,ms);
        if(w!=0) {timeout=w==258; CancelIoEx(h,ov); if(WaitForSingleObject(ev,5000)!=0) reclaim=false; error=timeout?"timeout":"wait failed";return false;}
        if(!GetOverlappedResult(h,ov,out done,false)) {error="GetOverlappedResult "+Marshal.GetLastWin32Error();return false;}
      }
      if(!write && done>0) Marshal.Copy(b,data,0,(int)Math.Min(done,(uint)data.Length));
      return true;
    } finally {if(reclaim) {if(ov!=IntPtr.Zero) Marshal.FreeHGlobal(ov); if(b!=IntPtr.Zero) Marshal.FreeHGlobal(b); if(ev!=IntPtr.Zero) CloseHandle(ev);}}
  }
  public static Result Run(string path) {
    var r=new Result(); var sent=new byte[65];
    byte[] q=new byte[]{0xFF,0xEE,0xDD,0xCC};
    Array.Copy(q,0,sent,1,q.Length); r.SentHex=Hex(sent,sent.Length);
    using(var h=CreateFileW(path,0xC0000000,3,IntPtr.Zero,3,0x40000000,IntPtr.Zero)) {
      if(h.IsInvalid) {r.Error="CreateFile "+Marshal.GetLastWin32Error();return r;} r.Opened=true;
      uint n; string error; bool timeout; r.WriteComplete=Transfer(h,true,sent,2000,out n,out error,out timeout);r.Written=n;
      if(!r.WriteComplete) {r.Error=error;r.TimedOut=timeout;return r;}
      return r;
    }
  }
}
'@
}
$matches=@(Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match '^HID\\VID_1A2C&PID_B001&MI_00\\' })
if($matches.Count -ne 1) {throw "Expected one present B001 MI_00 interface; found $($matches.Count)"}
$instance=$matches[0].InstanceId
$path='\\?\'+($instance -replace '\\','#')+'#{4d1e55b2-f16f-11cf-88cb-001111000030}'
$result=[Gk10BootProbe]::Run($path)
$observations=@()
for($i=0;$i -lt 12;$i++) {
  $devices=@(Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -match 'VID_1A2C&PID_B001|VID_4C4A&PID_2342|BR23UBOOT' } | ForEach-Object { [pscustomobject]@{Status=$_.Status;Class=$_.Class;FriendlyName=$_.FriendlyName;InstanceId=$_.InstanceId} })
  $observations+= [pscustomobject]@{atUtc=[DateTimeOffset]::UtcNow.ToString('o');devices=$devices}
  Start-Sleep -Milliseconds 500
}
$receipt=[pscustomobject]@{capturedAtUtc=[DateTimeOffset]::UtcNow.ToString('o');instanceId=$instance;purpose='One exact FF EE DD CC boot-entry frame, no firmware payload';result=$result;observations=$observations}
$dir=Split-Path -Parent $OutputPath; if($dir){New-Item -ItemType Directory -Force -Path $dir | Out-Null}
$receipt | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $OutputPath -Encoding utf8
$receipt | ConvertTo-Json -Depth 5
