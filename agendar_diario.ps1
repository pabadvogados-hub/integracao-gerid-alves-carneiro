# Cria a tarefa "GERID diario" no Agendador do Windows: todo dia as 07:00 e 13:00 (seg a sab).
# Rodar UMA vez, no PC do escritorio, depois do 'python -m gerid login'.
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$acao = New-ScheduledTaskAction -Execute "pythonw.exe" -Argument "-m gerid diario" -WorkingDirectory $pasta
$gatilhos = @(
  New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday,Saturday -At 07:00
  New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday,Saturday -At 13:00
)
$cfg = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "GERID diario" -Action $acao -Trigger $gatilhos -Settings $cfg -Force
Write-Host "Tarefa 'GERID diario' criada (07:00 e 13:00, seg-sab)."
