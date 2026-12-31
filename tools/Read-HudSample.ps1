# Read only. No backend change, no reset, no key input, no capture, no remote requests.
[CmdletBinding()]
param([ValidateRange(2,3600)][int]$Seconds=75,[ValidateRange(1,65535)][int]$Port=39421,[ValidatePattern('^[a-zA-Z0-9_-]{1,36}$')][string]$Tag="full")
$ErrorActionPreference="Stop"
function Read-AssistantStatus([string]$PathPart) {
    $req=[System.Net.HttpWebRequest]::Create("http://127.0.0.1:$Port/api/$PathPart")
    $req.Method='GET'
    $req.AllowAutoRedirect=$false
    $req.Proxy=$null
    $req.Timeout=1100
    $req.ReadWriteTimeout=1100
    $resp=$req.GetResponse()
    try {
        if ([int]$resp.StatusCode -ne 200){throw 'Unexpected local response'}
        $rd=[System.IO.StreamReader]::new($resp.GetResponseStream(),[Text.Encoding]::UTF8)
        try {return ($rd.ReadToEnd() | ConvertFrom-Json)} finally {$rd.Dispose()}
    } finally {$resp.Dispose()}
}
$owner=@(Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort $Port -State Listen | Select-Object -ExpandProperty OwningProcess -Unique)
if ($owner.Count -ne 1) {throw 'No unique local listener'}
$pa=Get-Process -Id $owner[0]
if ($pa.ProcessName -ne "PlayAssistant"){throw 'Expected PlayAssistant on this port'}
$version=(Read-AssistantStatus 'health').version
$boot=(Get-CimInstance -ClassName Win32_OperatingSystem).LastBootUpTime
$cfg=Read-AssistantStatus 'settings/overlay'
$first=Read-AssistantStatus 'diagnostics/hud'
if (!$first.telemetry -or $first.telemetry.diag_build_version -ne $version){throw 'No matching telemetry'}
if (-not ("HudReaderGuiStats" -as [type])) {
    Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class HudReaderGuiStats { [DllImport("user32.dll")] public static extern uint GetGuiResources(IntPtr hProcess, uint uiFlags); }'
}
$path=Join-Path (Get-Location).Path ("hud-"+$Tag+"-"+[DateTime]::UtcNow.ToString("yyyyMMdd-HHmmss-fff")+".csv")
if (Test-Path -LiteralPath $path) {throw 'A file with this name already exists'}
$plain=('hud_diag_mode diag_generation diag_elapsed_ms requested_compositor_backend compositor_backend requested_capture_backend capture_backend governor_state compass_poll_ms dxgi_duplication_active dxgi_holding_frame compass_visible map_visible render_marker_config player_position_known compass_beacons_visible' -split ' ')
$counts=('compass_frames compass_sprite_uploads compass_sprite_moves compass_dcomp_commits compass_submit_failures compass_capture_attempts compass_capture_successes compass_prev_slot_reuses compass_dxgi_unchanged_skips compass_detect_attempts compass_detect_failures compass_skipped_unchanged compass_rate_limited_skips compass_beacon_pos_fixes compass_beacon_heading_assists dxgi_access_lost_count map_indicator_probes map_patch_probes map_full_captures map_pins_uploads full_screen_captures' -split ' ')
$stageNames=('slot_age queue_wait capture detect render submit e2e_capture_to_submit' -split ' ')
$csvVersion=@{}
if($PSVersionTable.PSVersion.Major -lt 6){$csvVersion['NoTypeInformation']=$true}
$timer=[Diagnostics.Stopwatch]::StartNew()
$prev=$null
Write-Host "Started $version - recording to $path"
for ($i=0;$i -le $Seconds;$i++){
    $delay=$i*1000-$timer.ElapsedMilliseconds
    if ($delay -gt 0){Start-Sleep -Milliseconds $delay}
    if ($pa.HasExited){Write-Warning "App restarted or closed. Ending sample.";break}
    $pa.Refresh()
    $now=Get-Date
    $row=[ordered]@{utc=$now.ToUniversalTime().ToString("o"); elapsed_ms=$timer.ElapsedMilliseconds; status='ok';version=$version;tag=$Tag;boot_min=[math]::Round(($now-$boot).TotalMinutes,2);app_min=[math]::Round(($now-$pa.StartTime).TotalMinutes,2);private_mib=[math]::Round($pa.PrivateMemorySize64/1MB,2);ws_mib=[math]::Round($pa.WorkingSet64/1MB,2);handles=$pa.HandleCount;gdi_objects=[HudReaderGuiStats]::GetGuiResources($pa.Handle,0);user_objects=[HudReaderGuiStats]::GetGuiResources($pa.Handle,1);cpu_s=[math]::Round($pa.TotalProcessorTime.TotalSeconds,3);initial_filter=$cfg.compass_filter_mode;initial_primary_only=$cfg.compass_primary_only;initial_bookmarks=$cfg.compass_show_bookmarks}
    $t=$null
    try {$d=Read-AssistantStatus 'diagnostics/hud';$t=$d.telemetry;if ($null -eq $t -or $t.diag_build_version -ne $version){throw "invalid snapshot"}}
    catch {$row.status='unavailable';$t=$null}
    foreach($field in $plain){$row[$field]=$t.$field}
    foreach($field in $counts){
        $row[$field]=$t.$field
        $value=$null
        if($null -ne $prev -and $null -ne $t -and $prev.diag_generation -eq $t.diag_generation -and $null -ne $prev.$field -and $null -ne $t.$field -and $t.$field -ge $prev.$field){$value=[int64]$t.$field-[int64]$prev.$field}
        $row["delta_"+$field]=$value
    }
    foreach($s in $stageNames){foreach($metric in @("samples","p50_us","p99_us")){$row[$s+"_"+$metric]=$t.compass_stage_stats.$s.$metric}}
    $row["http_and_read_ms"]=$timer.ElapsedMilliseconds-$row.elapsed_ms
    if($i -eq 0){[pscustomobject]$row | Export-Csv -LiteralPath $path @csvVersion -Encoding UTF8 -NoClobber}
    else {[pscustomobject]$row | Export-Csv -LiteralPath $path @csvVersion -Encoding UTF8 -Append}
    $prev=$t
}
Write-Host "Saved $path"
