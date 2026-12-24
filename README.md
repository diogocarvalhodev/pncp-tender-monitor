# pncp-tender-monitor

Coleta contratações do Portal Nacional de Contratações Públicas (PNCP) e disponibiliza consultas em uma API FastAPI com PostgreSQL.

[![CI](https://github.com/diogocarvalhodev/pncp-tender-monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/diogocarvalhodev/pncp-tender-monitor/actions/workflows/ci.yml)

## Como testar em 2 minutos

Com Docker e Compose instalados, na raiz do projeto:

```sh
docker compose up --build -d --wait
curl http://localhost:8000/health
curl http://localhost:8000/procurements
```

O Compose aplica as migrações automaticamente. A primeira construção pode levar alguns minutos. Em um banco novo, as respostas esperadas são `{"status":"ok"}` e `{"items":[],"page":1,"size":20,"total":0}`.
Explore a API pelo [Swagger UI](http://localhost:8000/docs). No PowerShell, use `curl.exe` nos exemplos.

### Coleta real (opcional)

Com os serviços em execução, escolha um dia de alguns meses atrás (publicações recentes podem ainda não ter resultados homologados):

```sh
docker compose exec -e COLLECTION_START=2026-06-01 -e COLLECTION_END=2026-06-01 -e COLLECTION_MODALITY=6 -e COLLECTION_KEYWORD=software api /app/.venv/bin/python -m app.collector
```

A coleta roda no contêiner e imprime as contagens da execução. Recomenda-se uma janela de um dia. Na validação local, cada dia levou de 3 a 11 minutos, pois todas as contratações da modalidade no período são lidas antes do filtro por palavra-chave.

### Consultas

Após a coleta opcional, experimente os filtros e substitua `1` pelo `id` devolvido pela lista para consultar os detalhes.

```sh
curl "http://localhost:8000/procurements?q=software&from=2026-06-01&to=2026-06-01"
curl "http://localhost:8000/procurements/1"
curl "http://localhost:8000/awards?page=1&size=50"
curl "http://localhost:8000/runs"
```

As listas são paginadas (`size` até 100), datas de filtro são inclusivas no horário de Brasília e valores monetários são textos decimais. Além dos filtros do exemplo, `uf` (sigla do estado) também é opcional.

Encerre os serviços com `docker compose down`.

## O que ele faz

- Coleta por período, modalidade e palavra-chave, com paginação e retry de falhas transitórias.
- Persiste contratações, itens e resultados homologados de pessoas jurídicas, com upsert pelas chaves oficiais.
- Registra cada execução, contagens, estado e erros sanitizados.
- Expõe API somente leitura com filtros, paginação, detalhes e histórico de execuções.

## Arquitetura

```mermaid
flowchart LR
    PNCP[API pública do PNCP]
    subgraph Compose[Docker Compose]
        C[Coletor CLI] -->|GET| PNCP
        C -->|Upsert transacional| DB[(PostgreSQL)]
        API[FastAPI] -->|Consultas| DB
    end
    Cliente[Cliente HTTP] --> API
```

## Decisões e trade-offs

- Retry limitado em GET e validação dos totais de paginação. Mudanças durante a leitura podem exigir recoletar o lote.
- Upsert por identidade oficial em uma transação. O lote completo ocupa memória antes da escrita.
- Consultas paginadas com snapshot por requisição. Páginas distantes têm custo crescente de `OFFSET`.

Veja [docs/decisoes.md](docs/decisoes.md).

## Testes

Com Python 3.12, uv, GNU Make e Docker Compose, rode `make check`. O comando verifica lint, formato, tipos e testes com PNCP simulado e PostgreSQL real, incluindo retry, paginação, privacidade, upsert e API. Cria um banco temporário de teste e remove seus recursos ao terminar. Com `DATABASE_URL` definida, usa bancos isolados no servidor indicado (requer permissão `CREATEDB`).

## Limites conhecidos

- Coleta manual, sem agendamento ou checkpoint. O filtro por palavra-chave é local.
- Itens sem descrição são pulados e a execução fica `partial`. Valores homologados iguais a zero são preservados como fornecidos pelo PNCP.
- Apenas resultados homologados são persistidos. Nomes de pessoas em texto livre sem CPF podem escapar da sanitização.
- API sem autenticação, voltada à execução local. `/health` verifica a aplicação HTTP.

## Uso de IA

Desenvolvido com apoio de agentes de IA; especificação, revisão e decisões são minhas.
