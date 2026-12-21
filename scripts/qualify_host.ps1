# Read-only Windows host qualification for LAOP (Phase 0).
#
# Changes nothing. Run from a normal (non-admin) PowerShell:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\qualify_host.ps1
# Optionally save output OUTSIDE the repository:
#   ... -File scripts\qualify_host.ps1 | Tee-Object $env:LOCALAPPDATA\laop\host.txt

function Section($name) { Write-Output "`n== $name" }

Section "Timestamp"
Get-Date -Format o

Section "OS"
$os = Get-CimInstance Win32_OperatingSystem
"{0} build {1}" -f $os.Caption, $os.BuildNumber

Section "CPU / board"
Get-CimInstance Win32_Processor | Select-Object Name, NumberOfCores, NumberOfLogicalProcessors, MaxClockSpeed | Format-Table -AutoSize
Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer, Product | Format-Table -AutoSize

Section "Memory modules"
Get-CimInstance Win32_PhysicalMemory |
  Select-Object DeviceLocator, @{n='GB';e={$_.Capacity/1GB}}, Speed, ConfiguredClockSpeed |
  Format-Table -AutoSize

Section "GPU"
Get-CimInstance Win32_VideoController | Select-Object Name, DriverVersion | Format-Table -AutoSize
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
  nvidia-smi --query-gpu=name,driver_version,memory.total,memory.used,power.limit --format=csv
}

Section "Physical disks"
Get-PhysicalDisk | Select-Object FriendlyName, MediaType, BusType,
  @{n='GB';e={[math]::Round($_.Size/1GB)}}, HealthStatus | Format-Table -AutoSize

Section "Volumes"
Get-Volume | Where-Object DriveLetter |
  Select-Object DriveLetter, FileSystemLabel, FileSystem,
  @{n='SizeGB';e={[math]::Round($_.Size/1GB)}}, @{n='FreeGB';e={[math]::Round($_.SizeRemaining/1GB)}} |
  Format-Table -AutoSize

Section "WSL distributions and VHDX location"
Get-ChildItem HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss -ErrorAction SilentlyContinue | ForEach-Object {
  $p = Get-ItemProperty $_.PSPath
  "{0} -> {1}" -f $p.DistributionName, $p.BasePath
}

Section "Power / sleep"
powercfg /a
powercfg /q SCHEME_CURRENT SUB_SLEEP STANDBYIDLE | Select-String 'Current AC'
powercfg /q SCHEME_CURRENT SUB_SLEEP HIBERNATEIDLE | Select-String 'Current AC'

Section "Relevant processes / listeners"
Get-Process -Name ollama*, tailscale*, docker* -ErrorAction SilentlyContinue | Select-Object Name, Id | Format-Table -AutoSize
Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
  Where-Object { $_.LocalPort -in 11434, 5432, 8000, 8080 } |
  Select-Object LocalAddress, LocalPort, OwningProcess | Format-Table -AutoSize

Section "Tailscale"
if (Get-Command tailscale -ErrorAction SilentlyContinue) { tailscale version; tailscale status } else { "tailscale MISSING" }

"`nDone (read-only)."
