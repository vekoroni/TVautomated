# AVSHUNTER - produce the macro inputs that used to come from the Colab notebooks, then
# rebuild the macro packet and the ETF macro board. Replaces: open Colab, run each notebook,
# download the files, copy them into dropbox\market_data.
#
# Runs twice per US session:
#   PostClose  after the close (default start 16:30 ET, latest start 23:30 ET) - the evening
#              record, built after the evening pipeline has written the day's prices.
#   PreOpen    before the open (default start 09:05 ET, latest start 09:15 ET) - picks up the
#              overnight session (Asia, London/Europe, FX) and the 08:30 ET releases, and must
#              finish before the open and the morning pipeline.
# Task Scheduler runs in UK time while the targets are US times; the two clocks shift on
# different dates. Start the task early and let the runner wait: it converts -StartAtET to
# local time every run, so the clock-change weeks need no schedule edits.
#
# Every producer writes straight into dropbox\market_data and reads keys from the user
# environment or the repo .env (FRED_API_KEY, POLYGON_API_KEY, MARKETDATA_API_KEY;
# ANTHROPIC_API_KEY for build_macro_json.py). Each step receives AVSH_RUN_SESSION and
# AVSH_SESSION_CUTOFF: the last COMPLETED US session at the start time (repo xnys_calendar), so a
# pre-open run measures from the previous close and never treats a partial "today" bar (pre-market
# trades, overnight VIX) as a finished session. A PreOpen run stops (exit 6) when the cut-off
# cannot be computed; a PostClose run warns and runs uncut. AVSH_US_CLOSE_UTC is that session's
# close instant (13:00 ET on half days): the overnight capture measures from it.
#
# Usage:
#   .\Run-MacroInputs.ps1 -Session PostClose        # evening run (waits until 16:30 ET)
#   .\Run-MacroInputs.ps1 -Session PreOpen          # morning run (waits until 09:05 ET)
#   .\Run-MacroInputs.ps1                           # -Session Auto: PreOpen before 09:30 ET, else PostClose
#                                                     (with -Force, name the session: Auto after 09:30 ET picks PostClose)
#   .\Run-MacroInputs.ps1 -PlanOnly                 # show the session decision and steps; runs nothing
#   .\Run-MacroInputs.ps1 -StartAtET 08:45 -LatestStartET 09:05   # move the window
#   .\Run-MacroInputs.ps1 -PipelineWaitMinutes 45   # how long to wait for a running pipeline (default 30)
#   .\Run-MacroInputs.ps1 -Sequential               # producers one after another (v1 behaviour)
#   .\Run-MacroInputs.ps1 -Now                      # manual run: readiness report, then start at once (asks Y/N)
#   .\Run-MacroInputs.ps1 -Now -Yes                 # same without the question
#   .\Run-MacroInputs.ps1 -Now -Yes -AllowHolidayOffSession  # explicit manual holiday build; last completed session, never scored PostClose
#   .\Run-MacroInputs.ps1 -SkipGex / -SkipBonds / -SkipRotationFlag / -SkipCleanup   # leave out a default step
#   (-WithGex / -WithBonds are still accepted; GEX and bonds run by default since 19 Oct 2026)
#   .\Run-MacroInputs.ps1 -SkipMacroJson / -SkipBoard
#   .\Run-MacroInputs.ps1 -AllowIntraday            # allow a run during US regular hours (bars partial)
#   .\Run-MacroInputs.ps1 -ProducerTimeoutMinutes 45
#   .\Run-MacroInputs.ps1 -Session PreOpen -Force    # late run: start now, ignore -LatestStartET
#   .\Run-MacroInputs.ps1 -Session PostClose -Force  # late evening run (after 23:30 ET)
#
# -Force (14 Oct 2026) is for a run that missed its window. It starts at once (no wait for
# -StartAtET), ignores the latest-start limit (no exit 4), and waits for a running pipeline for the
# full -PipelineWaitMinutes instead of stopping at the latest start. It does NOT lift the other
# safety checks: weekday US holidays still skip, US regular hours still need -AllowIntraday, and the
# session cut-off is still computed at the real start time (a PreOpen run without it still exits 6).
# A forced run is marked in the console, the log file name (..._forced_...) and AVSH_RUN_FORCED=1.
#
# Before anything runs: (1) today must be an XNYS session (repo xnys_calendar; weekday US holidays
# exit 0 as SKIPPED). Weekends are different (ACK 10 Oct 2026): there is no US session, so the
# windows, the regular-hours guard and the skip do not apply - a weekend run starts at once, cuts at
# the last completed session (Friday) and is labelled OffSession, so the board files an off-session
# build and never overwrites Friday's scored evening record; (2) not during US regular hours 09:30-16:15 ET unless
# -AllowIntraday; (3) not after -LatestStartET (exit 4); wait until -StartAtET; (4) if
# intelligent_orchestrator.py or a backfill is running, wait up to -PipelineWaitMinutes
# (never past -LatestStartET) and stop with exit 5 if it is still running.
# Clock changes (10 Nov 2026): a run started during regular hours whose start time is after 16:15 ET (PostClose)
# waits for that start time instead of stopping with exit 3, so a UK-time task survives the UK/US clock changes.
#
# Three phases:
#   1. setup (in order): GEX from stored chains (no API calls).
#   2. producers, IN PARALLEL: VIX engine, regime model, market intelligence, liquidity monitor,
#      macro module, Fung-Hsieh filter; each logs to logs\scheduled\macro_inputs_<time>\,
#      copied into the transcript one step at a time afterwards. -ProducerTimeoutMinutes
#      stops a producer that hangs.
#   3. merge and publish (in order): bond state + auction calendar (--verbose; after the producers so its
#      Polygon calls do not share a minute with theirs), FRED monitor (merges the producers into
#      avsh_macro_master.csv), build_macro_json.py, rapid_rotation_flag.py (patches the rebuilt packet;
#      exit 1 = ROTATION_BUILDING, 2 = SPECULATOR_ROTATION_ACTIVE are flag levels, not failures), the board.
#
# -Now (19 Oct 2026, ACK: "a function where I can run manually"): prints a readiness report for this moment
# (US pre-market open or not, today's releases not out yet, inputs that are stale or missing; from
# macro_board.readiness), asks "Run now? (Y/N)" unless -Yes, then starts at once like -Force. During US regular
# hours the confirmation also allows the intraday run (today's bars are partial; it is never the scored record).
# Exit codes: 0 done or skipped (not a session day), 1 a step failed, 2 venv missing,
# 3 refused during regular hours, 4 past the latest start, 5 pipeline still running,
# 6 PreOpen without a session cut-off; 7 budget/unchanged-attempt refusal. With -Force, exit 4 never fires.

param(
    [ValidateSet("Auto", "PostClose", "PreOpen")]
    [string]$Session = "Auto",
    [string]$StartAtET = "",
    [string]$LatestStartET = "",
    [int]$PipelineWaitMinutes = 30,
    [switch]$PlanOnly,
    [switch]$Sequential,
    [switch]$WithGex,            # default since 19 Oct 2026; kept so older commands still work
    [switch]$WithBonds,          # default since 19 Oct 2026; kept so older commands still work
    [switch]$SkipGex,
    [switch]$SkipBonds,
    [switch]$SkipRotationFlag,
    [switch]$SkipCleanup,        # leave out the 10-session clean-up (20 Nov 2026)
    [switch]$Now,                # manual run: readiness report, Y/N, then start at once (see header)
    [switch]$Yes,                # with -Now: do not ask
    [string]$MacroDeliveryManifest = "", # local/synced manifest or configured HTTPS manifest
    [switch]$ResearchDeliveryOnly, # exact-byte transfer + advisory view; no provider/model jobs
    [switch]$SkipMacroJson,
    [switch]$SkipBoard,
    [switch]$AllowIntraday,
    [switch]$AllowHolidayOffSession, # opt-in only on a calendar-confirmed non-session; schedule remains unchanged
    [switch]$Force,              # late run: start now and ignore -LatestStartET (see header)
    [int]$ProducerTimeoutMinutes = 60,
    [string]$NowET = ""          # testing only: pretend it is this US Eastern time, "yyyy-MM-dd HH:mm"
)

$ErrorActionPreference = "Stop"
$repoRoot   = $PSScriptRoot
$venvPython = Join-Path $repoRoot "venv\Scripts\python.exe"
$colab      = Join-Path $repoRoot "Enhancements\colab"
$logDir     = Join-Path $repoRoot "logs\scheduled"

$etZone = [TimeZoneInfo]::FindSystemTimeZoneById("Eastern Standard Time")
$SessionDefaults = @{
    PostClose = @{ Start = "16:30"; Latest = "23:30" }
    PreOpen   = @{ Start = "09:05"; Latest = "09:15" }
}
$RegularOpen  = [TimeSpan]::new(9, 30, 0)
$RegularGuard = [TimeSpan]::new(16, 15, 0)     # after the close plus settlement of closing prints
$PreOpenWarn  = [TimeSpan]::new(9, 25, 0)
$PipelinePatterns = @("*intelligent_orchestrator.py*", "*backfill*")

function Get-NowET {
    if ($NowET) { return [DateTime]::ParseExact($NowET, "yyyy-MM-dd HH:mm", [Globalization.CultureInfo]::InvariantCulture) }
    return [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $etZone)
}

function Get-ETOnDate([DateTime]$EtNow, [string]$HHmm) {
    $t = [TimeSpan]::ParseExact($HHmm, "hh\:mm", [Globalization.CultureInfo]::InvariantCulture)
    return $EtNow.Date + $t
}

function Test-XnysSession([DateTime]$Day) {
    # One owner of the US trading calendar: avshunter.shared.xnys_calendar.
    if (-not (Test-Path $venvPython)) { return $null }
    $code = "import sys; from datetime import date; from avshunter.shared.xnys_calendar import is_xnys_session as f; sys.exit(0 if f(date.fromisoformat(sys.argv[1])) else 3)"
    Push-Location $repoRoot
    try {
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        & $venvPython -c $code ($Day.ToString("yyyy-MM-dd")) 2>&1 | Out-Null
        $ErrorActionPreference = $prev
        if ($LASTEXITCODE -eq 0) { return $true }
        if ($LASTEXITCODE -eq 3) { return $false }
        return $null
    } finally { Pop-Location }
}

function Get-XnysSessionHours([DateTime]$Day) {
    # The same exchange calendar owns actual close and the post-close safety guard.
    if (-not (Test-Path $venvPython)) { return $null }
    $code = "import sys; from datetime import date; from zoneinfo import ZoneInfo; from avshunter.shared.xnys_calendar import session_bounds; a,b=session_bounds(date.fromisoformat(sys.argv[1])); z=ZoneInfo('America/New_York'); print(a.astimezone(z).strftime('%H:%M'),b.astimezone(z).strftime('%H:%M'))"
    Push-Location $repoRoot
    try {
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $out = & $venvPython -B -c $code ($Day.ToString("yyyy-MM-dd")) 2>$null
        $ErrorActionPreference = $prev
        if ($LASTEXITCODE -ne 0) { return $null }
        if (("$out").Trim() -match '^(\d{2}:\d{2}) (\d{2}:\d{2})$') {
            return @{ Open = [TimeSpan]::Parse($Matches[1]); Close = [TimeSpan]::Parse($Matches[2]) }
        }
        return $null
    } finally { Pop-Location }
}

function Get-SessionCutoff([DateTime]$AtET) {
    # Last completed XNYS session at $AtET (US Eastern), "yyyy-MM-dd"; $null when unavailable.
    # Also sets $script:CutoffCloseUtc to that session's close instant ("yyyy-MM-ddTHH:mm:ssZ").
    $script:CutoffCloseUtc = $null
    if (-not (Test-Path $venvPython)) { return $null }
    $code = "import sys; from datetime import datetime; from zoneinfo import ZoneInfo; from avshunter.shared.xnys_calendar import session_state as s, session_bounds as b; d = s(datetime.fromisoformat(sys.argv[1]).replace(tzinfo=ZoneInfo(sys.argv[2])))[2]; print(d.isoformat(), b(d)[1].strftime('%Y-%m-%dT%H:%M:%SZ'))"
    Push-Location $repoRoot
    try {
        $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
        $out = & $venvPython -c $code ($AtET.ToString("yyyy-MM-ddTHH:mm:ss")) "America/New_York" 2>$null
        $ErrorActionPreference = $prev
        if ($LASTEXITCODE -ne 0) { return $null }
        $value = ("$out").Trim()
        if ($value -match '^(\d{4}-\d{2}-\d{2}) (\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z)$') {
            $script:CutoffCloseUtc = $Matches[2]
            return $Matches[1]
        }
        return $null
    } finally { Pop-Location }
}

function Get-PipelineProcesses {
    $found = @()
    try {
        $procs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction Stop
        foreach ($p in $procs) {
            foreach ($pat in $PipelinePatterns) {
                if ($p.CommandLine -and $p.CommandLine -like $pat) { $found += $p; break }
            }
        }
    } catch { }
    return $found
}

function New-Step([string]$Key, [string]$Name, [string]$Script, [string[]]$Arguments = @(), [int[]]$OkCodes = @(0), [string]$Note = "") {
    return @{ Key = $Key; Name = $Name; Script = $Script; Args = $Arguments; OkCodes = $OkCodes; Note = $Note }
}

function Show-Readiness([string]$ForSession) {
    # What a run started now will and will not have (macro_board.readiness; read-only).
    $ErrorActionPreference = "Continue"
    Push-Location $repoRoot
    try { & $venvPython -m macro_board.readiness --session $ForSession 2>&1 | ForEach-Object { "$_" } | Out-Host }
    catch { Write-Host "[WARN] readiness report unavailable: $($_.Exception.Message)" }
    finally { Pop-Location }
}

# -- Session decision ---------------------------------------------------------------------------
$etNow = Get-NowET
if ($Session -eq "Auto") {
    $Session = if ($etNow.TimeOfDay -lt $RegularOpen) { "PreOpen" } else { "PostClose" }
}
if (-not $StartAtET)     { $StartAtET = $SessionDefaults[$Session].Start }
if (-not $LatestStartET) { $LatestStartET = $SessionDefaults[$Session].Latest }
$startAt  = Get-ETOnDate $etNow $StartAtET
$latestAt = Get-ETOnDate $etNow $LatestStartET
$startAtLocal = [TimeZoneInfo]::ConvertTime($startAt, $etZone, [TimeZoneInfo]::Local)
$isSessionDay = Test-XnysSession $etNow
if ($AllowHolidayOffSession -and $isSessionDay -ne $false) {
    Write-Host "[STOPPED] Holiday off-session mode requires a calendar-confirmed XNYS non-session day; trading days or unknown calendar state are not allowed."
    exit 6
}
if ($isSessionDay -eq $true) {
    $hours = Get-XnysSessionHours $etNow
    if ($null -ne $hours) {
        $RegularOpen = $hours.Open
        $RegularGuard = $hours.Close.Add([TimeSpan]::FromMinutes(15))
    } elseif ($env:AVSH_FULL_BUILD_ID -and -not $PlanOnly) {
        Write-Host "[STOP] Scheduled exchange hours unavailable; nothing was run."
        exit 6
    }
}
# Weekends (ACK 10 Oct 2026): no US session, so no window, no regular-hours guard and no skip. The run
# measures from the last completed session and is labelled OffSession (producers print it; the board
# files an off-session build, never the scored evening record). Weekday XNYS holidays still skip
# unless a manual caller explicitly opts in; no scheduled task is given this switch.
$weekendOffSession = ($etNow.DayOfWeek -eq [DayOfWeek]::Saturday -or $etNow.DayOfWeek -eq [DayOfWeek]::Sunday) -and ($isSessionDay -ne $true)
$holidayOffSession = $AllowHolidayOffSession -and ($isSessionDay -eq $false) -and -not $weekendOffSession
$offSession = $weekendOffSession -or $holidayOffSession
$runLabel = if ($offSession) { "OffSession" } else { $Session }
if (-not $offSession -and ($Now -or $AllowIntraday) -and $etNow.TimeOfDay -ge $RegularOpen -and $etNow.TimeOfDay -lt $RegularGuard) { $runLabel = "Intraday" }
if ($Now) { $Force = $true }                   # -Now: a manual run starts at once (see header)
$forced = $Force -and -not $offSession          # weekends already start at once with no window
$lateBy = if ($forced -and $etNow -gt $latestAt) { $etNow - $latestAt } else { [TimeSpan]::Zero }

# -- Steps --------------------------------------------------------------------------------------
$deliveryPolicy = Get-Content -LiteralPath (Join-Path $repoRoot "config/macro_delivery_v1.json") -Raw | ConvertFrom-Json
$dataOnlyPublication = $deliveryPolicy.publication_mode -eq "DATA_ONLY"
$setup = @()
# Bonds run after the producers (see the publish steps): 19 Oct 2026, their Polygon calls seconds before the six
# producers coincided with HTTP 429s that wiped out market intelligence. Only the board reads the bond state.

$deliveryArgs = @()
if ($MacroDeliveryManifest) { $deliveryArgs += @("--manifest", $MacroDeliveryManifest) }
$setup += New-Step "research_delivery" "Macro research JSON delivery" (Join-Path $repoRoot "scripts\sync_macro_feeds.py") $deliveryArgs @(0, 2, 3) "exit 2 = DEGRADED; exit 3 = DEFERRED writer busy, retain accepted files"
# Active replacement research is validated by research_delivery before producers.
$setup += New-Step "research_v3" "Replacement research intake" (Join-Path $repoRoot "scripts\intake_macro_v3.py") @() @(0, 3) "exit 3 = DEFERRED v3 intake busy"
# Research must be accepted/deferred before GEX can fetch any reference chains.
if (-not $SkipGex)   { $setup += New-Step "gex"   "GEX (exact completed reference chains)" (Join-Path $repoRoot "scripts\refresh_completed_gex.py") @() @(0, 2) "exit 2 = unavailable GEX; last source remains flagged" }
# S2.3 (merged macro design, 27 Nov 2026): one FRED owner. The FRED monitor fetches and archives every series before the
# producers run; the producers and the bond state read that archive (contracts/fred_store.py) instead of calling FRED.
$setup += New-Step "fred_fetch" "FRED monitor v2.6 (fetch)" (Join-Path $colab "avshunter_fred_monitor_v2_6.py") @("--fetch-only")

$producers = @(
    (New-Step "vix"     "VIX engine v4.1"            (Join-Path $colab "avshunter_vix_engine_v4_1.py")),
    (New-Step "regime"  "Daily regime model v1.8"    (Join-Path $colab "avshunter_daily_regime_model_v1_8.py")),
    (New-Step "mi"      "Market intelligence v5.4.3" (Join-Path $colab "avshunter_market_intelligence_v5_4_3.py")),
    (New-Step "liq"     "Liquidity monitor v3.7"     (Join-Path $colab "avshunter_liquidity_monitor_v3_7.py")),
    (New-Step "macro"   "Macro module v2.8"          (Join-Path $colab "avshunter_macro_module_v2_8.py")),
    (New-Step "fh"      "Fung-Hsieh filter v1.4"     (Join-Path $colab "avshunter_fung_hsieh_filter_v1_4.py"))
)

$publish = @()
if (-not $SkipBonds) { $publish += New-Step "bonds" "Bond macro + calendar" (Join-Path $repoRoot "bond_macro_intelligence.py") @("--verbose") }
$publish += New-Step "fred" "FRED monitor v2.6 (merge; reuses the fetched archive)" (Join-Path $colab "avshunter_fred_monitor_v2_6.py") @("--merge-only")
$publish += New-Step "futures_refresh" "Market snapshot + reopening refresh" (Join-Path $repoRoot "scripts/refresh_futures_snapshot.py") @("--all-market-data") @(0, 2) "exit 2 = explicitly degraded futures evidence"
if (-not $SkipMacroJson -and -not $dataOnlyPublication) { $publish += New-Step "market_guard" "Current-run market freshness gate" (Join-Path $repoRoot "scripts/verify_macro_market_refresh.py") @() @(0) "FULL requires a current-run refresh and available source observations; otherwise stop before paid analysis/board" }
if (-not $SkipMacroJson -and $dataOnlyPublication) { $publish += New-Step "packet" "Macro packet (data-only; no model)" (Join-Path $repoRoot "scripts/publish_macro_data_only.py") }
if (-not $SkipMacroJson -and -not $dataOnlyPublication) { $publish += New-Step "packet" "Macro packet (build_macro_json)" (Join-Path $repoRoot "build_macro_json.py") @("--force", "--health-exit-code") @(0, 2) "exit 2 = DEGRADED macro evidence; inspect macro_health" }
if (-not $SkipRotationFlag) {
    $publish += New-Step "rrf" "Rapid rotation flag" (Join-Path $repoRoot "rapid_rotation_flag.py") @() @(0, 1, 2) "exit 1/2 = flag level, not a failure"
}
# 20 Nov 2026 (ACK: option B, Enhancements/macro_board/STALE_UNIVERSE_PRICES_root_cause_2026-11-20.md): before the board
# reads the price store, the board universe's completed sessions the store lacks are inserted (macro_board/store_writer.py;
# a listed split re-fetches that ticker; an unexplained jump is held; long gaps wait for the one-time backfill).
if (-not $SkipBoard)     { $publish += New-Step "store_writer" "Board universe -> price store" (Join-Path $repoRoot "macro_board\store_writer.py") @() @(0, 2) "exit 2 = tickers held or left for the backfill (named in the receipt); the board is unaffected" }
if (-not $SkipBoard)     { $publish += New-Step "board"  "ETF macro board"                  (Join-Path $repoRoot "Run-MacroBoard.ps1")  @("-NoOpen") }
# 20 Nov 2026 (AVS-MACRO-TRIAGE-001 T3, ACK): the new build's per-ETF intelligence is joined to the next session's
# Lane B hand-off when it exists (skipped with a note otherwise); intelligence for the human triage, never a rank.
if (-not $SkipBoard)     { $publish += New-Step "triage_context" "Triage macro context refresh" (Join-Path $repoRoot "scripts\refresh_triage_macro_context.py") @() @(0, 2) "exit 2 = context not written, reason printed; the board is unaffected" }
# 20 Nov 2026 (ACK: "yes add the 10-session clean-up"): raw macro JSON copies older than 10 completed sessions are
# removed after the board is built; anything a recent build or the feed ledgers still use is kept, and the macro
# packet archive is never touched (config/macro_retention_v1.json, scripts/macro_retention.py).
if (-not $SkipCleanup)   { $publish += New-Step "retention" "Retention clean-up (10 sessions)" (Join-Path $repoRoot "scripts\macro_retention.py") @("--apply") }

# -- Plan ---------------------------------------------------------------------------------------
if ($ResearchDeliveryOnly) {
    $setup = @($setup | Where-Object { $_.Key -eq "research_delivery" -or $_.Name -eq "Macro research JSON delivery" })
    $producers = @()
    $publish = @()
}

if ($PlanOnly) {
    Write-Host "Run-MacroInputs plan (nothing is run):"
    Write-Host ("  session        : {0}{1}" -f $runLabel, $(if ($forced) { "  (FORCED)" } else { "" }))
    Write-Host ("  now            : {0:yyyy-MM-dd HH:mm} ET{1}" -f $etNow, $(if ($NowET) { "  (simulated by -NowET)" } else { "" }))
    Write-Host ("  trading day    : {0}" -f $(if ($isSessionDay -eq $true) { "yes (XNYS session)" } elseif ($holidayOffSession) { "NO - explicitly authorised holiday: off-session run" } elseif ($offSession) { "NO - weekend: off-session run (no window, no regular-hours guard)" } elseif ($isSessionDay -eq $false) { "NO - the run would be skipped" } else { "unknown (calendar check unavailable)" }))
    if ($holidayOffSession) { Write-Host "  start window   : none (explicit holiday off-session - starts immediately)" }
    elseif ($offSession) { Write-Host "  start window   : none (weekend - starts immediately)" }
    elseif ($Now) { Write-Host "  start window   : NOW (manual run) - readiness report and Y/N first, then starts at once" }
    elseif ($forced) { Write-Host ("  start window   : FORCED - starts now; window was {0:HH:mm} - {1:HH:mm} ET{2}" -f $startAt, $latestAt, $(if ($lateBy -gt [TimeSpan]::Zero) { ", now {0:hh\:mm} late" -f $lateBy } else { "" })) }
    else { Write-Host ("  start window   : {0:HH:mm} - {1:HH:mm} ET   (start = {2:HH:mm} local time)" -f $startAt, $latestAt, $startAtLocal) }
    Write-Host ("  board build    : {0}" -f $(if ($runLabel -eq "Intraday") { "intraday (not the scored evening record)" } elseif ($offSession) { "off-session (not the scored evening record)" } elseif ($Session -eq "PostClose") { "evening (the scored record)" } else { "morning (kept, not scored)" }))
    $planAt = if ($offSession -or $forced -or $etNow -gt $startAt) { $etNow } else { $startAt }
    $planCutoff = Get-SessionCutoff $planAt
    Write-Host ("  session cut-off: {0}" -f $(if ($planCutoff) { "$planCutoff (last completed US session at {0:HH:mm} ET; later bars are not used; close $script:CutoffCloseUtc)" -f $planAt } elseif ($Session -eq "PreOpen" -or $offSession) { "UNAVAILABLE - the run would stop (exit 6)" } else { "UNAVAILABLE - the run would continue uncut" }))
    $running = @(Get-PipelineProcesses)
    Write-Host ("  pipeline now   : {0}" -f $(if ($running.Count) { "RUNNING (pid " + (($running | ForEach-Object { $_.ProcessId }) -join ", ") + ") - would wait up to $PipelineWaitMinutes min" } else { "not running" }))
    $inRegularPlan = ($etNow.TimeOfDay -ge $RegularOpen) -and ($etNow.TimeOfDay -lt $RegularGuard)
    if ($forced -and $inRegularPlan -and -not $AllowIntraday) {
        Write-Host "  NOTE           : inside US regular hours - -Force alone would still stop (exit 3); add -AllowIntraday"
    }
    $i = 0
    $phases = @(
        @{ Label = "setup, in order"; Steps = $setup },
        @{ Label = $(if ($Sequential) { "producers, in order (-Sequential)" } else { "producers, in parallel (timeout $ProducerTimeoutMinutes min each)" }); Steps = $producers },
        @{ Label = "merge and publish, in order"; Steps = $publish }
    )
    foreach ($phase in $phases) {
        if ($phase.Steps.Count -eq 0) { continue }
        Write-Host ("  -- {0}" -f $phase.Label)
        foreach ($s in $phase.Steps) {
            $i++
            $ok = if (Test-Path $s.Script) { "ok     " } else { "MISSING" }
            Write-Host ("  {0,2}. [{1}] {2,-34} {3} {4}{5}" -f $i, $ok, $s.Name, (Split-Path $s.Script -Leaf), ($s.Args -join " "),
                        $(if ($s.Note) { "   (" + $s.Note + ")" } else { "" }))
        }
    }
    Write-Host ("  venv python: {0}" -f $(if (Test-Path $venvPython) { "ok" } else { "MISSING ($venvPython)" }))
    if ($Now) { Write-Host ""; Show-Readiness $Session }
    exit 0
}

# -- Guards before anything is written -----------------------------------------------------------
if ($isSessionDay -eq $false -and -not $offSession) {
    Write-Host ("[SKIPPED] {0:yyyy-MM-dd} is not a US trading session (weekend or XNYS holiday)." -f $etNow)
    exit 0
}
$inRegularHours = ($etNow.TimeOfDay -ge $RegularOpen) -and ($etNow.TimeOfDay -lt $RegularGuard)
if ($Now) {
    # Manual run: say what a run started now will and will not have, then ask (unless -Yes).
    Write-Host ("Run-MacroInputs -Now: manual {0} run" -f $runLabel)
    Show-Readiness $Session
    if (-not $Yes) {
        $answer = Read-Host "Run now? (Y/N)"
        if ($answer -notmatch '^(y|yes)$') { Write-Host "[CANCELLED] nothing was run."; exit 0 }
    }
    if ($inRegularHours -and -not $offSession) { $AllowIntraday = $true }   # confirmed after the partial-bars warning
}
# A scheduled run that starts early, before its own start time, waits instead of refusing when that start
# time is after the regular-hours guard (10 Nov 2026: the UK-time PostClose task began at 15:15 ET after the
# US clocks changed on 1 Nov and was refused every evening). It still never runs while bars are forming.
$waitsPastGuard = (-not $forced) -and ($startAt.TimeOfDay -ge $RegularGuard) -and ($etNow -lt $startAt)
if ($inRegularHours -and -not $AllowIntraday -and -not $offSession -and -not $waitsPastGuard) {
    Write-Host (("[STOPPED] It is {0:HH:mm} ET, inside US regular hours (09:30-16:15): today's bars are still forming. " -f $etNow) +
                "Run PreOpen before 09:30 or PostClose after 16:15, or pass -AllowIntraday.")
    exit 3
}
if (-not $offSession -and -not $forced -and $etNow -gt $latestAt) {
    Write-Host ("[SKIPPED] {0} run: it is {1:HH:mm} ET, after the latest start {2:HH:mm} ET (-LatestStartET). Pass -Force for a late run." -f $Session, $etNow, $latestAt)
    exit 4
}

if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }
$stamp = "{0:yyyyMMdd_HHmmss}" -f (Get-Date)
$logTag = $runLabel.ToLower() + $(if ($forced) { "_forced" } else { "" })
$logFile = Join-Path $logDir ("macro_inputs_{0}_{1}.log" -f $logTag, $stamp)
$stepLogDir = Join-Path $logDir ("macro_inputs_{0}_{1}" -f $logTag, $stamp)
New-Item -ItemType Directory -Path $stepLogDir -Force | Out-Null
Start-Transcript -Path $logFile -Append | Out-Null

# The variables below are set for the producers only. A manual run happens in the user's own
# PowerShell process, so they are saved here and restored on exit (9 Oct 2026: a PostClose run left
# AVSH_RUN_SESSION=PostClose behind and labelled the next morning's board build as the evening one).
$script:CallerEnv = @{}
foreach ($name in "PYTHONIOENCODING", "PYTHONUNBUFFERED", "AVSH_RUN_SESSION", "AVSH_SESSION_CUTOFF", "AVSH_US_CLOSE_UTC", "AVSH_RUN_FORCED", "AVSH_FULL_BUILD_ID", "AVSH_BUILD_REASON", "AVSH_BUILD_FINGERPRINT", "AVSH_BUILD_OWNER") {
    $script:CallerEnv[$name] = [Environment]::GetEnvironmentVariable($name, "Process")
}
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUNBUFFERED = "1"
$env:AVSH_RUN_SESSION = $runLabel
if ($forced) { $env:AVSH_RUN_FORCED = "1" } else { Remove-Item Env:AVSH_RUN_FORCED -ErrorAction SilentlyContinue }
# The scripts print UTF-8. Windows PowerShell 5.1 decodes native output with the console code
# page (e.g. 850), which turned every check mark and box line into accented garbage; decode as
# UTF-8 for this run and restore the caller's setting afterwards. (Display and log only.)
$previousOutputEncoding = [Console]::OutputEncoding
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

$script:results = @()
$script:BudgetAttemptToken = $null

function Write-Header([string]$Name, [string]$Note = "") {
    Write-Host ""
    Write-Host ("=" * 78)
    Write-Host ("[{0:HH:mm:ss}] {1}{2}" -f (Get-Date), $Name, $(if ($Note) { "  ($Note)" } else { "" }))
    Write-Host ("=" * 78)
}

function Add-Result($Step, [int]$Code, [TimeSpan]$Elapsed, [string]$Mode) {
    $okCodes = if ($Step.OkCodes) { $Step.OkCodes } else { @(0) }
    $script:results += [pscustomobject]@{
        Step     = $Step.Name
        Mode     = $Mode
        Exit     = $Code
        Status   = $(if ($Step.Key -eq "research_delivery" -and $Code -eq 3) { "DEFERRED" } elseif ($Code -eq 0) { "OK" } elseif ($okCodes -contains $Code) { "OK (exit $Code)" } elseif ($Code -eq 124) { "TIMEOUT" } else { "FAILED" })
        Duration = "{0:hh\:mm\:ss}" -f $Elapsed
    }
}

function Invoke-StepInline($Step) {
    # One step in this console: output streamed through the host so the transcript keeps it.
    Write-Header $Step.Name
    $started = Get-Date
    if (-not (Test-Path $Step.Script)) {
        Write-Host "[MISSING] $($Step.Script)"
        Add-Result $Step 127 ((Get-Date) - $started) "in order"
        return
    }
    # Native stderr (yfinance warnings, tracebacks) must not abort the run, and Windows
    # PowerShell 5.1 only puts native output in the transcript when it passes through the
    # pipeline - so merge the streams, stringify, and send to the host.
    $ErrorActionPreference = "Continue"
    $global:LASTEXITCODE = 0
    $isResearchDelivery = $Step.Key -eq "research_delivery"
    $deliveryDeferred = $false
    try {
        if ($Step.Script -like "*.ps1") {
            & $Step.Script @($Step.Args) 2>&1 | ForEach-Object {
                $text = "$_"
                if ($isResearchDelivery -and $text -match 'DELIVERY_WRITER_BUSY|writer already locked') { $deliveryDeferred = $true }
                $text | Out-Host
            }
        } else {
            & $venvPython $Step.Script @($Step.Args) 2>&1 | ForEach-Object {
                $text = "$_"
                if ($isResearchDelivery -and $text -match 'DELIVERY_WRITER_BUSY|writer already locked') { $deliveryDeferred = $true }
                $text | Out-Host
            }
        }
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
    } catch {
        Write-Host "[ERROR] $($_.Exception.Message)"
        if ($isResearchDelivery -and $_.Exception.Message -match 'DELIVERY_WRITER_BUSY|writer already locked') { $deliveryDeferred = $true }
        $code = 1
    }
    $ErrorActionPreference = "Stop"
    if ($isResearchDelivery -and ($deliveryDeferred -or $code -eq 3)) {
        Write-Host '[DEFERRED] Research delivery writer is busy; continuing with the accepted files.'
        $code = 3
    }
    Add-Result $Step $code ((Get-Date) - $started) "in order"
}

function Invoke-PublishSteps($Steps, [bool]$FullPublication) {
    $refreshStartedUtc = $null
    foreach ($step in $Steps) {
        if ($step.Key -eq 'futures_refresh') { $refreshStartedUtc = [DateTime]::UtcNow }
        if ($FullPublication -and $step.Key -eq 'market_guard') {
            $refreshResult = @($script:results | Where-Object Step -eq 'Market snapshot + reopening refresh') | Select-Object -Last 1
            if ($null -eq $refreshStartedUtc -or $null -eq $refreshResult -or $refreshResult.Exit -notin @(0, 2)) {
                Write-Host '[STOPPED] Current-run market refresh failed; FULL analysis and board were not started.'
                Add-Result $step 1 ([TimeSpan]::Zero) 'in order'
                return
            }
            $step.Args = @('--not-before-utc', $refreshStartedUtc.ToString('o'))
        }
        Invoke-StepInline $step
        if ($FullPublication -and $step.Key -in @('market_guard', 'packet')) {
            $result = $script:results | Select-Object -Last 1
            if ($result.Status -notlike 'OK*') {
                Write-Host '[STOPPED] FULL publication prerequisite failed; dependent analysis/board steps were not started.'
                return
            }
        }
    }
}

function Invoke-StepsParallel($Steps, [int]$TimeoutMinutes) {
    # Start every producer, wait for all (each with a time limit), then copy each step's log
    # into the transcript in the original order.
    Write-Header ("Producers in parallel: {0}" -f (($Steps | ForEach-Object { $_.Name }) -join ", "))
    $runs = @()
    foreach ($s in $Steps) {
        $out = Join-Path $stepLogDir ("{0}.stdout.log" -f $s.Key)
        $err = Join-Path $stepLogDir ("{0}.stderr.log" -f $s.Key)
        if (-not (Test-Path $s.Script)) {
            $runs += [pscustomobject]@{ Step = $s; Proc = $null; Out = $out; Err = $err; Started = (Get-Date); Code = 127; Note = "MISSING $($s.Script)" }
            continue
        }
        $argList = @('"' + $s.Script + '"') + @($s.Args)
        $p = Start-Process -FilePath $venvPython -ArgumentList $argList -WorkingDirectory $repoRoot `
                           -NoNewWindow -PassThru -RedirectStandardOutput $out -RedirectStandardError $err
        $null = $p.Handle     # Windows PowerShell 5.1: hold the handle so ExitCode is readable later
        Write-Host ("  started {0,-28} pid {1}" -f $s.Name, $p.Id)
        $runs += [pscustomobject]@{ Step = $s; Proc = $p; Out = $out; Err = $err; Started = (Get-Date); Code = $null; Note = "" }
    }
    $deadline = (Get-Date).AddMinutes($TimeoutMinutes)
    foreach ($r in $runs) {
        if ($null -eq $r.Proc) { continue }
        $remaining = [int][Math]::Max(0, ($deadline - (Get-Date)).TotalMilliseconds)
        if ($r.Proc.WaitForExit($remaining)) {
            $r.Proc.WaitForExit()                 # flush redirected output
            $r.Code = $r.Proc.ExitCode
            if ($null -eq $r.Code) { $r.Code = 1 }
        } else {
            try { $r.Proc.Kill() } catch { }
            $r.Code = 124
            $r.Note = "stopped after $TimeoutMinutes min (-ProducerTimeoutMinutes)"
        }
        $ended = if ($r.Proc.HasExited) { $r.Proc.ExitTime } else { Get-Date }
        Write-Host ("  finished {0,-27} exit {1,-4} after {2:mm\:ss}" -f $r.Step.Name, $r.Code, ($ended - $r.Started))
        $r | Add-Member -NotePropertyName Elapsed -NotePropertyValue ($ended - $r.Started)
    }
    foreach ($r in $runs) {
        Write-Header $r.Step.Name "ran in parallel"
        if ($r.Note) { Write-Host "[$($r.Note)]" }
        foreach ($path in @($r.Out, $r.Err)) {
            if (Test-Path $path) {
                $text = Get-Content -Path $path -Encoding UTF8
                if ($text) {
                    if ($path -eq $r.Err) { Write-Host "--- stderr ---" }
                    $text | ForEach-Object { Write-Host $_ }
                }
            }
        }
        $elapsed = if ($r.PSObject.Properties["Elapsed"]) { $r.Elapsed } else { [TimeSpan]::Zero }
        Add-Result $r.Step ([int]$r.Code) $elapsed "parallel"
    }
}

function Wait-UntilET([DateTime]$TargetET, [string]$Why) {
    # Sleep in one-minute steps until $TargetET (US Eastern), logging every 15 minutes.
    $lastLog = [DateTime]::MinValue
    while ((Get-NowET) -lt $TargetET) {
        if ($NowET) { break }                                  # simulated time: never sleep
        if (((Get-Date) - $lastLog).TotalMinutes -ge 15) {
            Write-Host ("[WAIT] {0}: now {1:HH:mm} ET, waiting until {2:HH:mm} ET" -f $Why, (Get-NowET), $TargetET)
            $lastLog = Get-Date
        }
        Start-Sleep -Seconds 60
    }
}

$exitCode = 0
try {
  :run do {
    if (-not (Test-Path $venvPython)) {
        Write-Host "[ERROR] venv Python not found at $venvPython"
        $exitCode = 2
        break run
    }
    Set-Location $repoRoot
    if ($offSession) {
        Write-Host ("Run-MacroInputs OffSession ({0}): starts now, producers {1}" -f $(if ($holidayOffSession) { "explicitly authorised holiday" } else { "weekend" }), $(if ($Sequential) { "in order" } else { "in parallel" }))
    } elseif ($forced) {
        Write-Host ("[FORCED] Run-MacroInputs {0}: starts now at {1:HH:mm} ET; window was {2:HH:mm}-{3:HH:mm} ET{4}; producers {5}" -f `
                    $Session, $etNow, $startAt, $latestAt,
                    $(if ($lateBy -gt [TimeSpan]::Zero) { " ({0:hh\:mm} past the latest start)" -f $lateBy } else { "" }),
                    $(if ($Sequential) { "in order" } else { "in parallel" }))
    } else {
        Write-Host ("Run-MacroInputs {0}: start window {1:HH:mm}-{2:HH:mm} ET ({3:HH:mm} local), producers {4}" -f `
                    $Session, $startAt, $latestAt, $startAtLocal, $(if ($Sequential) { "in order" } else { "in parallel" }))
    }
    if ($isSessionDay -eq $null) { Write-Host "[WARN] trading-calendar check unavailable; continuing" }

    # 1. wait for the start time
    if (-not $offSession -and -not $forced) { Wait-UntilET $startAt "start time" }

    # 2. wait for a running pipeline / backfill, never past the latest start
    $pipeDeadline = (Get-NowET).AddMinutes($PipelineWaitMinutes)
    if (-not $offSession -and -not $forced -and $pipeDeadline -gt $latestAt) { $pipeDeadline = $latestAt }
    $running = @(Get-PipelineProcesses)
    while ($running.Count -gt 0) {
        $waitNow = Get-NowET
        if ($waitNow -ge $pipeDeadline -or $NowET) {
            Write-Host ("[STOPPED] pipeline / backfill still running (pid {0}) at {1:HH:mm} ET; not starting, so the two runs do not compete for the network, the price store and the API keys." -f `
                        (($running | ForEach-Object { $_.ProcessId }) -join ", "), $waitNow)
            $exitCode = 5
            break run
        }
        Write-Host ("[WAIT] pipeline / backfill running (pid {0}); waiting, at most until {1:HH:mm} ET" -f `
                    (($running | ForEach-Object { $_.ProcessId }) -join ", "), $pipeDeadline)
        Start-Sleep -Seconds 60
        $running = @(Get-PipelineProcesses)
    }
    if (-not $offSession -and -not $forced -and (Get-NowET) -gt $latestAt) {
        Write-Host ("[SKIPPED] it is {0:HH:mm} ET, after the latest start {1:HH:mm} ET." -f (Get-NowET), $latestAt)
        $exitCode = 4
        break run
    }

    # 3. session cut-off at the actual start time (not when the task woke up)
    $cutoff = Get-SessionCutoff (Get-NowET)
    if ($cutoff) {
        $env:AVSH_SESSION_CUTOFF = $cutoff
        $env:AVSH_US_CLOSE_UTC = $script:CutoffCloseUtc
        Write-Host ("[CUTOFF] last completed US session {0} (close {1}); bars dated after it are not used" -f $cutoff, $script:CutoffCloseUtc)
    } elseif ($Session -eq "PreOpen" -or $offSession) {
        Write-Host "[STOPPED] session cut-off unavailable (trading-calendar check failed); a PreOpen run without it would treat partial pre-market bars as a finished session."
        $exitCode = 6
        break run
    } else {
        Remove-Item Env:AVSH_SESSION_CUTOFF -ErrorAction SilentlyContinue
        Remove-Item Env:AVSH_US_CLOSE_UTC -ErrorAction SilentlyContinue
        Write-Host "[WARN] session cut-off unavailable; PostClose run continues uncut"
    }

    # Reserve an auditable preflight identity. Only the first paid stage consumes a FULL slot.
    if (-not $dataOnlyPublication -and -not $ResearchDeliveryOnly -and -not $SkipMacroJson) {
        if (-not $env:AVSH_BUILD_REASON) { $env:AVSH_BUILD_REASON = if ($runLabel -eq "PreOpen") { "PRE_OPEN" } elseif ($runLabel -eq "PostClose") { "POST_CLOSE" } else { "MATERIAL_CHANGE" } }
        # Only the controller passes a shared reservation. A stale token left in an
        # interactive shell must not let a later manual run reuse an old attempt.
        if ($env:AVSH_BUILD_OWNER -ne 'SCHEDULED_CONTROLLER') { Remove-Item Env:AVSH_FULL_BUILD_ID -ErrorAction SilentlyContinue }
        $budgetCode = "import os; from pathlib import Path; from datetime import datetime; from zoneinfo import ZoneInfo; from contracts.macro_build_budget import reserve,build_fingerprint; root=Path.cwd(); day=datetime.now(ZoneInfo('America/New_York')).date().isoformat(); reason=os.environ['AVSH_BUILD_REASON']; print(reserve(root,reason=reason,key=os.environ.get('AVSH_BUILD_FINGERPRINT') or build_fingerprint(root,reason,day),inherited=os.environ.get('AVSH_FULL_BUILD_ID')))"
        $ErrorActionPreference = 'Continue'
        $budgetToken = & $venvPython -B -c $budgetCode
        $budgetExit = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($budgetExit -ne 0) { Write-Host '[STOPPED] full-build budget unavailable, unchanged attempt, or daily paid cap reached'; $exitCode=7; break run }
        $env:AVSH_FULL_BUILD_ID = ([string]$budgetToken).Trim()
        $script:BudgetAttemptToken = $env:AVSH_FULL_BUILD_ID
    }
    $runStarted = Get-Date
    Write-Host ("[START] {0} run at {1:yyyy-MM-dd HH:mm} ET  (per-step logs: {2})" -f $runLabel, (Get-NowET), $stepLogDir)

    foreach ($s in $setup) {
        Invoke-StepInline $s
        if ($s.Key -eq 'research_delivery' -and @($script:results | Where-Object {
            $_.Step -eq 'Macro research JSON delivery' -and $_.Exit -notin @(0, 2, 3)
        }).Count -gt 0) {
            Write-Host '[STOPPED] Research intake failed before GEX/providers. Check data/macro/delivery/manual_pickup_latest.json.'
            $exitCode = 1
            break run
        }
    }
    $researchIntakeFailure = @($script:results | Where-Object {
        $_.Step -eq 'Macro research JSON delivery' -and $_.Exit -notin @(0, 2, 3)
    })
    if ($researchIntakeFailure.Count -gt 0) {
        Write-Host '[STOPPED] Research intake failed. Check data/macro/delivery/manual_pickup_latest.json; no dependent providers, paid analysis or board build started.'
        $exitCode = 1
        break run
    }
    if ($Sequential) {
        foreach ($s in $producers) { Invoke-StepInline $s }
    } else {
        Invoke-StepsParallel $producers $ProducerTimeoutMinutes
    }
    Invoke-PublishSteps $publish (-not $dataOnlyPublication)

    $finishedET = Get-NowET
    Write-Host ""
    Write-Host ("=" * 78)
    Write-Host ("SUMMARY  {0}{1} run  (total {2:hh\:mm\:ss}, finished {3:HH:mm} ET)" -f $runLabel, $(if ($forced) { " FORCED" } else { "" }), ((Get-Date) - $runStarted), $finishedET)
    Write-Host ("=" * 78)
    $script:results | Format-Table -AutoSize | Out-String -Width 120 | Write-Host
    if (-not $offSession -and $runLabel -eq "PreOpen" -and $finishedET.TimeOfDay -ge $PreOpenWarn) {
        Write-Host ("[WARN] PreOpen run finished at {0:HH:mm} ET - after 09:25, close to the open and the morning pipeline." -f $finishedET)
    }
    $failed = @($script:results | Where-Object { $_.Status -notlike "OK*" -and $_.Status -ne "DEFERRED" })
    if ($failed.Count -gt 0) {
        Write-Host ("[FAILED] {0} of {1} steps failed: {2}" -f $failed.Count, $script:results.Count, (($failed | ForEach-Object { $_.Step }) -join "; "))
        $exitCode = 1
        break run
    }
    $researchDegraded = @($script:results | Where-Object { $_.Step -in @('Macro research JSON delivery', 'Futures reopening refresh', 'Macro packet (build_macro_json)') -and $_.Exit -eq 2 })
    if ($researchDegraded.Count -gt 0) {
        Write-Host '[DEGRADED] Macro evidence is missing, pending, stale or rejected; see macro_health and data/macro/delivery/latest_receipt.json.'
        $exitCode = 2
        break run
    }
    Write-Host ("[COMPLETE] {0}{1} run: all {2} steps succeeded - log: {3}" -f $runLabel, $(if ($forced) { " FORCED" } else { "" }), $script:results.Count, $logFile)
  } while ($false)
} finally {
    if ($script:BudgetAttemptToken) {
        $ErrorActionPreference = 'Continue'
        $finishCode = "import sys; from pathlib import Path; from contracts.macro_build_budget import finish_attempt; print('BUDGET_OUTCOME='+finish_attempt(Path.cwd(),sys.argv[1],int(sys.argv[2])))"
        try { & $venvPython -B -c $finishCode $script:BudgetAttemptToken ([string]$exitCode) | Out-Host }
        catch { Write-Host '[WARN] Build outcome could not be recorded; paid-stage charges remain preserved.' }
        $ErrorActionPreference = 'Stop'
    }
    Stop-Transcript | Out-Null
    try { [Console]::OutputEncoding = $previousOutputEncoding } catch { }
    foreach ($name in $script:CallerEnv.Keys) {
        [Environment]::SetEnvironmentVariable($name, $script:CallerEnv[$name], "Process")   # $null removes it
    }
}
exit $exitCode
