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
