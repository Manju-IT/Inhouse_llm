#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Base = "http://127.0.0.1:8765/api/v1",
    [string]$TaskId,
    [switch]$RunNotepadProbe,
    [switch]$ProbeQwen,
    [string]$Model = "qwen:7b"
)
$ErrorActionPreference = "Stop"
function Get-Json($Uri) { Invoke-RestMethod -Uri $Uri -TimeoutSec 10 }
function Heading($Name) { Write-Host "`n=== $Name ===" -ForegroundColor Cyan }

Heading "Backend identity"
try { $health = Get-Json "$Base/health" } catch { throw "Cannot reach backend at $Base. Start the backend first. $($_.Exception.Message)" }
$health | ConvertTo-Json -Depth 5
if ($health.agent_build -ne "phase7G-20261216") {
    Write-Warning "The responding server is not the Phase 7G build. Stop the old backend and start the updated backend before testing."
}
if ($health.task_runner_active -eq $false) { Write-Warning "Backend is online but the task runner is not active. Check startup logs." }
if (-not $health.desktop_enabled) {
    Write-Warning "Desktop automation is disabled. Check backend/.env and restart."
}
Heading "Desktop tool registration"
try {
    $tool = Get-Json "$Base/agent/tools/desktop.compound_action"
    $tool | Select-Object id, available, unavailable_reason, timeout_seconds | ConvertTo-Json -Depth 8
} catch { Write-Warning "Desktop tool absent or inaccessible: $($_.Exception.Message)" }

if ($RunNotepadProbe) {
    if ($health.agent_build -ne "phase7G-20261216") { throw "Refusing to create a probe on an unverified backend." }
    Heading "New Notepad probe (opens Notepad and enters Hello World)"
    $session = Get-Json "$Base/session"
    $body = @{ instruction = 'Open Notepad and type "Hello World".'; max_seconds=60 } | ConvertTo-Json
    $task = Invoke-RestMethod -Uri "$Base/tasks" -Method Post -Headers @{"X-PersonalOS-Token"=$session.token} -ContentType "application/json" -Body $body -TimeoutSec 10
    $TaskId = $task.public_id
    Write-Host "New task ID: $TaskId"
    $seen = 0
    $watch = [Diagnostics.Stopwatch]::StartNew()
    do {
        $task = Get-Json "$Base/tasks/$TaskId"
        $evt = Get-Json "$Base/tasks/$TaskId/events"
        foreach ($e in $evt.items) {
            if ($e.seq -gt $seen) {
                $e | Select-Object seq,kind,payload | ConvertTo-Json -Depth 8 -Compress
                $seen = $e.seq
            }
        }
        if ($task.status -in @("completed","failed","partially_completed","cancelled","interrupted","waiting_for_approval")) { break }
        Start-Sleep -Milliseconds 750
    } while ($watch.Elapsed.TotalSeconds -lt 70)
}

if (-not $TaskId) {
    $recent = Get-Json "$Base/tasks?limit=1"
    if ($recent.items.Count -gt 0) { $TaskId = $recent.items[0].public_id }
}
if ($TaskId) {
    Heading "Task $TaskId"
    $task = Get-Json "$Base/tasks/$TaskId"
    $task | Select-Object public_id,instruction,status,error,result_summary,started_at,finished_at | ConvertTo-Json -Depth 10
    Heading "Plan"
    $plans = Get-Json "$Base/tasks/$TaskId/plans"
    $plans.items | Select-Object revision,rationale | ConvertTo-Json -Depth 8
    Heading "Steps"
    $steps = Get-Json "$Base/tasks/$TaskId/steps"
    $steps.items | Select-Object step_index,tool_name,status,error,observation_status,verification_status,duration_ms | ConvertTo-Json -Depth 8
    Heading "Execution phases"
    $events = Get-Json "$Base/tasks/$TaskId/events"
    $events.items | Where-Object { $_.kind -in @("execution.phase","task.failed","task.completed","task.partially_completed") } | Select-Object seq,kind,payload | ConvertTo-Json -Depth 10
    if (-not ($events.items | Where-Object kind -eq "execution.phase")) {
        Write-Warning "This task has no new phase events. It may predate the update. Run a new probe for exact stage evidence."
    }
} else { Write-Host "No task exists yet." }

Heading "Ollama service (no inference triggered)"
try {
    $version = Get-Json "http://127.0.0.1:11434/api/version"
    $version | ConvertTo-Json
    (Get-Json "http://127.0.0.1:11434/api/tags").models | Select-Object name,size | Format-Table -AutoSize
    if (Get-Command ollama -ErrorAction SilentlyContinue) { & ollama ps }
} catch { Write-Warning $_.Exception.Message }

if ($ProbeQwen) {
    Heading "Independent local LLM inference"
    $body = @{
        model = $Model
        messages = @(@{role="user";content='Return JSON only: {"ok":true}'})
        stream = $false
        format = "json"
        keep_alive = "5m"
        options = @{temperature=0;num_ctx=4096;num_predict=32}
    } | ConvertTo-Json -Depth 10
    try {
        $answer = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/chat" -Method Post -ContentType "application/json" -Body $body -TimeoutSec 180
        [pscustomobject]@{model=$answer.model;done=$answer.done;reply=$answer.message.content;
            total_seconds=[math]::Round($answer.total_duration/1e9,2);
            load_seconds=[math]::Round($answer.load_duration/1e9,2);
            generated_tokens=$answer.eval_count} | ConvertTo-Json
    } catch {
        Write-Warning "Direct Ollama inference failed: $($_.Exception.Message)"
        if ($_.ErrorDetails.Message) { Write-Host $_.ErrorDetails.Message }
        Write-Host "Check the Ollama server log for runner, memory, and runtime errors. This result is independent of PersonalOS desktop routing."
    }
}
