#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Base = "http://127.0.0.1:8765/api/v1",
    [string]$TaskId,
    [switch]$RunNotepadProbe,
    [switch]$ProbeQwen,
    [switch]$ProbePlanner,
    [string]$Model = "qwen:7b"
)
$ErrorActionPreference = "Stop"
function Get-Json($Uri) { Invoke-RestMethod -Uri $Uri -TimeoutSec 10 }
function Heading($Name) { Write-Host "`n=== $Name ===" -ForegroundColor Cyan }

Heading "Backend identity"
try { $health = Get-Json "$Base/health" } catch { throw "Cannot reach backend at $Base. Start the backend first. $($_.Exception.Message)" }
$health | ConvertTo-Json -Depth 5
if ($health.agent_build -ne "phase11-federated-20261218") {
    Write-Warning "The responding server is not the Phase 8D build. Stop the old backend and start the updated backend before testing."
}
if ($health.task_runner_active -eq $false) { Write-Warning "Backend is online but the task runner is not active. Check startup logs." }
if (-not $health.desktop_enabled) {
    Write-Warning "Desktop automation is disabled. Check backend/.env and restart."
}
Heading "Desktop tool registration"
foreach ($toolId in @("desktop.compound_action", "desktop.switch_named_window", "desktop.open_named_window", "desktop.read_window_text")) {
    try {
        $tool = Get-Json "$Base/agent/tools/$toolId"
        $tool | Select-Object id, available, unavailable_reason, timeout_seconds | ConvertTo-Json -Depth 8
    } catch { Write-Warning "$toolId absent or inaccessible: $($_.Exception.Message)" }
}

if ($RunNotepadProbe) {
    if ($health.agent_build -ne "phase11-federated-20261218") { throw "Refusing to create a probe on an unverified backend." }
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

function Invoke-LocalModelProbe($Label, $Messages, $TokenLimit) {
    Heading $Label
    $body = @{
        model = $Model
        messages = $Messages
        stream = $false
        format = "json"
        keep_alive = "5m"
        options = @{temperature=0;num_ctx=2048;num_predict=$TokenLimit}
    }
    if ($Model -match "^qwen3([.:_-]|$)") { $body.think = $false }
    $watch = [Diagnostics.Stopwatch]::StartNew()
    try {
        $answer = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/chat" -Method Post -ContentType "application/json" -Body ($body | ConvertTo-Json -Depth 10) -TimeoutSec 180
        $rate = $null
        if ($answer.eval_duration -gt 0) { $rate = [math]::Round($answer.eval_count/($answer.eval_duration/1e9),2) }
        [pscustomobject]@{
            model=$answer.model;done=$answer.done;done_reason=$answer.done_reason;reply=$answer.message.content
            wall_seconds=[math]::Round($watch.Elapsed.TotalSeconds,2)
            total_seconds=[math]::Round($answer.total_duration/1e9,2)
            load_seconds=[math]::Round($answer.load_duration/1e9,2)
            prompt_tokens=$answer.prompt_eval_count
            prompt_seconds=[math]::Round($answer.prompt_eval_duration/1e9,2)
            generated_tokens=$answer.eval_count
            generation_seconds=[math]::Round($answer.eval_duration/1e9,2)
            generation_tokens_per_second=$rate
        } | ConvertTo-Json
        if (Get-Command ollama -ErrorAction SilentlyContinue) { & ollama ps }
    } catch {
        Write-Warning "Independent Ollama inference failed after $([math]::Round($watch.Elapsed.TotalSeconds,2))s: $($_.Exception.Message)"
        if ($_.ErrorDetails.Message) { Write-Host $_.ErrorDetails.Message }
        Write-Host "This request bypasses PersonalOS. If it fails, inspect the Ollama model runner and server logs; direct desktop workflows can still work."
        $logPath = Join-Path $env:LOCALAPPDATA "Ollama\server.log"
        if (Test-Path $logPath) { Write-Host "Ollama server log: $logPath (review errors locally before sharing)." }
    }
}

if ($ProbeQwen) {
    Invoke-LocalModelProbe "Independent tiny JSON generation (2048 context)" @(@{role="user";content='Return JSON only: {"ok":true}'}) 32
}

if ($ProbePlanner) {
    # Synthetic decision only: never call any PersonalOS tool or act on the
    # model's output. This distinguishes simple generation from schema/selection.
    $messages = @(
        @{role="system";content='Return JSON only: {"action":"tool","tool":"tool.id","args":{},"message":"short action"}. Use a listed tool. Available: desktop.list_windows {}, desktop.get_active_window {}, desktop.read_window_text {}, desktop.open_named_window {name:string}. Never guess handles.'},
        @{role="user";content='Objective: open an example application called Notepad and inspect its visible text. Choose the first tool only.'}
    )
    Invoke-LocalModelProbe "Independent synthetic planner decision (no execution)" $messages 128
}
