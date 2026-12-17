# AGENTS.md — `leitor-docs`

Instruções operacionais para agentes de código neste repositório.

## Stack e Estrutura

- **Linguagem / Runtime**: Python `>=3.11, <3.15` gerenciado via `uv` (`uv_build`).
- **Pacote**: `src/leitor_docs/` (`core.py`, `parsers.py`, `cli.py`, `__init__.py`, `__main__.py`).
- **Testes**: `tests/test_main.py` (`unittest`).
- **Documentação**: `README.md` (guia rápido) e `docs/projeto.md` (referência técnica).
- **Restrição**: a pasta `/imgs/` é local e ignorada no `.gitignore`; nunca versionar imagens de documentos reais (LGPD/dados pessoais).

## Comandos de Validação

Antes de concluir qualquer alteração de código ou documentação, execute:

```bash
uv run ruff check src tests
uv run python -m unittest discover -s tests -v
```

## Convenções de Código e Commits

- **Estilo**: seguir `pyproject.toml` (`ruff`, `line-length = 100`, regras `E`, `F`, `I`, `UP`, `B`, `target-version = "py311"`).
- **Tipagem**: manter type hints completos (`from __future__ import annotations`, `TypedDict`, `Protocol`, marcador `py.typed`).
- **Commits**: Conventional Commits em Português do Brasil (ex.: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`).

## Documentação (`code-docs`)

Ao gerar, atualizar ou auditar documentação (`README.md`, `docs/projeto.md` ou docstrings):

1. **Skill recomendada**: utilize a skill `code-docs` disponível em <https://github.com/jbarros-gfvc/code-docs>.
2. **Regras obrigatórias (fallback offline caso a skill não esteja instalada)**:
   - **Inspeção antes da escrita**: leia o código-fonte e `pyproject.toml` antes de documentar.
   - **Fidelidade estrita**: documente apenas o que existe no código real; nunca invente flags, campos, funções ou dependências.
   - **Preservação**: nunca altere lógica de código ao adicionar ou revisar docstrings/comentários.
   - **Docstrings Python**: padrão **Google Style** (`Args:`, `Returns:`, `Raises:`) em módulos e funções públicas.
   - **Idioma**: Português do Brasil, mantendo termos técnicos consolidados em inglês.
   - **Sincronização**: ao alterar API pública, flags da CLI, dicionário de classificação, regexes ou parsers VIO, atualize `README.md` e `docs/projeto.md`.
