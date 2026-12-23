# Decisões

## 001 — Stack e ambiente reproduzível (23/12/2026)

**Contexto.** O projeto precisa de uma API HTTP e de persistência relacional,
com um ambiente reproduzível para desenvolvimento e CI.

**Decisão.** Usar Python 3.12, FastAPI e Uvicorn para a API; PostgreSQL,
SQLAlchemy 2, psycopg e Alembic para a persistência; httpx para o
cliente PNCP. Usar uv com versões diretas fixadas e lockfile,
Ruff, mypy e pytest. O Compose fornece um PostgreSQL para desenvolvimento
e testes; no CI, o banco é fornecido como serviço.

**Trade-off.** O banco real aumenta o custo de inicialização dos testes,
mas permite validar o comportamento da persistência no PostgreSQL.
O lockfile exige atualização deliberada de dependências.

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
`PncpPaginationError`, a coleta termina `failed` e deve ser repetida manualmente.
Página repetida, pulada ou vazia antes do fim, total negativo, incoerente ou
diferente do recebido e corpo `null` também geram erro. Para um lote com
registros, o total de páginas não pode superar o de registros.
O número da página com dados deve ser inteiro e
corresponder ao solicitado, e valores booleanos são rejeitados também em
páginas vazias. O endpoint de itens não informa totais: o cliente lê até a
primeira página vazia e falha se um número de item se repetir. Há um limite de
páginas por consulta.

**Limites.** Nos itens, um registro omitido pelo servidor não é detectável só
pela lista, e uma página vazia antes da hora encerra a leitura.

**Trade-off.** Uma publicação que altere os totais durante a leitura invalida
o lote. Itens custam uma requisição a mais.

## 004 — Resultados homologados de pessoas jurídicas (23/12/2026)

**Decisão.** Um resultado só vira `award` se for de pessoa jurídica com CNPJ
válido (numérico ou alfanumérico) e não estiver cancelado. Nome de fornecedor
com CPF descarta o registro; CPF em outros textos é substituído por
`[removido]`, mesmo com vários espaços entre os grupos. Campos não usados são
descartados. Sem os três marcadores (número do item, sequência e valor
homologado), o parser ignora o conteúdo como contrato ou participante.
Em resultados, `tipoPessoa` ausente ou diferente de `PJ`, `PF` e `PE` gera
erro de parsing. `PF` e `PE` são descartados. Em resultados de `PJ`, a falta
de outro campo obrigatório gera erro.

O participante apresenta uma proposta. O vencedor tem sua proposta selecionada.
Na homologação, a autoridade competente confirma o resultado. O contratado
tem um contrato formalizado.

`kind` prevê `homologado` e `contratado`, mas só `homologado` é
produzido. A API de contratos não informa a qual item o contrato se refere, e
ligar os dois por aproximação criaria dado falso. Contrato nunca vira `award`.
Valor homologado zero é preservado como informado pela fonte.

**Limites.** Nome de pessoa sem CPF em texto livre não é detectado. Onze
dígitos sem a pontuação de CPF só são tratados como tal se os dígitos
verificadores baterem. Se os três marcadores sumirem juntos, o resultado é
ignorado sem aviso e pode ser apagado do banco na recoleta. O descarte de
pessoas físicas e de contratos restringe a cobertura dos resultados.

## 005 — Tipos e datas (23/12/2026)

**Decisão.** Valores são `Decimal` desde a leitura do JSON. A API envia data e
hora sem fuso; são lidas como horário de Brasília (UTC−3) e convertidas para
UTC. `result_date` é um dia do calendário e continua sendo `date`.

**Trade-off.** Publicações anteriores a 2019, feitas em horário de verão, podem
ficar deslocadas em uma hora.

## 006 — Identidade e índices de consulta (23/12/2026)

**Decisão.** As chaves naturais são o número de controle da contratação,
o número do item dentro da contratação e a sequência do resultado dentro
do item. As restrições únicas sustentam o upsert PostgreSQL; as FKs garantem
a integridade entre os registros. Valores usam Numeric sem arredondamento
imposto e os instantes usam timestamptz. Uma restrição CHECK limita kind.

- B-tree em uf: igualdade no filtro por UF.
- B-tree em published_at: intervalos e ordenação pela publicação.
- GIN com pg_trgm em object: busca por trecho com ILIKE.

**Trade-off.** Os índices custam espaço e trabalho na escrita. O índice de
trigramas exige a extensão pg_trgm, instalada pela migration e preservada
no downgrade por ser compartilhável com outros objetos.

## 007 — Coleta atômica e registro de execução (23/12/2026)

**Decisão.** O lote é buscado e interpretado em memória antes de iniciar
a transação de escrita. ON CONFLICT atualiza pela identidade oficial e
IS DISTINCT FROM evita contar mudanças inexistentes, inclusive com NULL.
As contratações são processadas em ordem de chave para serializar escritas
concorrentes sobre os mesmos registros. Entre coletas sobrepostas, vence a
que grava por último, mesmo que tenha lido a origem antes.
Uma alteração na contratação, em qualquer item ou resultado conta como
atualização da contratação.

Resultados desaparecidos, cancelados ou descartados são removidos dos
itens recoletados. Itens ausentes e seus resultados são excluídos quando
a lista de itens foi lida integralmente e sem erro de parsing. Se algum item
for ilegível, preservam-se os itens ausentes. Em erro de parsing de resultado,
preserva-se a sequência malformada já conhecida. Se a sequência for
desconhecida, removem-se somente os descartes identificáveis, pois não é
possível confirmar as ausências. Se uma sequência de resultado aparecer
mais de uma vez no mesmo item, todos os registros repetidos são erros de
parsing e preserva-se o resultado anteriormente armazenado naquela sequência.

Se a coleta cair no meio da leitura, a próxima tentativa recomeça a janela
inteira, sem checkpoint.

O registro running é confirmado em transação própria. O estado de sucesso
ou partial é confirmado junto ao lote, e failed é registrado em outra
transação após o rollback. Exceções inesperadas, inclusive interrupção pelo
teclado, registram failed com mensagem fixa e são relançadas. Datas cuja
conversão para UTC fique fora do intervalo são erros de parsing.
Erros armazenam apenas nomes de campos e contagens ou mensagens controladas.
Uma mudança em campo obrigatório dos parsers gera `partial` e o nome do campo
aparece em `/runs`. Erro de formato ou paginação detectado pelo cliente gera
`failed` com a mensagem genérica `PNCP client error`. Campo opcional renomeado
pode virar `null` sem aviso. O limite dos três marcadores consta na decisão 004.
Já `niFornecedor` renomeado descarta o resultado sem aviso e pode apagar o que estava gravado. Se os campos de
cancelamento (`situacaoCompraItemResultadoId`, `dataCancelamento`) forem renomeados, um resultado cancelado pode ser gravado como homologado.
Fetched conta contratações recebidas antes do filtro. A palavra-chave é
filtrada localmente; recomenda-se coletar um dia por vez, pois todas as
contratações da modalidade no período são lidas. Itens sem descrição são
ilegíveis e levam ao estado partial. Testes criam e removem
bancos com nomes aleatórios,
exigindo permissão CREATEDB no servidor de teste.

**Trade-off.** A memória cresce com o tamanho do lote. Uma interrupção
abrupta ou indisponibilidade prolongada do banco pode deixar running
pendente, pois não há reconciliador nesta etapa.

**Proposta para produção (a implementar).** Cron diário para coletar a janela
de um dia, com trava contra execuções sobrepostas e alertas para `partial`,
`failed` ou `running` acima do tempo esperado.

**Origem.** Modelos, migrations, repositório, coletor e testes escritos do zero;
o coletor usa o cliente e os parsers já implementados na etapa anterior.

## 008 — Paginação e filtros de consulta (23/12/2026)

**Decisão.** As listas recebem `page` e `size` (padrão 20, máximo 100) e
devolvem também `total`. A ordem é do mais recente para o mais antigo, com
`id` como desempate; resultados sem data vão para o fim. Cada requisição lê
um único snapshot (REPEATABLE READ, somente leitura), então total e
registros aninhados concordam mesmo durante uma coleta.

`uf`, `q`, `from` e `to` se combinam com E. `q` usa ILIKE com
`%`, `_` e `\` escapados, forma elegível ao índice de trigramas (o plano
escolhido pelo PostgreSQL depende dos dados e não foi medido). `from` e `to`
são dias inclusivos no horário de Brasília (decisão 005), convertidos em um
intervalo sobre `published_at`, sem função na coluna. `{id}` é o interno,
porque o número de controle do PNCP contém `/`.

**Trade-off.** É simples de usar e permite saltar para qualquer página, mas
o OFFSET fica mais caro em páginas distantes, o total exige uma segunda
consulta e uma coleta entre duas requisições pode repetir ou pular registros.
Cursor resolveria isso, sem salto de página nem número de páginas. Os índices
atuais bastam para o volume esperado.

**Limites.** A busca diferencia acentos. Termos com menos de três caracteres
não se beneficiam do índice de trigramas.

**Origem.** Rotas, consultas, modelos de resposta e testes da API escritos
do zero, sobre os modelos de persistência da etapa anterior.

## Origem da etapa do cliente e dos parsers (23/12/2026)

Base própria autorizada: o projeto anterior de automação do PNCP. Foram
reaproveitadas apenas ideias de lógica pura, reescritas: caminhos e nomes de
parâmetros das consultas, cálculo dos dígitos do CNPJ e normalização de texto
para busca. Nenhum dado, configuração, palavra-chave ou teste foi copiado.
Os campos de itens e resultados foram conferidos no OpenAPI público da API de
integração do PNCP. As fixtures são sintéticas.
