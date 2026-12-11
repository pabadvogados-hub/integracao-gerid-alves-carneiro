@echo off
REM Rotina diaria do GERID (Agendador de Tarefas do Windows).
REM Le o GERID, baixa documentos, gera o resumo e ATUALIZA O SISTEMA. Nao protocola nada.
cd /d "%~dp0"
pythonw -m gerid diario
