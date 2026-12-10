# Publicação do StatusManager

O aplicativo consulta a última release estável em `AnyonexD/StatusManager/releases/latest`. A tag da release e a constante `APP_VERSION` devem representar a mesma versão. O executável anexado à release deve se chamar `StatusManager.exe`.

## Piloto do Hub

1. Compile usando `scripts/build_statusmanager.ps1`.
2. Publique com uma tag como `v2.4.0-rc.1` e marque **Set as a pre-release**.
3. Confira que `releases/latest` ainda retorna a release de produção.

### Teste de instalação e recuperação

1. Crie uma pasta exclusiva para o piloto. Copie o executável da versão estável para ela com o nome `StatusManager-Teste.exe`. Use uma cópia de `Dados.xlsx`.
2. Baixe o `StatusManager.exe` da pré-release para uma pasta separada.
3. No PowerShell, ajuste os dois caminhos e execute:

```powershell
$piloto = 'C:\Downloads\StatusManager.exe'
$alvo = 'C:\StatusManager-Piloto\StatusManager-Teste.exe'
$env:ROBOS_HOME = Split-Path -Parent $alvo
Start-Process -FilePath $piloto -ArgumentList "--install-pilot `"$alvo`""
```

O instalador guarda uma cópia do executável alvo, abre o Hub e cria `StatusManager-Teste-Recuperar.exe` ao lado dele. No Hub, encerre as tarefas e use **Voltar à versão anterior** no rodapé. Se a janela do Hub não abrir, feche qualquer processo do teste e abra **StatusManager-Teste-Recuperar.exe** para fazer a mesma recuperação. Planilhas e resultados permanecem nas pastas em que foram gravados.

Para abrir novamente qualquer versão do piloto durante o teste, mantenha `ROBOS_HOME` apontando para a pasta isolada no mesmo PowerShell e execute `Start-Process -FilePath $alvo`.

## Promoção para produção

Compile novamente com a versão estável em `APP_VERSION`, teste o binário compilado e publique como release estável com a tag correspondente.

O atualizador registra a versão revertida para ignorá-la, permitindo oferecer versões posteriores. A v2.1.9 atual não lê esse registro. Para garantir essa supressão num downgrade em produção, distribua primeiro uma versão estável intermediária com suporte ao registro e confirme a adoção antes de promover o Hub. Clientes que saltarem diretamente de uma versão legada podem voltar a receber a oferta da versão revertida. O piloto está excluído da consulta automática por ser uma pré-release.

Se for preciso recuperar instalações pelo próprio GitHub após uma publicação estável, disponibilize o código da última versão estável conhecida com um número de versão maior que o da publicação problemática.
