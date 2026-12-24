# Guardião de Bancos

Backup de PostgreSQL que **prova que o backup funciona**.

A maioria dos sistemas de backup só confere se o arquivo foi criado. O Guardião vai além: depois de cada backup ele **restaura o arquivo num banco temporário, conta as linhas de cada tabela e compara com o banco original**. Só então marca o banco como *restaurável*. Se algo falhar, avisa por Telegram ou e-mail.

![Lista de bancos com um banco restaurável e outro com falha](docs/img/06-lista-com-falha.png)

## O problema que ele resolve

Pequenas empresas e escritórios (contabilidade, BPO, lojas) costumam ter um `pg_dump` agendado que ninguém confere. O dia em que o banco cai é o dia em que se descobre que o arquivo estava corrompido, vazio ou incompleto. O Guardião responde, a qualquer momento, a pergunta que importa: **"se o banco morrer agora, eu consigo voltar?"**

## O que ele faz

1. **Backup** com `pg_dump` (formato custom, compactado), com horário e tamanho registrados.
2. **Integridade**: calcula o SHA-256 e confere se o arquivo é legível (`pg_restore --list`).
3. **Prova de restauração**: cria um banco temporário `guardiao_tmp_…`, restaura nele, compara a contagem de linhas de cada tabela e apaga o temporário.
4. **Retenção**: guarda os últimos N backups. O último restaurável nunca é apagado, mesmo que os mais novos tenham falhado.
5. **Alertas**: backup falhou, restauração não bateu, backup atrasado, tamanho do arquivo mudou de forma brusca e, quando tudo volta ao normal, um aviso de “recuperado”. Sem repetir a mesma mensagem a cada minuto (intervalo de 6 h por banco e tipo).
6. **Painel web**: um carimbo por banco (*Restaurável*, *Falhou*, *Atrasado*…), as últimas 14 execuções, gráfico de tamanho e a prova de cada restauração.

![Detalhes de um banco: gráfico de tamanho, configuração e histórico](docs/img/04-detalhes.png)

![Prova de restauração: tabelas, linhas conferidas, SHA-256](docs/img/05-prova-de-restauracao.png)

## Como a comparação de linhas funciona

Bancos de verdade recebem escritas durante o backup, então não dá para exigir contagens idênticas. O Guardião conta as linhas **antes** e **depois** do `pg_dump`. O valor restaurado precisa ficar **entre os dois** (com uma tolerância opcional). Tabelas criadas ou apagadas durante o backup só geram aviso. Uma tabela que existia o tempo todo e não voltou reprova o backup.

## Rodando no Windows (PowerShell)

Pré-requisitos: Python 3.12+ e PostgreSQL com as ferramentas de linha de comando (`pg_dump`, `pg_restore`, `psql`). Elas precisam ser da **mesma versão do servidor ou mais novas**.

```powershell
# 1. entre na pasta do projeto (a que contém o arquivo requirements.txt)
cd Guardiao_de_Bancos

# 2. ambiente virtual e dependências
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 3. confira se o programa achou o pg_dump
python -m app.admin diagnostico

# 4. crie o seu usuário do painel (a senha não aparece enquanto você digita)
python -m app.admin criar-usuario

# 5. suba o painel
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Abra <http://127.0.0.1:8000>.

**Se o diagnóstico disser que não achou o `pg_dump`:** o instalador do PostgreSQL para Windows não coloca as ferramentas no PATH. Copie `.env.exemplo` para `.env` e defina, por exemplo, `GUARDIAO_PG_BIN=C:\Program Files\PostgreSQL\18\bin`. (O Guardião também procura sozinho em `C:\Program Files\PostgreSQL\*\bin`.)

Para Linux/macOS é igual, trocando a ativação por `source .venv/bin/activate`.

## Testando com o banco de demonstração

O arquivo [`docs/demo/loja_demo.sql`](docs/demo/loja_demo.sql) cria uma loja **fictícia** (400 clientes, 60 produtos, 1.500 pedidos) e os dois papéis recomendados:

```powershell
psql -U postgres -h localhost -f docs/demo/loja_demo.sql
```

No painel, clique em **Cadastrar banco** e use servidor `localhost`, porta `5432` (a do seu PostgreSQL), banco `loja_demo`, usuário `guardiao_leitura` / senha `demo-leitura-nao-use`, usuário de restauração `guardiao_restore` / senha `demo-restore-nao-use`. Clique em **Testar conexão** e depois em **Rodar agora**.

> As senhas da demonstração são públicas, estão neste repositório. Nunca as use num servidor de verdade.

Com Docker, `docker compose up -d` sobe um PostgreSQL de demonstração já com esse banco na porta `55432`.

## Usuários do banco: o mínimo de permissão

Não use o superusuário. Crie dois papéis (PostgreSQL 14 ou mais novo):

```sql
-- lê o banco para gerar o backup: só leitura
CREATE ROLE guardiao_leitura LOGIN PASSWORD 'troque-esta-senha' IN ROLE pg_read_all_data;
GRANT CONNECT ON DATABASE meu_banco TO guardiao_leitura;

-- cria e apaga o banco temporário do teste: nenhum acesso aos seus dados
CREATE ROLE guardiao_restore LOGIN CREATEDB PASSWORD 'troque-esta-senha-tambem';
```

Assim, mesmo que alguém consiga acesso ao Guardião, o papel que guarda a senha do seu banco **não consegue alterar nenhum dado**. O botão **Testar conexão** confere os dois papéis (inclusive a permissão `CREATEDB`).

## Alertas

Sem configurar nada, os alertas aparecem na aba **Alertas** do painel. Para receber no celular:

**Telegram (recomendado)**
1. No Telegram, converse com **@BotFather**, envie `/newbot` e copie o token.
2. Abra o seu bot e envie `oi`.
3. Copie `.env.exemplo` para `.env`, cole o token em `GUARDIAO_TELEGRAM_TOKEN` e rode `python -m app.admin telegram-chat`. Ele mostra o valor de `GUARDIAO_TELEGRAM_CHAT`.
4. Reinicie o painel e use **Alertas → Enviar alerta de teste**.

**E-mail (opcional)**: preencha as variáveis `GUARDIAO_SMTP_*` e `GUARDIAO_EMAIL_*` do `.env`.

## Segurança

- **O arquivo `.env` e a pasta `dados/` nunca vão para o GitHub** (já estão no `.gitignore`). `dados/` contém os backups, o histórico e as chaves.
- As senhas dos seus bancos ficam **cifradas** (Fernet/AES) no banco de metadados. A API nunca as devolve.
- Login com senha em PBKDF2-SHA256 (600 mil iterações), token JWT assinado (só HS256), comparação em tempo constante e bloqueio após 5 tentativas erradas em 10 minutos.
- As ferramentas do PostgreSQL rodam **sem shell**, com a senha em variável de ambiente (nunca na linha de comando), e servidor, banco e usuário são validados para impedir injeção de argumentos (por exemplo, um nome começando com `-`).
- O Guardião só apaga bancos cujo nome começa com `guardiao_tmp_` e que ele mesmo criou.
- Todo texto vindo da API entra no painel como texto, nunca como HTML.
- **Rode só em `127.0.0.1`** ou atrás de um proxy com HTTPS. O painel não implementa HTTPS.

## Testes

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

São 108 testes (91 rodam só com Python; 17 precisam de um PostgreSQL, veja abaixo): lógica de comparação e saúde, fluxo completo de backup com um banco de mentira (falhas no dump, na restauração, banco temporário que não apaga, corrida de dois backups simultâneos), API (login, tokens adulterados, validação, senha nunca devolvida) e alertas (canal com defeito não derruba o backup).

Os 17 testes de **integração com PostgreSQL de verdade** são pulados, a menos que você informe um servidor (um superusuário, pois eles criam bancos e papéis descartáveis):

```powershell
$env:GUARDIAO_TEST_PG = "127.0.0.1:5432:postgres:SUA_SENHA"
python -m pytest -q
```

Eles cobrem arquivo truncado, restauração que perde linhas, tabelas com nomes difíceis (maiúsculas, aspas, espaços, outro esquema), `pg_dump` com permissão faltando e os dois papéis recomendados. O CI do GitHub ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) roda tudo com um PostgreSQL 16.

Para ter certeza de que os testes realmente protegem o código, eu também quebrei o programa de propósito (comparação que aceita qualquer coisa, banco temporário que não é apagado, retenção sem proteção do último backup, `pg_dump` com erro ignorado) e confirmei que os testes passam a falhar.

## Arquitetura

```
 painel (HTML/JS) ──► FastAPI ──► SQLite (metadados)
                         │
        agendador (thread, a cada 20 s) ──► fila de 2 execuções simultâneas
                         │
              AdaptadorPostgres ──► pg_dump / pg_restore / psql
```

| Parte | Onde | O que faz |
|---|---|---|
| Pipeline | `app/servicos/backup.py` | contagem, dump, SHA-256, restauração, comparação, limpeza |
| Comparação | `app/servicos/verificacao.py` | regra do intervalo `[antes, depois]` |
| Saúde | `app/servicos/saude.py` | estados: ok, atrasado, falha, pausado… |
| Retenção | `app/servicos/retencao.py` | apaga os antigos, protege o último bom |
| Alertas | `app/servicos/alertas.py` | Telegram, e-mail, intervalo entre repetições |
| Adaptador | `app/adaptadores/postgres.py` | fala com as ferramentas do PostgreSQL |

O sistema nunca fala com um banco diretamente: tudo passa por um **adaptador** com contrato fixo (`app/adaptadores/base.py`). Para suportar MySQL no futuro, basta escrever outra classe com os mesmos sete métodos (usando `mysqldump`).

### Modelo de dados

![Modelo ER](docs/img/modelo-er.png)

Consultas prontas sobre o histórico (taxa de sucesso, backups que não restauraram, crescimento de tamanho, espaço em disco) estão em [`docs/consultas.sql`](docs/consultas.sql).

## Decisões e limitações

- **Só PostgreSQL** nesta versão. O adaptador já separa o resto do sistema, mas MySQL ainda não existe.
- **Restauração no mesmo servidor**, num banco temporário. Isso prova que o arquivo é restaurável, mas não prova que o *servidor de reserva* está pronto. Também consome disco e CPU do servidor durante o teste: agende fora do horário de pico.
- **Processo único**: o agendador roda dentro do próprio painel. Se o painel parar, os backups param, e o alerta de atraso só dispara quando ele voltar. Para produção, rode como serviço (NSSM, systemd) e monitore o processo.
- **Backup lógico** (`pg_dump`): para bancos muito grandes, backup físico com `pg_basebackup` e arquivamento de WAL é mais adequado.
- **Backups ficam no mesmo disco** do painel. Copie a pasta `dados/backups` para outro lugar (nuvem, outro servidor). Backup no mesmo disco não protege contra perda do disco.
- A conferência compara **contagem de linhas**, não o conteúdo de cada linha.
- Sem S3, sem backup incremental, sem múltiplos usuários com papéis diferentes.

## Estrutura

```
app/            backend (rotas, serviços, adaptadores)
frontend/       painel (HTML, CSS e JS puro; fontes locais)
tests/          testes automatizados
docs/           modelo ER, consultas SQL, banco de demonstração, capturas
docker-compose.yml   PostgreSQL de demonstração
```

Fontes: Bricolage Grotesque e IBM Plex Mono, ambas sob a licença SIL OFL 1.1 (arquivos de licença em `frontend/fonts/`).

Projeto de portfólio, feito com apoio de IA. Todos os dados de exemplo são fictícios.
