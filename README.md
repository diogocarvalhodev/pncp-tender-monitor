# pncp-tender-monitor

Projeto em desenvolvimento para coletar e consultar contratações do Portal Nacional de Contratações Públicas (PNCP).

<!-- Selo do CI e link da demo serão adicionados quando houver publicação. -->

## Como testar em 2 minutos

Com Docker e Compose instalados, execute na raiz deste projeto:

```sh
docker compose up --build -d --wait
curl http://localhost:8000/health
```

Resposta esperada: `{"status":"ok"}`.

Para encerrar os serviços, use `docker compose down`.

## O que ele faz

- Expõe `GET /health` para verificar se a API responde.
- Disponibiliza um PostgreSQL com verificação de saúde pelo Compose.
- Coleta contratações por período, modalidade e palavra-chave.
- Persiste contratações, itens e resultados homologados por chaves oficiais.
- Executa análise estática, formatação e testes com versões travadas.

## Coleta local

Com o banco iniciado, defina as variáveis de `.env.example` no ambiente
do terminal, ajustando a URL e o período. Execute:

```sh
uv run --locked alembic upgrade head
uv run --locked python -m app.collector
```

O comando consulta o PNCP e imprime as contagens da execução. No Compose,
as migrações são aplicadas automaticamente antes de iniciar a API.

## Arquitetura

```mermaid
flowchart LR
    Client[Cliente HTTP] --> API[FastAPI /health]
    subgraph Compose
        API -. depende da saúde .-> DB[(PostgreSQL)]
    end
```

## Decisões e trade-offs

- FastAPI para iniciar a API com uma interface HTTP pequena e tipada.
- PostgreSQL, SQLAlchemy e Alembic para persistência relacional e migrações.
- uv e um lockfile para reproduzir o ambiente de Python 3.12 localmente e no CI.

Veja [docs/decisoes.md](docs/decisoes.md).

## Testes

Instale Python 3.12, uv, GNU Make e Docker Compose. Na raiz do projeto:

```sh
make check
```

O comando verifica lint, formato, tipos, cliente e parsers, migrações,
persistência, coleta com transporte HTTP simulado e o contrato de `GET /health`.
Ele cria um banco de testes temporário em uma porta local livre e remove
seus recursos ao terminar. Se a variável de ambiente `DATABASE_URL` estiver
definida, usa o servidor indicado para criar e remover bancos isolados
de teste (requer permissão CREATEDB).
Consulte `.env.example` para o formato da URL.

## Limites conhecidos

Os endpoints de consulta e a validação da coleta contra o PNCP real
serão desenvolvidos em etapas posteriores. O endpoint de saúde verifica
a resposta da aplicação HTTP.

## Uso de IA

Desenvolvido com apoio de agentes de IA; especificação, revisão e decisões são minhas.
