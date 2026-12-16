# Documentação do Projeto — `leitor-docs`

## 1. Visão Geral

O **leitor-docs** é uma biblioteca e CLI em Python voltada para a leitura, classificação e extração de dados de documentos veiculares e de habilitação brasileiros — especificamente **CNH** e **CRLV** — operando **100% offline**.

### Principais capacidades

- **Escopo focado**: classifica e processa apenas `CNH`, `CRLV` ou `DESCONHECIDO`.
- **Entrada flexível**: aceita caminho em disco (`str | Path`, com suporte a caracteres Unicode no Windows), dados em memória (`bytes | bytearray | memoryview`) ou streams binários (`BinaryIO`, como `io.BytesIO` / uploads de API), com detecção automática de PDF pelos *magic bytes* (`%PDF-`).
- **Pipeline QR-first com fallback automático para OCR**:
  - Lê QR Codes densos via `zxing-cpp` e tenta decodificar o payload **SERPRO/VIO** em **100% Python stdlib** (sem acionar OCR, em poucos milissegundos).
  - Quando não há QR Code legível ou quando o payload não passa na validação estrita, aciona o OCR offline (`RapidOCR` v3 com modelos **PP-OCRv6 multilíngue/PT-BR** embutidos).
- **Classificação OCR anti-manuscrito**: utiliza dicionário de termos oficiais (`DICIONARIO_CLASSIFICACAO`) exigindo **no mínimo 4 termos encontrados**, sendo **pelo menos 1 chave exclusiva** do documento.
- **Retorno padronizado e leve**: por padrão retorna apenas 4 campos (`tipo_documento`, `placa`, `renavam`, `origem_extracao`), permitindo solicitar sob demanda o tempo de processamento (`--time`), os termos de classificação (`--classification`) e os dados brutos/detalhados (`--payload`).

---

## 2. Arquitetura e Fluxo de Processamento

```mermaid
flowchart LR
    A["Entrada (Path, bytes ou BinaryIO)"] --> B["carregar_imagem()"]
    B --> C["zxingcpp.read_barcodes()"]
    C --> D{"decodificar_qrcode_documento()\n(VIO CNH v2 / CRLV-e v4-v5)"}
    D -- "Válido" --> G["ResultadoDocumento\norigem_extracao='qrcode'"]
    D -- "Sem QR / Inválido" --> E["obter_motor_ocr()\n(RapidOCR PP-OCRv6 PT-BR)"]
    E --> F["_analisar_classificacao()\n(>=1 exclusiva e >=4 termos)\n+ extrair_campos_basicos()"]
    F --> H["ResultadoDocumento\norigem_extracao='ocr'"]
```

### Etapas de `processar_documento()`

1. **Carregamento (`carregar_imagem`)**:
   - **Memória (`bytes` / `bytearray` / `memoryview` / `BinaryIO`)**: se detectar `%PDF-` nos primeiros 1024 bytes, abre via `pymupdf.open(stream=..., filetype="pdf")`; caso contrário, decodifica direto com `cv2.imdecode`.
   - **Disco (`str | Path`)**: valida existência, renderiza página de PDF (`dpi=250`, `alpha=False`) ou lê imagem via `numpy.fromfile` + `cv2.imdecode`.
2. **Leitura e decodificação de QR Code (`parsers.py`)**:
   - Extrai payloads binários sem perda via `zxingcpp.read_barcodes(img)`.
   - Tenta decodificar CNH VIO v2 ou VIO multibloco v4/v5 (CRLV-e e CNH).
   - Se válido, pula o OCR e retorna imediatamente (`origem_extracao="qrcode"`).
   - A serialização em `base64`/`hex` só é executada quando `incluir_payload=True`.
3. **Fallback OCR (`obter_motor_ocr`)**:
   - Instancia `RapidOCR` sob demanda com `@lru_cache(maxsize=1)` usando `Det.lang_type="pt"`, `Rec.lang_type="pt"` e `Global.log_level="warning"`.
4. **Classificação e extração via Regex**:
   - Classifica `CNH`, `CRLV` ou `DESCONHECIDO` pelo dicionário oficial e extrai `placa`, `renavam`, `cpf`, `cnpj` e `datas_encontradas`.

---

## 3. Estrutura do Projeto

```text
leitor-docs/
├── docs/
│   └── projeto.md              # Documentação técnica do projeto
├── src/
│   └── leitor_docs/
│       ├── __init__.py         # Exports públicos (__all__)
│       ├── __main__.py         # Execução via `python -m leitor_docs`
│       ├── cli.py              # Interface de linha de comando (argparse)
│       ├── core.py             # Tipos, exceções, carregamento, dicionário, OCR e pipeline
│       ├── parsers.py          # Parsers VIO 100% stdlib (CNH v2 + CRLV-e/CNH v4-v5)
│       └── py.typed            # Marcador PEP 561 para verificadores de tipo
├── tests/
│   └── test_main.py            # Testes unitários (unittest)
├── .gitattributes              # Padronização de fim de linha (LF) e arquivos binários
├── .gitignore                  # Ignora caches, .venv e /imgs/
├── .python-version             # Python alvo (3.14)
├── LICENSE                     # Licença MIT
├── pyproject.toml              # Metadados, dependências, entrypoint CLI e Ruff
├── uv.lock                     # Lockfile reproduzível gerenciado pelo uv
└── README.md                   # Guia rápido de uso
```

---

## 4. Classificação OCR por Dicionário e Extração Regex

### Regra de classificação (`classificar_documento` / `_analisar_classificacao`)

O texto do OCR é normalizado removendo acentos (`NFKD`), convertendo para maiúsculas e substituindo pontuação/quebras por espaço, garantindo busca por **palavra inteira** (sem falsos positivos de substring como `ACC` em `ACCOUNT` ou `CRV` em `CURVA`).

Para ser classificado como `CNH` ou `CRLV`, o texto precisa atender simultaneamente:

- **`MINIMO_EXCLUSIVAS_CLASSIFICACAO = 1`**: pelo menos **1 chave exclusiva** do documento.
- **`MINIMO_TERMOS_CLASSIFICACAO = 4`**: pelo menos **4 termos distintos no total** (`exclusivas + comuns`), permitindo reconhecer inclusive fotos aproximadas com pouco texto visível, mas rejeitando anotações manuscritas simples (ex.: `"Placa DBL7842 Renavam 00537022074"`) e documentos de outros tipos (RG, CIN, notas fiscais).
- Em caso de ambos atenderem, vence quem tiver maior `(qtd_exclusivas, qtd_total)`; empate exato retorna `DESCONHECIDO`.

#### Dicionário atual (`DICIONARIO_CLASSIFICACAO`)

- **`CNH` — exclusivas**: `HABILITACAO`, `CNH`, `PERMISSAO`, `RENACH`, `FILIACAO`, `PRIMEIRA HABILITACAO`, `SENATRAN`, `DENATRAN`, `DOC IDENTIDADE`, `CAT HAB`, `ACC`.
- **`CNH` — comuns**: `CARTEIRA NACIONAL`, `REPUBLICA FEDERATIVA`, `BRASIL`, `NACIONAL`, `MINISTERIO`, `INFRAESTRUTURA`, `TRANSPORTES`, `DETRAN`, `NOME`, `CPF`, `NASCIMENTO`, `VALIDADE`, `CATEGORIA`, `REGISTRO`, `EMISSAO`, `DATA`, `NUMERO`, `CODIGO`, `SEGURANCA`, `ORGAO`, `EMISSOR`, `UF`, `OBSERVACOES`, `LOCAL`, `ASSINATURA`, `PORTADOR`.
- **`CRLV` — exclusivas**: `RENAVAM`, `PLACA`, `CHASSI`, `CRLV`, `CRV`, `LICENCIAMENTO`, `EXERCICIO`, `ANO FABRICACAO`, `ANO MODELO`, `COMBUSTIVEL`, `CARROCERIA`, `ESPECIE`, `MARCA MODELO`, `POTENCIA`, `CILINDRADA`, `CILINDRADAS`, `EIXOS`, `RNTRC`, `PBT`, `CMT`.
- **`CRLV` — comuns**: `CODIGO`, `NUMERO`, `DIGITAL`, `SEGURANCA`, `CERTIFICADO`, `REGISTRO`, `VEICULO`, `DETRAN`, `NOME`, `CATEGORIA`, `COR`, `MOTOR`, `LOTACAO`, `CAPACIDADE`, `OBSERVACOES`, `LOCAL`, `DATA`, `CPF`, `CNPJ`.

### Extração via Regex (`extrair_campos_basicos`)

| Campo | Escopo | Expressão regular |
| --- | --- | --- |
| `placa` (Mercosul) | `CRLV` | `\b[A-Z]{3}[0-9][A-Z][0-9]{2}\b` |
| `placa` (Antiga) | `CRLV` | `\b[A-Z]{3}-?[0-9]{4}\b` |
| `renavam` | `CRLV` | `\b\d{11}\b` |
| `cpf` | Todos | `\b\d{3}\.\d{3}\.\d{3}-\d{2}\b` |
| `cnpj` | Todos | `\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b` |
| `datas_encontradas` | Todos | `\b\d{2}/\d{2}/\d{4}\b` |

> **Correção posicional de placa (OCR)**: quando as regex exatas não encontram placa, um fallback aplica dicionários de confusão OCR (`MAPA_DIGITO_PARA_LETRA` nas posições `0–2` e `MAPA_LETRA_PARA_DIGITO` nas posições `3, 5, 6`, mantendo a posição `4` intacta) apenas em candidatos de 7 caracteres que já contenham ao menos 1 dígito real e no máximo 2 correções (evitando falsos positivos em palavras comuns como `VALIDOS`), priorizando ocorrências após o rótulo `PLACA`. No match direto da regex antiga (`\b[A-Z]{3}-?[0-9]{4}\b`), um eventual hífen presente no texto é preservado; no fallback posicional, o hífen é removido.

---

## 5. Parsers Offline de QR Code VIO (`parsers.py`)

Implementados em **100% Python stdlib** (sem dependências criptográficas externas; focados em extração estruturada com validação de sanidade):

- **CNH VIO v2 (`parse_qrcode_cnh_v2`)**:
  - Envelope hexadecimal (10B) ou binário (5B) com `versao == 2`.
  - Templates suportados: `2`, `4` (18 campos) e `83` (19 campos, incluindo `nome_civil`).
  - Decodificação **6-bit MSB-first** (`ASCII 32..95`), campos separados por `^`, assinatura de 256 bytes e detecção de foto BPG (`possui_foto_bpg`).
  - Blindagem: exige `nome` não vazio e CPF válido (dígito verificador módulo 11).
- **CRLV-e / CNH VIO multibloco (`parse_qrcode_vio_multiblock`)**:
  - Suporta `versao == 4` (**7-bit MSB-first**, com acentuação PT-BR) e `versao == 5` (**6-bit MSB-first**).
  - Templates CRLV Digital suportados: `10`, `12`, `62` e `70` (e templates CNH `2`, `4`, `83`).
  - Extrai até 30 campos no CRLV-e (`placa`, `renavam`, `chassi`, `cpf_cnpj`, `nome`, `uf`, `exercicio`, `marca_modelo`, `ano_fabricacao`, `ano_modelo`, `combustivel`, `cor`, `motor`, `potencia`, `pbt`, `cmt`, `eixos`, `local`, `data`, `observacoes`, etc.).
  - Blindagem: exige placa válida e RENAVAM (9–11 dígitos); formata `cpf` ou `cnpj` validando módulo 11.

> **Referência**: especificação binária/templates VIO baseada no projeto MIT `helviojunior/digital-document-checker`.

---

## 6. Contrato de Saída (`ResultadoDocumento`)

### Campos de `ResultadoDocumento`

| Campo | Tipo | Obrigatório | Observação |
| --- | --- | --- | --- |
| `tipo_documento` | `"CNH" \| "CRLV" \| "DESCONHECIDO"` | Sim | Classificação final |
| `placa` | `str \| None` | Sim | Preenchida para `CRLV` quando encontrada |
| `renavam` | `str \| None` | Sim | Preenchido para `CRLV` quando encontrado |
| `origem_extracao` | `"qrcode" \| "ocr"` | Sim | Caminho que resolveu o documento |
| `tempo_processamento_ms` | `float` | Não (`NotRequired`) | Presente apenas com `incluir_tempo=True` / `--time` |
| `classificacao` | `dict[str, Any]` | Não (`NotRequired`) | Presente apenas com `incluir_classificacao=True` / `--classification` |
| `payload` | `PayloadDocumento` | Não (`NotRequired`) | Presente apenas com `incluir_payload=True` / `--payload` |

### Campos de `PayloadDocumento`

| Campo | Tipo | Obrigatório | Observação |
| --- | --- | --- | --- |
| `possui_qrcode` | `bool` | Sim | `True` se `zxing-cpp` leu ao menos 1 código |
| `qrcodes` | `list[DadosQRCode]` | Sim | Metadados, texto, `base64`, `hex` e `tamanho_bytes` |
| `texto_bruto` | `list[str]` | Sim | Linhas do OCR (`[]` quando resolvido via QR Code) |
| `cpf` | `str` | Não (`NotRequired`) | Presente quando encontrado no QR Code ou OCR |
| `cnpj` | `str` | Não (`NotRequired`) | Presente quando encontrado no QR Code ou OCR |
| `datas_encontradas` | `list[str]` | Não (`NotRequired`) | Presente quando há datas válidas extraídas |
| `dados_qrcode` | `dict[str, Any]` | Não (`NotRequired`) | Presente apenas quando o parser VIO decodifica com sucesso |

### Retorno padrão (enxuto)

```json
{
  "tipo_documento": "CRLV",
  "placa": "DBL7842",
  "renavam": "00537022074",
  "origem_extracao": "qrcode"
}
```

### Com `--time` e `--classification` (exemplo via OCR)

```json
{
  "tipo_documento": "CRLV",
  "placa": "AHU1003",
  "renavam": "00991807960",
  "origem_extracao": "ocr",
  "tempo_processamento_ms": 830.29,
  "classificacao": {
    "minimo_termos": 4,
    "minimo_exclusivas": 1,
    "CNH": {
      "exclusivas": [],
      "comuns": [],
      "total": 0
    },
    "CRLV": {
      "exclusivas": ["RENAVAM", "PLACA", "CRV", "EXERCICIO", "ANO FABRICACAO", "ANO MODELO"],
      "comuns": ["CODIGO", "NUMERO"],
      "total": 8
    }
  }
}
```

> Quando o documento é resolvido direto pelo QR Code (`origem_extracao == "qrcode"`), `classificacao` retorna `{"origem": "qrcode", "padrao": "VIO_CRLV_V4", "template_id": 70}`.

### Com `--payload` (`incluir_payload=True`)

```json
{
  "tipo_documento": "CRLV",
  "placa": "DBL7842",
  "renavam": "00537022074",
  "origem_extracao": "qrcode",
  "payload": {
    "possui_qrcode": true,
    "cnpj": "17.928.799/0001-83",
    "datas_encontradas": ["26/09/2025"],
    "dados_qrcode": {
      "padrao": "VIO_CRLV_V4",
      "versao_vio": 4,
      "template_id": 70,
      "placa": "DBL7842",
      "renavam": "00537022074",
      "chassi": "9BM958443DB906341",
      "marca_modelo": "M.BENZ/AXOR 2544 S"
    },
    "qrcodes": [
      {
        "formato": "QRCode",
        "tipo_conteudo": "Binary",
        "texto": "...",
        "base64": "...",
        "hex": "...",
        "tamanho_bytes": 365
      }
    ],
    "texto_bruto": []
  }
}
```

---

## 7. API Python e CLI

### Biblioteca Python

```python
import io
from pathlib import Path
from leitor_docs import LeitorDocsError, processar_documento

# Disco (retorno padrão enxuto)
res = processar_documento("imgs/crlv.jpg")

# Memória (bytes ou BytesIO) com todas as opções
conteudo = Path("imgs/crlv.pdf").read_bytes()
res_completo = processar_documento(
    io.BytesIO(conteudo),
    pagina=0,
    dpi=250,
    incluir_payload=True,
    incluir_tempo=True,
    incluir_classificacao=True,
)
```

> Também aceita o parâmetro opcional `motor_ocr: MotorOCR | None = None` para injeção de motor OCR customizado ou mocks em testes.

#### Principais funções públicas exportadas (`__all__`)

| Símbolo | Módulo | Papel |
| --- | --- | --- |
| `processar_documento(origem, *, pagina=0, dpi=250, ...)` | `core` | Pipeline completo QR-first com fallback OCR |
| `carregar_imagem(origem, pagina=0, dpi=250)` | `core` | Carrega imagem/página PDF de disco, `bytes` ou stream |
| `obter_motor_ocr()` | `core` | Instância cacheada (`@lru_cache`) do `RapidOCR` PT-BR |
| `ler_qrcode(img)` / `ler_qrcode_bytes(img)` | `core` | Leitura de QR Codes com metadados ou payloads brutos |
| `classificar_documento(texto_completo, *, minimo_termos=4)` | `core` | Classificação por dicionário (`CNH`, `CRLV` ou `DESCONHECIDO`) |
| `extrair_campos_basicos(texto_completo, tipo_doc)` | `core` | Extração regex de CPF, CNPJ, datas, placa e RENAVAM |
| `decodificar_qrcode_documento(dados)` | `parsers` | Tenta decodificar CNH VIO v2 ou VIO multibloco v4/v5 |
| `parse_qrcode_cnh_v2(dados)` | `parsers` | Parser VIO v2 para CNH (templates `2`, `4`, `83`) |
| `parse_qrcode_vio_multiblock(dados)` | `parsers` | Parser VIO v4/v5 para CRLV-e (`10`, `12`, `62`, `70`) e CNH |
| `validar_cpf(cpf)` / `validar_cnpj(cnpj)` | `parsers` | Validação de dígitos verificadores (módulo 11) |
| `main(argv=None)` | `cli` | Entrypoint programático da CLI |

Exceções públicas:
- `LeitorDocsError` (`Exception`): base da biblioteca.
- `ArquivoNaoEncontradoError` (`LeitorDocsError`, `FileNotFoundError`): caminho inexistente.
- `DocumentoInvalidoError` (`LeitorDocsError`, `ValueError`): bytes vazios, imagem/PDF corrompido ou página fora do intervalo.

### Interface de Linha de Comando (`leitor-docs`)

| Argumento / Flag | Padrão | Descrição |
| --- | --- | --- |
| `arquivo` | *(obrigatório)* | Caminho para imagem ou arquivo PDF |
| `--pagina N` | `0` | Índice da página em arquivos PDF |
| `--dpi N` | `250` | Resolução de renderização de PDFs |
| `--payload` | `False` | Inclui o bloco `payload` (dados brutos/detalhados) |
| `--time` | `False` | Inclui `tempo_processamento_ms` |
| `--classification` | `False` | Inclui `classificacao` com os termos encontrados |

Códigos de saída:
- `0`: processamento concluído com sucesso (JSON impresso em `stdout`).
- `1`: erro controlado de leitura/validação (`LeitorDocsError`, mensagem `Erro: ...` em `stderr`).
- `2`: erro de uso/argumentos inválidos (`argparse`).

Exemplos:

```bash
uv run leitor-docs imgs/crlv.jpg
uv run leitor-docs imgs/crlv.jpg --time --classification
uv run leitor-docs imgs/crlv.pdf --pagina 0 --dpi 250 --payload --time --classification
uv run python -m leitor_docs imgs/cnh.jpg --payload
```

---

## 8. Requisitos, Dependências e Validação

- **Python**: `>=3.11, <3.15` (ambiente configurado em `3.14`).
- **Gerenciador / Build**: `uv` (`uv_build`).

| Pacote | Papel |
| --- | --- |
| `rapidocr>=3.10.0` | Motor OCR offline com modelos PP-OCRv6 multilíngue/PT-BR embutidos |
| `onnxruntime` | Runtime ONNX usado pelo RapidOCR |
| `pymupdf` | Abertura e renderização de páginas PDF |
| `opencv-python-headless` | Decodificação e conversão de imagens |
| `numpy` | Buffers e arrays de imagem |
| `zxing-cpp` | Leitura de QR Codes densos (padrão VIO) |
| `ruff` *(dev)* | Linter e verificação de estilo/imports |

### Comandos de desenvolvimento

```bash
uv sync
uv run ruff check src tests
uv run python -m unittest discover -s tests -v
```

---

## 9. Métricas de Acurácia e Desempenho (Amostra Real)

Avaliação realizada em amostra aleatória de **100 imagens reais** de CRLV (extraídas de base com 12.916 arquivos) com validação manual das placas lidas e medição de latência via `incluir_tempo=True`.

### Acurácia por origem de extração

| Origem | Corretos | Erros | Descartados *(não-CRLV)* | Acurácia *(válidos)* |
| --- | ---: | ---: | ---: | ---: |
| **`qrcode`** | 34 | 0 | 0 | **100,00%** |
| **`ocr`** | 60 | 5 | 1 | **92,31%** |
| **Total** | **94** | **5** | **1** | **94,95%** |

### Tempo de processamento

| Origem | Qtd | Total | Média | Mediana | Mín / Máx |
| --- | ---: | ---: | ---: | ---: | ---: |
| **`qrcode`** | 34 | 0,83 s | **24,3 ms** | 19,6 ms | 6,9 / 118,5 ms |
| **`ocr`** | 66 | 38,40 s | **581,9 ms** *(571,9 ms sem cold start)* | 533,3 ms | 221,3 / 1.394,0 ms |
| **Geral** | 100 | **39,23 s** | **392,3 ms** | 480,3 ms | 6,9 / 1.394,0 ms |

### Principais achados

- **Ganho do pipeline QR-first**: o caminho `qrcode` resolveu 34% da amostra com **100% de acerto** e latência média ~**24x menor** que o fallback OCR (`24,3 ms` vs. `581,9 ms`).
- **Filtro anti-falso-positivo**: o único arquivo fora do escopo (`não-CRLV`) foi corretamente rejeitado como `DESCONHECIDO`.
- **Natureza dos 5 erros em `ocr`**:
  - **3 rejeições por classificação (`DESCONHECIDO`)** em fotos de tela com cabeçalhos muito distorcidos (menos de 4 termos do dicionário reconhecidos, embora o OCR tenha capturado o texto da placa em parte dos casos).
  - **2 erros visuais de caractere no OCR** em posições sem correção posicional possível (confusão `1`/`I` na posição 4, ambígua entre padrão antigo e Mercosul, e `N`/`M` na posição 0).

---

## 10. Limitações Conhecidas

- **Assinatura criptográfica VIO**: o parser foca em extração offline sem dependências criptográficas adicionais; não verifica assinatura RSA/ECDSA contra chaves públicas do SERPRO/SENATRAN.
- **Texto manuscrito**: o OCR PP-OCRv6 é voltado para texto impresso; anotações manuscritas e textos fora do padrão oficial retornam `DESCONHECIDO` pela regra do dicionário.
- **PDF multipágina**: processa uma página por chamada (`pagina=0` por padrão).
