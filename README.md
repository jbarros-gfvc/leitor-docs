# leitor-docs

Biblioteca e CLI enxutas em Python para leitura e classificação offline de **CNH** e **CRLV** via QR Code VIO (com fallback automático para OCR PP-OCRv6 PT-BR), aceitando arquivos em disco, `bytes` ou streams binários (`BytesIO`).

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

# Incluindo tempo de processamento (ms) e payload bruto/detalhado
resultado_completo = processar_documento("crlv.jpg", incluir_payload=True, incluir_tempo=True)

# Direto em memória (ex.: upload em API)
with open("crlv.pdf", "rb") as arq:
    resultado_memoria = processar_documento(arq.read())
```

## Uso pela CLI

```bash
uv sync
uv run leitor-docs caminho/para/documento.pdf
uv run leitor-docs documento.pdf --payload --time --classification
uv run leitor-docs documento.pdf --pagina 0 --dpi 250 --payload --time --classification
```

## Documentação

Consulte a documentação completa em [docs/projeto.md](docs/projeto.md).
