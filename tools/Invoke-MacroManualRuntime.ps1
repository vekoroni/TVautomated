# One verified Macro runtime. Does not enable tasks, run Evening, or change budgets.
param(
    [Parameter(Mandatory=$true)][string]$ManifestPath,
    [hashtable]$RunnerParameters = @{},
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
try {
    $manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
    if ($manifest.contract_version -ne 'macro_manual_runtime_v1') { throw 'MACRO_RUNTIME_MANIFEST_INVALID' }
    $root = [IO.Path]::GetFullPath([string]$manifest.runtime_root).TrimEnd('\')
    $live = [IO.Path]::GetFullPath((Split-Path (Split-Path $ManifestPath -Parent) -Parent)).TrimEnd('\')
    if ($root -eq $live) { throw 'MACRO_RUNTIME_DISPATCH_LOOP' }
    if (-not (Test-Path -LiteralPath $root -PathType Container)) { throw 'MACRO_RUNTIME_MISSING' }
    $pins = @($manifest.files.PSObject.Properties)
    if ($pins.Count -lt 5) { throw 'MACRO_RUNTIME_PINS_MISSING' }
    foreach ($pin in $pins) {
        $relative = [string]$pin.Name
        if ([IO.Path]::IsPathRooted($relative) -or $relative -match '(^|[/\\])\.\.([/\\]|$)' -or
            [IO.Path]::GetFileName($relative) -eq '.env') { throw 'MACRO_RUNTIME_PIN_PATH_INVALID' }
        $path = [IO.Path]::GetFullPath((Join-Path $root $relative))
        if (-not $path.StartsWith($root+'\',[StringComparison]::OrdinalIgnoreCase)) { throw 'MACRO_RUNTIME_PIN_PATH_INVALID' }
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "MACRO_RUNTIME_FILE_MISSING: $relative" }
        $actual = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
        if ($actual -ne [string]$pin.Value) { throw "MACRO_RUNTIME_CHANGED: $relative. Re-test and re-pin the Macro release; do not restore retired feeds." }
    }
    foreach ($required in @('Run-MacroInputs.ps1','build_macro_json.py','config/macro_feed_lifecycle_v1.json',
                            'config/macro_delivery_v1.json','macro_board/full_narrative_handoff.py')) {
        if (-not $manifest.files.PSObject.Properties[$required]) { throw "MACRO_RUNTIME_REQUIRED_PIN_MISSING: $required" }
    }
    $policy = Get-Content -LiteralPath (Join-Path $root 'config/macro_feed_lifecycle_v1.json') -Raw | ConvertFrom-Json
    if (($policy.active_feed_families -join ',') -ne 'news_narrative,event_calendar' -or
        ($policy.retired_legacy_feeds -join ',') -ne 'usmi,news,events') { throw 'MACRO_ACTIVE_FEED_POLICY_INVALID' }
    $delivery = Get-Content -LiteralPath (Join-Path $root 'config/macro_delivery_v1.json') -Raw | ConvertFrom-Json
    if ($delivery.publication_mode -ne 'FULL') { throw 'MACRO_FULL_POLICY_CHANGED' }
    foreach ($required in @('dropbox','macro_board/output','data/macro','venv')) {
        if (-not $manifest.bindings.PSObject.Properties[$required]) { throw "MACRO_RUNTIME_REQUIRED_BINDING_MISSING: $required" }
    }
    foreach ($binding in $manifest.bindings.PSObject.Properties) {
        $item = Get-Item -LiteralPath (Join-Path $root $binding.Name) -Force
        $target = [string]@($item.Target)[0]
        if (-not $target -or [IO.Path]::GetFullPath($target).TrimEnd('\') -ne
            [IO.Path]::GetFullPath([string]$binding.Value).TrimEnd('\')) { throw "MACRO_RUNTIME_BINDING_CHANGED: $($binding.Name)" }
    }
    Write-Host "[MACRO RUNTIME] $root"
    Write-Host '[RESEARCH] News Narrative + Event Calendar; USMI/news delta/old Events retired.'
    Write-Host '[GUARDS] FULL, budget, source validation, writer checks and freshness gate retained.'
    if ($VerifyOnly) { Write-Host '[VERIFIED ONLY] No producers, providers, analysis or board build started.'; exit 0 }
    $runner = Join-Path $root 'Run-MacroInputs.ps1'
    $savedManualEnvironment = @{}
    if ($RunnerParameters.ContainsKey('Now') -and $RunnerParameters['Now']) {
        # An interactive shell must not lend an old reservation/fingerprint to
        # a new run. The actual runner computes and checks the new identity
        # against the existing cumulative caps; no allowance is renewed.
        foreach ($name in @('AVSH_FULL_BUILD_ID','AVSH_BUILD_REASON','AVSH_BUILD_FINGERPRINT','AVSH_BUILD_OWNER')) {
            $savedManualEnvironment[$name] = [Environment]::GetEnvironmentVariable($name,'Process')
            [Environment]::SetEnvironmentVariable($name,$null,'Process')
        }
        [Environment]::SetEnvironmentVariable('AVSH_BUILD_OWNER','MANUAL_VERIFIED_ENTRY','Process')
        Write-Host '[MANUAL IDENTITY] Fresh checked run identity; inherited shell reservations are not reused.'
    }
    try {
        & $runner @RunnerParameters
        $runnerExit = $LASTEXITCODE
    } finally {
        foreach ($name in $savedManualEnvironment.Keys) {
            [Environment]::SetEnvironmentVariable($name,$savedManualEnvironment[$name],'Process')
        }
    }
    exit $runnerExit
} catch {
    Write-Error ("[STOPPED BEFORE BUILD] " + $_.Exception.Message) -ErrorAction Continue
    exit 8
}
