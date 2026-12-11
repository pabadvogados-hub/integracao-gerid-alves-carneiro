# Cria a tarefa "GERID diario" no Agendador do Windows: todo dia as 07:00 e 13:00 (seg a sab).
# Com certificado A3: o PC precisa estar LIGADO, com o usuario LOGADO e o TOKEN ESPETADO
# (a janela do PIN do token so existe na area de trabalho do usuario).
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$acao = New-ScheduledTaskAction -Execute "pythonw.exe" -Argument "-m gerid diario" -WorkingDirectory $pasta
$gatilhos = @(
  New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday,Saturday -At 07:00
  New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday,Saturday -At 13:00
)
$quem = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive
$cfg = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1)
Register-ScheduledTask -TaskName "GERID diario" -Action $acao -Trigger $gatilhos -Principal $quem -Settings $cfg -Force
Write-Host "Tarefa 'GERID diario' criada (07:00 e 13:00, seg-sab, so com o usuario logado)."
