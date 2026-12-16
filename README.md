# leitor-docs

Biblioteca e CLI enxutas em Python para leitura e classificação offline de **CNH** e **CRLV** via QR Code VIO (com fallback automático para OCR PP-OCRv6 PT-BR), aceitando arquivos em disco, `bytes` ou streams binários (`BytesIO`).

## Arquitetura resumida

`Entrada (Path | bytes | BinaryIO)` → `carregar_imagem()` → **QR Code VIO** (`zxing-cpp` + parsers stdlib) → *(se válido, retorna direto)* / *(senão)* **Fallback OCR** (`RapidOCR` PP-OCRv6 PT-BR) → classificação por dicionário + extração via regex.

## Pré-requisitos e instalação

- **Python**: `>=3.11, <3.15`
- **Gerenciador**: [`uv`](https://docs.astral.sh/uv/)

```bash
uv sync
```

## Retorno padrão

```json
{
  "tipo_documento": "CRLV",
  "placa": "DBL7842",
  "renavam": "00537022074",
  "origem_extracao": "qrcode"
}
```

## Uso como biblioteca

```python
from leitor_docs import processar_documento

# Retorno enxuto padronizado (QR-first com fallback OCR)
resultado = processar_documento("crlv.jpg")

# Incluindo tempo (ms), detalhes da classificação e payload bruto/detalhado
resultado_completo = processar_documento(
    "crlv.jpg",
    incluir_payload=True,
    incluir_tempo=True,
    incluir_classificacao=True,
)

# Direto em memória (ex.: upload em API)
with open("crlv.pdf", "rb") as arq:
    resultado_memoria = processar_documento(arq.read())
```

## Uso pela CLI

```bash
uv run leitor-docs caminho/para/documento.pdf
uv run leitor-docs documento.pdf --payload --time --classification
uv run leitor-docs documento.pdf --pagina 0 --dpi 250 --payload --time --classification
```

## Testes e lint

```bash
uv run ruff check src tests
uv run python -m unittest discover -s tests -v
```

## Documentação

Consulte a documentação técnica completa em [docs/projeto.md](docs/projeto.md).
