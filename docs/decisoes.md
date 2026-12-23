# Decisões

## 001 — Stack e ambiente reproduzível (23/12/2026)

**Contexto.** O projeto precisa de uma API HTTP e de persistência relacional,
com um ambiente reproduzível para desenvolvimento e CI.

**Decisão.** Usar Python 3.12, FastAPI e Uvicorn para a API; PostgreSQL,
SQLAlchemy 2, psycopg e Alembic para a futura persistência; httpx para o
futuro cliente PNCP. Usar uv com versões diretas fixadas e lockfile,
Ruff, mypy e pytest. O Compose fornece um PostgreSQL para desenvolvimento
e testes; no CI, o banco é fornecido como serviço.

**Trade-off.** O banco real aumenta o custo de inicialização dos testes,
mas permite validar o comportamento do PostgreSQL ao implementar a
persistência. O lockfile exige atualização deliberada de dependências.

**Origem.** Todos os arquivos desta etapa foram escritos do zero,
incluindo a configuração de ferramentas e o teste HTTP.

## 002 — Retry só para falhas transitórias (23/12/2026)

**Contexto.** A API pública pode limitar requisições ou falhar por instantes.

**Decisão.** O cliente só faz `GET`, com timeout e no máximo 4 tentativas.
Repete em 429, 5xx e falha de conexão (inclui timeout e conexão encerrada).
A espera dobra a cada tentativa (1 s, 2 s, 4 s; teto de 30 s) com jitter entre
metade e o valor cheio. `Retry-After`, em segundos ou data HTTP, substitui essa
espera, com teto de 120 s. Os demais status falham na hora. Os erros são
tipados e informam só o modelo da rota e o status, sem URL nem corpo.

**Trade-off.** Com o teto, um `Retry-After` maior é encurtado e a coleta pode
desistir antes do que o servidor pediu.

## 003 — Paginação que não perde dados em silêncio (23/12/2026)

**Decisão.** Em contratações, os totais anunciados na primeira página valem para
o lote inteiro: se mudarem, para mais ou para menos, ocorre
`PncpPaginationError` e o lote é refeito. Página repetida, pulada ou vazia antes
do fim, total negativo, incoerente ou diferente do recebido e corpo `null`
também geram erro. O endpoint de itens não informa totais: o cliente lê até a
primeira página vazia e falha se um número de item se repetir. Há um limite de
páginas por consulta.

**Limites.** Nos itens, um registro omitido pelo servidor não é detectável só
pela lista, e uma página vazia antes da hora encerra a leitura.

**Trade-off.** Uma publicação feita durante a leitura invalida o lote, que
precisa ser coletado de novo. Itens custam uma requisição a mais.

## 004 — Só empresa vira fornecedor (23/12/2026)

**Decisão.** Um resultado só vira `award` se for de pessoa jurídica com CNPJ
válido (numérico ou alfanumérico) e não estiver cancelado. Nome de fornecedor
com CPF descarta o registro; CPF em outros textos é substituído por
`[removido]`, mesmo com vários espaços entre os grupos. Campos não usados são
descartados. Um payload sem número do item, sequência e valor homologado não é
um resultado (contrato ou participante) e é ignorado; se tiver algum deles e
faltar outro obrigatório, ocorre erro.

**Limites.** Nome de pessoa sem CPF em texto livre não é detectado. Onze
dígitos sem a pontuação de CPF só são tratados como tal se os dígitos
verificadores baterem. Um resultado que perdesse os três campos ao mesmo tempo
seria ignorado sem erro.

## 005 — Só valores homologados (23/12/2026)

**Decisão.** `kind` prevê `homologado` e `contratado`, mas só `homologado` é
produzido. A API de contratos não informa a qual item o contrato se refere, e
ligar os dois por aproximação criaria dado falso. Contrato nunca vira `award`.

## 006 — Tipos e datas (23/12/2026)

**Decisão.** Valores são `Decimal` desde a leitura do JSON. A API envia data e
hora sem fuso; são lidas como horário de Brasília (UTC−3) e convertidas para
UTC. `result_date` é um dia do calendário e continua sendo `date`.

**Trade-off.** Publicações anteriores a 2019, feitas em horário de verão, podem
ficar deslocadas em uma hora.

## Origem da etapa do cliente e dos parsers (23/12/2026)

Base própria autorizada: o projeto anterior de automação do PNCP. Foram
reaproveitadas apenas ideias de lógica pura, reescritas: caminhos e nomes de
parâmetros das consultas, cálculo dos dígitos do CNPJ e normalização de texto
para busca. Nenhum dado, configuração, palavra-chave ou teste foi copiado.
Os campos de itens e resultados foram conferidos no OpenAPI público da API de
integração do PNCP. As fixtures são sintéticas.
