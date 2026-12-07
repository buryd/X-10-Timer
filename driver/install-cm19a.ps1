# Bind WinUSB to the X10 CM19A only: USB VID 0BC7, PID 0002.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $root 'install-log.txt'
$zadig = Join-Path $root 'zadig.exe'

function Write-Log($message) {
    $line = '{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $message
    Add-Content -Path $log -Value $line -Encoding ascii
}

Set-Content -Path $log -Value 'CM19A WinUSB install' -Encoding ascii

try {
    Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class ZadigWin {
    public delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("kernel32.dll")] public static extern IntPtr GetStdHandle(int n);
    [DllImport("kernel32.dll")] public static extern bool GetConsoleMode(IntPtr h, out uint mode);
    [DllImport("kernel32.dll")] public static extern bool SetConsoleMode(IntPtr h, uint mode);
    [DllImport("kernel32.dll")] public static extern IntPtr GetConsoleWindow();
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmd);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc lp, IntPtr l);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr h, EnumProc lp, IntPtr l);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassName(IntPtr h, StringBuilder s, int n);
    [DllImport("user32.dll")] public static extern IntPtr GetDlgItem(IntPtr h, int id);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, uint msg, IntPtr w, IntPtr l);
    [DllImport("user32.dll", CharSet=CharSet.Unicode, EntryPoint="SendMessage")]
    public static extern IntPtr SendGetText(IntPtr h, uint msg, IntPtr w, StringBuilder text);
    public static string Text(IntPtr h) {
        var sb = new StringBuilder(512);
        GetWindowText(h, sb, sb.Capacity);
        return sb.ToString();
    }
    public static string ControlText(IntPtr h) {
        var sb = new StringBuilder(8192);
        SendGetText(h, 0x000D, (IntPtr)sb.Capacity, sb);
        return sb.ToString();
    }
    public static string Class(IntPtr h) {
        var sb = new StringBuilder(256);
        GetClassName(h, sb, sb.Capacity);
        return sb.ToString();
    }
}
"@

    $console = [ZadigWin]::GetStdHandle(-10)
    $mode = [uint32]0
    if ([ZadigWin]::GetConsoleMode($console, [ref]$mode)) {
        [void][ZadigWin]::SetConsoleMode($console, ($mode -band (-bnot 0x40)) -bor 0x80)
    }
    $conHwnd = [ZadigWin]::GetConsoleWindow()
    if ($conHwnd -ne [IntPtr]::Zero) { [void][ZadigWin]::ShowWindow($conHwnd, 0) }

    Write-Log 'started'
    Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe'" |
        Where-Object { $_.ProcessId -ne $PID -and $_.CommandLine -like '*install-cm19a.ps1*' } |
        ForEach-Object {
            Write-Log "stopping stuck installer $($_.ProcessId)"
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    Get-Process -Name 'zadig','zadig-2.9' -ErrorAction SilentlyContinue |
        Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1

    if (-not (Test-Path $zadig)) {
        Write-Log "missing $zadig"
        exit 2
    }
    Unblock-File -Path $zadig

    $proc = Start-Process -FilePath $zadig -WorkingDirectory $root -PassThru
    Write-Log "zadig pid $($proc.Id)"

    $script:found = [IntPtr]::Zero
    function Find-ZadigWindow {
        $script:found = [IntPtr]::Zero
        $callback = [ZadigWin+EnumProc]{
            param($hWnd, $lParam)
            if ([ZadigWin]::Text($hWnd) -eq 'Zadig') {
                $combo = [ZadigWin]::GetDlgItem($hWnd, 1001)
                if ($combo -ne [IntPtr]::Zero) { $script:found = $hWnd }
            }
            return $true
        }
        [void][ZadigWin]::EnumWindows($callback, [IntPtr]::Zero)
        return $script:found
    }

    $hwnd = [IntPtr]::Zero
    $deadline = (Get-Date).AddSeconds(25)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 400
        $hwnd = Find-ZadigWindow
        if ($hwnd -ne [IntPtr]::Zero) { break }
    }
    if ($hwnd -eq [IntPtr]::Zero) {
        Write-Log 'Zadig window did not appear'
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        exit 3
    }
    Write-Log 'window open'

    $combo = [ZadigWin]::GetDlgItem($hwnd, 1001)
    $vidBox = [ZadigWin]::GetDlgItem($hwnd, 1002)
    $pidBox = [ZadigWin]::GetDlgItem($hwnd, 1003)
    $info = [ZadigWin]::GetDlgItem($hwnd, 1004)
    $install = [ZadigWin]::GetDlgItem($hwnd, 1009)
    $target = [ZadigWin]::GetDlgItem($hwnd, 1011)

    # Zadig selects the only driverless device itself. Read that; do not
    # send a selection change, which wedged the window last time.
    $vid = ''
    $devPid = ''
    $targetName = ''
    $deadline = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 500
        $vid = [ZadigWin]::ControlText($vidBox).Trim()
        $devPid = [ZadigWin]::ControlText($pidBox).Trim()
        $targetName = [ZadigWin]::ControlText($target).Trim()
        $count = [int][ZadigWin]::SendMessage($combo, 0x0146, [IntPtr]::Zero, [IntPtr]::Zero)
        Write-Log "seen count=$count vid=$vid pid=$devPid target='$targetName' device='$([ZadigWin]::ControlText($combo))'"
        if ($vid -eq '0BC7' -and $devPid -eq '0002') { break }
    }
    if ($vid -ne '0BC7' -or $devPid -ne '0002') {
        Write-Log 'CM19A 0BC7/0002 was not the device Zadig selected'
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        exit 6
    }
    if ($targetName -notmatch 'WinUSB') {
        Write-Log "refusing to install '$targetName'"
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        exit 5
    }

    Write-Log ("clicking " + [ZadigWin]::ControlText($install))
    [void][ZadigWin]::PostMessage($install, 0x00F5, [IntPtr]::Zero, [IntPtr]::Zero)

    $done = $false
    $deadline = (Get-Date).AddSeconds(120)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 1
        $blob = [ZadigWin]::ControlText($info)
        if ($blob -match 'SUCCESS') {
            Write-Log 'result success'
            $done = $true
            break
        }
        if ($blob -match 'FAILED|Cancelled') {
            Write-Log 'result failed'
            Write-Log $blob
            break
        }
        # A certificate or driver prompt from Zadig uses a Close/Yes button.
        $script:extra = @()
        $scan = [ZadigWin+EnumProc]{
            param($hWnd, $lParam)
            $title = [ZadigWin]::Text($hWnd)
            if ($title -and $title -ne 'Zadig') { $script:extra += $title }
            return $true
        }
        [void][ZadigWin]::EnumWindows($scan, [IntPtr]::Zero)
        if ($script:extra.Count -gt 0) { Write-Log ("dialogs: " + ($script:extra -join ' | ')) }
    }
    if (-not $done) {
        Write-Log 'install did not report success'
        Write-Log ([ZadigWin]::ControlText($info))
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        exit 8
    }

    Start-Sleep -Seconds 1
    Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
    Write-Log 'finished'
    exit 0
}
catch {
    Write-Log ("ERROR " + $_.Exception.Message)
    exit 9
}
