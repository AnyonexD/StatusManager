# StatusManager 2.2.1

A v2.2.1 interrompe o lote de **Cadastrar Ativos** na primeira falha técnica do navegador. O log informa o item e a etapa. Na coluna **Situação**, um envio sem confirmação fica sinalizado para conferência no portal antes de ser reenviado.

A versão intermediária mantém a interface e a automação da v2.1.9. O atualizador guarda o executável instalado antes da substituição. O botão **Voltar versão** restaura essa cópia. O executável **StatusManager-Teste-Recuperar.exe**, ao lado do aplicativo de teste, faz a mesma restauração se a janela principal não abrir.

O atualizador continua consultando `AnyonexD/StatusManager/releases/latest`. A versão revertida fica registrada na instalação. A versão intermediária lê esse registro e continua oferecendo versões posteriores. Uma pré-release não é oferecida automaticamente.

## Atualização e verificador

O atualizador baixa o `StatusManager.exe` da release estável. Para atualizar o verificador, baixe também `StatusManager-Verificador-Atualizado.zip` e extraia os dois arquivos na pasta `Robos`, ao lado da pasta `Code`. Depois, abra **Verificar instalação.cmd**.

O verificador mostra a prontidão para uso e os avisos de compartilhamento em seções separadas. Arquivos `.env` e logs são esperados em instalações em uso e não impedem a execução local. Para conferir uma pasta destinada à distribuição, execute `& '.\Verificar instalação.cmd' -ParaCompartilhar` no PowerShell. O código de saída é 1 para falha de instalação e 2 para falha de compartilhamento quando a instalação está em ordem.

## Teste conjunto com o Hub

1. Feche as janelas da instalação de teste. Em uma pasta separada, copie o executável da v2.1.9 com o nome `StatusManager-Teste.exe`. Use cópias dos arquivos. A v2.1.9 e a intermediária procuram a planilha em `Code\Alteração\Dados.xlsx` sob a pasta apontada por `ROBOS_HOME`.
2. Baixe o executável da [intermediária](https://github.com/AnyonexD/StatusManager/releases/tag/v2.2.0-rc.1) e o do [Hub](https://github.com/AnyonexD/StatusManager/releases/tag/v2.4.0-rc.1) para pastas separadas. Ambos vêm como `StatusManager.exe`.
3. Abra o PowerShell e ajuste os três caminhos.

```powershell
$alvo = 'C:\StatusManager-Piloto\StatusManager-Teste.exe'
$intermediaria = 'C:\Downloads\Intermediaria\StatusManager.exe'
$hub = 'C:\Downloads\Hub\StatusManager.exe'
$env:ROBOS_HOME = Split-Path -Parent $alvo

Start-Process -FilePath $intermediaria -ArgumentList "--install-pilot `"$alvo`""
```

4. Verifique o título `v2.2.0-rc.1`, feche o aplicativo e, **na mesma janela do PowerShell**, rode:

```powershell
Start-Process -FilePath $hub -ArgumentList "--install-pilot `"$alvo`""
```

5. No Hub, encerre todas as tarefas e clique em **Voltar à versão anterior**. O executável de teste deve reabrir na intermediária. Para testar a recuperação sem a interface, reinstale o Hub, feche a janela e execute na mesma sessão do PowerShell:

```powershell
Start-Process -FilePath (Join-Path $env:ROBOS_HOME 'StatusManager-Teste-Recuperar.exe')
```

## Promoção do Hub

Antes de promover o Hub, confirme a adoção da intermediária nas instalações que participarão da atualização. A v2.1.9 pode saltar diretamente para o Hub se ele já estiver marcado como a última versão estável. Se uma dessas instalações voltar à v2.1.9, ela pode receber novamente a oferta da versão revertida, pois a v2.1.9 não lê o registro de recuperação.
