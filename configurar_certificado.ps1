# Configura o Chrome para escolher SOZINHO o certificado A3 da advogada no gov.br.
# Rodar UMA vez no PC do escritorio, com o token espetado:
#   powershell -ExecutionPolicy Bypass -File configurar_certificado.ps1
# Se rodar como Administrador grava para a maquina (HKLM); senao, so para o usuario (HKCU).

$certs = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.HasPrivateKey -and $_.NotAfter -gt (Get-Date) } |
  Sort-Object NotAfter -Descending
if (-not $certs) { Write-Host "Nenhum certificado valido encontrado. O token esta espetado? O driver esta instalado?"; exit 1 }

$i = 0
foreach ($c in $certs) {
  $cn = ($c.Subject -split ',')[0] -replace '^CN=', ''
  $emissor = ($c.Issuer -split ',')[0] -replace '^CN=', ''
  Write-Host ("[{0}] {1}  | emissor: {2} | vence {3:dd/MM/yyyy}" -f $i, $cn, $emissor, $c.NotAfter)
  $i++
}
$n = Read-Host "Numero do certificado da advogada"
$escolhido = $certs[[int]$n]
$cn = ($escolhido.Subject -split ',')[0] -replace '^CN=', ''

$regra = @{ pattern = "https://[*.]acesso.gov.br"; filter = @{ SUBJECT = @{ CN = $cn } } } | ConvertTo-Json -Compress -Depth 5
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
$raiz = if ($admin) { "HKLM:\SOFTWARE\Policies\Google\Chrome\AutoSelectCertificateForUrls" } else { "HKCU:\SOFTWARE\Policies\Google\Chrome\AutoSelectCertificateForUrls" }
New-Item -Path $raiz -Force | Out-Null
New-ItemProperty -Path $raiz -Name "1" -Value $regra -PropertyType String -Force | Out-Null
Write-Host "Politica gravada em $raiz"
Write-Host "Regra: $regra"
Write-Host "Confira em chrome://policy (Recarregar politicas). Depois: python -m gerid pin  e  python -m gerid login"
