"""Núcleo do ``leitor-docs``: carregamento, QR Code, OCR, classificação e pipeline."""

from __future__ import annotations

import base64
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, BinaryIO, Literal, NotRequired, Protocol, TypedDict

import cv2
import numpy as np
import pymupdf
import zxingcpp
from rapidocr import RapidOCR

from leitor_docs.parsers import decodificar_qrcode_documento

TipoDocumento = Literal["CNH", "CRLV", "DESCONHECIDO"]
OrigemExtracao = Literal["qrcode", "ocr"]
EntradaDocumento = str | Path | bytes | bytearray | memoryview | BinaryIO

_PDF_MAGIC = b"%PDF-"
MINIMO_TERMOS_CLASSIFICACAO = 4
MINIMO_EXCLUSIVAS_CLASSIFICACAO = 1
_REGEX_PLACA_ANTIGA = re.compile(r"\b[A-Z]{3}-?[0-9]{4}\b")
_REGEX_PLACA_MERCOSUL = re.compile(r"\b[A-Z]{3}[0-9][A-Z][0-9]{2}\b")
_REGEX_CANDIDATO_PLACA = re.compile(r"\b[A-Z0-9]{3}-?[A-Z0-9]{4}\b")

# Dicionários posicionais p/ corrigir confusões comuns de OCR em placas brasileiras:
# posições 0..2 = sempre letras; posições 3, 5, 6 = sempre dígitos; posição 4 = mantida.
MAPA_LETRA_PARA_DIGITO: dict[str, str] = {
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "Z": "2",
    "A": "4",
    "S": "5",
    "G": "6",
    "T": "7",
    "B": "8",
}
MAPA_DIGITO_PARA_LETRA: dict[str, str] = {
    "0": "O",
    "1": "I",
    "2": "Z",
    "4": "A",
    "5": "S",
    "6": "G",
    "7": "T",
    "8": "B",
}

# Dicionário de termos oficiais p/ distinguir documentos reais de anotações manuscritas.
# Para classificar como CNH ou CRLV: >= 1 chave exclusiva E >= 4 termos no total.
DICIONARIO_CLASSIFICACAO: dict[Literal["CNH", "CRLV"], dict[str, tuple[str, ...]]] = {
    "CNH": {
        "exclusivas": (
            "HABILITACAO",
            "CNH",
            "PERMISSAO",
            "RENACH",
            "FILIACAO",
            "PRIMEIRA HABILITACAO",
            "SENATRAN",
            "DENATRAN",
            "DOC IDENTIDADE",
            "CAT HAB",
            "ACC",
        ),
        "comuns": (
            "CARTEIRA NACIONAL",
            "REPUBLICA FEDERATIVA",
            "BRASIL",
            "NACIONAL",
            "MINISTERIO",
            "INFRAESTRUTURA",
            "TRANSPORTES",
            "DETRAN",
            "NOME",
            "CPF",
            "NASCIMENTO",
            "VALIDADE",
            "CATEGORIA",
            "REGISTRO",
            "EMISSAO",
            "DATA",
            "NUMERO",
            "CODIGO",
            "SEGURANCA",
            "ORGAO",
            "EMISSOR",
            "UF",
            "OBSERVACOES",
            "LOCAL",
            "ASSINATURA",
            "PORTADOR",
        ),
    },
    "CRLV": {
        "exclusivas": (
            "RENAVAM",
            "PLACA",
            "CHASSI",
            "CRLV",
            "CRV",
            "LICENCIAMENTO",
            "EXERCICIO",
            "ANO FABRICACAO",
            "ANO MODELO",
            "COMBUSTIVEL",
            "CARROCERIA",
            "ESPECIE",
            "MARCA MODELO",
            "POTENCIA",
            "CILINDRADA",
            "CILINDRADAS",
            "EIXOS",
            "RNTRC",
            "PBT",
            "CMT",
        ),
        "comuns": (
            "CODIGO",
            "NUMERO",
            "DIGITAL",
            "SEGURANCA",
            "CERTIFICADO",
            "REGISTRO",
            "VEICULO",
            "DETRAN",
            "NOME",
            "CATEGORIA",
            "COR",
            "MOTOR",
            "LOTACAO",
            "CAPACIDADE",
            "OBSERVACOES",
            "LOCAL",
            "DATA",
            "CPF",
            "CNPJ",
        ),
    },
}

class LeitorDocsError(Exception):
    """Exceção base da biblioteca leitor-docs."""


class ArquivoNaoEncontradoError(LeitorDocsError, FileNotFoundError):
    """Lançada quando o caminho informado não aponta para um arquivo existente."""


class DocumentoInvalidoError(LeitorDocsError, ValueError):
    """Lançada quando a entrada não é imagem/PDF válido ou a página não existe."""


class MotorOCR(Protocol):
    """Protocolo mínimo compatível com RapidOCR para injeção e testes."""

    def __call__(self, img: object) -> Any: ...


class DadosQRCode(TypedDict):
    """Metadados e representações de um QR Code lido pelo ``zxing-cpp``."""

    formato: str
    tipo_conteudo: str
    texto: str
    base64: str
    hex: str
    tamanho_bytes: int


class PayloadDocumento(TypedDict):
    """Dados brutos e detalhados retornados quando ``incluir_payload=True``."""

    cpf: NotRequired[str]
    cnpj: NotRequired[str]
    datas_encontradas: NotRequired[list[str]]
    possui_qrcode: bool
    dados_qrcode: NotRequired[dict[str, Any]]
    qrcodes: list[DadosQRCode]
    texto_bruto: list[str]


class ResultadoDocumento(TypedDict):
    """Contrato padronizado de retorno de :func:`processar_documento`."""

    tipo_documento: TipoDocumento
    placa: str | None
    renavam: str | None
    origem_extracao: OrigemExtracao
    tempo_processamento_ms: NotRequired[float]
    classificacao: NotRequired[dict[str, Any]]
    payload: NotRequired[PayloadDocumento]


@lru_cache(maxsize=1)
def obter_motor_ocr() -> RapidOCR:
    """Inicializa e reutiliza o motor OCR em ONNX (PP-OCRv6 multilíngue/PT-BR) sob demanda.

    Returns:
        Instância cacheada de ``RapidOCR`` configurada para português (``pt``).
    """
    return RapidOCR(
        params={
            "Global.log_level": "warning",
            "Det.lang_type": "pt",
            "Rec.lang_type": "pt",
        }
    )


def _normalizar_para_busca(texto: str) -> str:
    """Remove acentos, converte para maiúsculas e normaliza separadores para busca por palavra."""
    sem_acentos = "".join(
        c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)
    )
    limpo = re.sub(r"[^A-Z0-9]+", " ", sem_acentos.upper()).strip()
    return f" {limpo} " if limpo else ""


def _renderizar_pagina_pdf(
    doc: pymupdf.Document,
    pagina: int,
    dpi: int,
    origem_desc: str,
) -> np.ndarray:
    if len(doc) == 0:
        raise DocumentoInvalidoError(f"O PDF não contém páginas: {origem_desc}")
    if pagina < 0 or pagina >= len(doc):
        raise DocumentoInvalidoError(
            f"Índice de página inválido ({pagina}); o PDF possui {len(doc)} página(s)."
        )
    pix = doc.load_page(pagina).get_pixmap(dpi=dpi, alpha=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
    return cv2.cvtColor(img, cv2.COLOR_RGB2BGR)


def _carregar_de_bytes(dados: bytes, pagina: int, dpi: int) -> np.ndarray:
    if not dados:
        raise DocumentoInvalidoError("Conteúdo do documento em memória está vazio.")

    if _PDF_MAGIC in dados[:1024]:
        try:
            with pymupdf.open(stream=dados, filetype="pdf") as doc:
                return _renderizar_pagina_pdf(doc, pagina=pagina, dpi=dpi, origem_desc="<bytes>")
        except DocumentoInvalidoError:
            raise
        except Exception as exc:
            raise DocumentoInvalidoError("Não foi possível abrir o PDF em memória.") from exc

    img = cv2.imdecode(np.frombuffer(dados, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise DocumentoInvalidoError("Não foi possível decodificar a imagem em memória.")
    return img


def carregar_imagem(
    origem: EntradaDocumento,
    pagina: int = 0,
    dpi: int = 250,
) -> np.ndarray:
    """Carrega página de PDF ou imagem a partir de caminho, bytes ou stream binário.

    Args:
        origem: Caminho em disco (``str``/``Path``), buffer em memória ou stream binário.
        pagina: Índice (base 0) da página a renderizar quando a entrada for PDF.
        dpi: Resolução de renderização em DPI para páginas PDF.

    Returns:
        Imagem decodificada no formato BGR (``numpy.ndarray``).

    Raises:
        ArquivoNaoEncontradoError: Se ``origem`` for caminho em disco inexistente.
        DocumentoInvalidoError: Se o conteúdo estiver vazio, corrompido, não for bytes
            ou o índice de página estiver fora do intervalo do PDF.
    """
    if isinstance(origem, (bytes, bytearray, memoryview)):
        return _carregar_de_bytes(bytes(origem), pagina=pagina, dpi=dpi)

    if hasattr(origem, "read"):
        conteudo = origem.read()
        if not isinstance(conteudo, (bytes, bytearray, memoryview)):
            raise DocumentoInvalidoError("Stream de entrada deve retornar bytes.")
        return _carregar_de_bytes(bytes(conteudo), pagina=pagina, dpi=dpi)

    caminho = Path(origem)
    if not caminho.is_file():
        raise ArquivoNaoEncontradoError(f"Arquivo não encontrado: {caminho}")

    if caminho.suffix.lower() == ".pdf":
        try:
            with pymupdf.open(caminho) as doc:
                return _renderizar_pagina_pdf(doc, pagina=pagina, dpi=dpi, origem_desc=str(caminho))
        except DocumentoInvalidoError:
            raise
        except Exception as exc:
            raise DocumentoInvalidoError(f"Não foi possível abrir o PDF: {caminho}") from exc

    img = cv2.imdecode(np.fromfile(caminho, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise DocumentoInvalidoError(f"Não foi possível decodificar a imagem: {caminho}")
    return img


def _extrair_qrcodes_com_bytes(
    img: np.ndarray,
    *,
    serializar_detalhes: bool = True,
) -> tuple[list[DadosQRCode], list[bytes]]:
    qrcodes: list[DadosQRCode] = []
    payloads: list[bytes] = []
    for r in zxingcpp.read_barcodes(img):
        if not r.bytes and not r.text:
            continue
        raw = bytes(r.bytes) if r.bytes else r.text.encode("latin-1", errors="ignore")
        payloads.append(raw)
        if serializar_detalhes:
            qrcodes.append(
                {
                    "formato": r.format.name,
                    "tipo_conteudo": r.content_type.name,
                    "texto": r.text,
                    "base64": base64.b64encode(raw).decode("ascii"),
                    "hex": raw.hex(),
                    "tamanho_bytes": len(raw),
                }
            )
    return qrcodes, payloads


def ler_qrcode(img: np.ndarray) -> list[DadosQRCode]:
    """Lê QR Codes (incluindo binários/padrão VIO), retornando texto e bytes em base64/hex.

    Args:
        img: Imagem BGR/escala de cinza contendo o documento.

    Returns:
        Lista de dicionários :class:`DadosQRCode` para cada código detectado.
    """
    qrcodes, _ = _extrair_qrcodes_com_bytes(img, serializar_detalhes=True)
    return qrcodes


def ler_qrcode_bytes(img: np.ndarray) -> list[bytes]:
    """Lê QR Codes retornando diretamente os payloads binários brutos.

    Args:
        img: Imagem BGR/escala de cinza contendo o documento.

    Returns:
        Lista de payloads ``bytes`` sem serialização adicional.
    """
    _, payloads = _extrair_qrcodes_com_bytes(img, serializar_detalhes=False)
    return payloads


def _analisar_classificacao(
    texto_completo: str,
    *,
    minimo_termos: int = MINIMO_TERMOS_CLASSIFICACAO,
    minimo_exclusivas: int = MINIMO_EXCLUSIVAS_CLASSIFICACAO,
) -> tuple[TipoDocumento, dict[str, Any]]:
    texto_delimitado = _normalizar_para_busca(texto_completo)
    detalhes: dict[str, Any] = {
        "minimo_termos": minimo_termos,
        "minimo_exclusivas": minimo_exclusivas,
    }
    if not texto_delimitado:
        for tipo_doc in DICIONARIO_CLASSIFICACAO:
            detalhes[tipo_doc] = {"exclusivas": [], "comuns": [], "total": 0}
        return "DESCONHECIDO", detalhes

    candidatos: list[tuple[int, int, Literal["CNH", "CRLV"]]] = []
    for tipo_doc, regras in DICIONARIO_CLASSIFICACAO.items():
        exclusivas = [
            termo for termo in regras["exclusivas"] if f" {termo} " in texto_delimitado
        ]
        comuns = [termo for termo in regras["comuns"] if f" {termo} " in texto_delimitado]
        total = len(exclusivas) + len(comuns)
        detalhes[tipo_doc] = {
            "exclusivas": exclusivas,
            "comuns": comuns,
            "total": total,
        }
        if len(exclusivas) >= minimo_exclusivas and total >= minimo_termos:
            candidatos.append((len(exclusivas), total, tipo_doc))

    if not candidatos:
        return "DESCONHECIDO", detalhes

    candidatos.sort(key=lambda item: (item[0], item[1]), reverse=True)
    if len(candidatos) > 1 and candidatos[0][:2] == candidatos[1][:2]:
        return "DESCONHECIDO", detalhes
    return candidatos[0][2], detalhes


def classificar_documento(
    texto_completo: str,
    *,
    minimo_termos: int = MINIMO_TERMOS_CLASSIFICACAO,
) -> TipoDocumento:
    """Classifica CNH ou CRLV exigindo >= 1 chave exclusiva e >= N termos do dicionário.

    Args:
        texto_completo: Texto concatenado extraído pelo OCR.
        minimo_termos: Quantidade mínima de termos distintos (exclusivos + comuns).

    Returns:
        ``"CNH"``, ``"CRLV"`` ou ``"DESCONHECIDO"``.
    """
    tipo_doc, _ = _analisar_classificacao(texto_completo, minimo_termos=minimo_termos)
    return tipo_doc


def _corrigir_candidato_placa(token: str) -> tuple[str, int] | None:
    """Corrige confusões de OCR por posição (0-2 letras; 3,5,6 dígitos; 4 mantida)."""
    limpo = token.replace("-", "")
    if len(limpo) != 7 or not any(ch.isdigit() for ch in limpo):
        return None

    chars = list(limpo)
    correcoes = 0

    for idx in (0, 1, 2):
        ch = chars[idx]
        if ch.isdigit():
            subst = MAPA_DIGITO_PARA_LETRA.get(ch)
            if subst is None:
                return None
            chars[idx] = subst
            correcoes += 1

    for idx in (3, 5, 6):
        ch = chars[idx]
        if ch.isalpha():
            subst = MAPA_LETRA_PARA_DIGITO.get(ch)
            if subst is None:
                return None
            chars[idx] = subst
            correcoes += 1

    if correcoes == 0 or correcoes > 2:
        return None

    candidata = "".join(chars)
    if _REGEX_PLACA_MERCOSUL.fullmatch(candidata) or _REGEX_PLACA_ANTIGA.fullmatch(candidata):
        return candidata, correcoes
    return None


def _extrair_placa_ocr(texto_completo: str) -> str | None:
    """Extrai placa Mercosul/antiga com fallback posicional p/ confusões de OCR."""
    texto_upper = texto_completo.upper()
    if (placa := _REGEX_PLACA_MERCOSUL.search(texto_upper)) or (
        placa := _REGEX_PLACA_ANTIGA.search(texto_upper)
    ):
        return placa.group(0)

    pos_rotulo = texto_upper.find("PLACA")
    melhores: list[tuple[int, int, int, str]] = []
    for match in _REGEX_CANDIDATO_PLACA.finditer(texto_upper):
        corrigida = _corrigir_candidato_placa(match.group(0))
        if corrigida is None:
            continue
        placa_norm, correcoes = corrigida
        # Prioriza candidatos logo após o rótulo "PLACA" e com menos correções
        if pos_rotulo != -1 and match.start() > pos_rotulo:
            prioridade_rotulo = 0
            distancia = match.start() - pos_rotulo
        else:
            prioridade_rotulo = 1
            distancia = match.start()
        melhores.append((prioridade_rotulo, correcoes, distancia, placa_norm))

    if not melhores:
        return None
    melhores.sort()
    return melhores[0][3]


def extrair_campos_basicos(texto_completo: str, tipo_doc: TipoDocumento) -> dict[str, Any]:
    """Extrai campos-chave de CNH e CRLV via regex e correção posicional de placa.

    Args:
        texto_completo: Texto bruto extraído pelo OCR.
        tipo_doc: Tipo classificado (``placa`` e ``renavam`` são extraídos apenas para ``"CRLV"``).

    Returns:
        Dicionário contendo ``tipo_documento`` e os campos encontrados (``cpf``, ``cnpj``,
        ``datas_encontradas``, ``placa`` e ``renavam``).
    """
    dados: dict[str, Any] = {"tipo_documento": tipo_doc}

    if cpf := re.search(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", texto_completo):
        dados["cpf"] = cpf.group(0)
    if cnpj := re.search(r"\b\d{2}\.\d{3}\.\d{3}/\d{4}-\d{2}\b", texto_completo):
        dados["cnpj"] = cnpj.group(0)
    if datas := re.findall(r"\b\d{2}/\d{2}/\d{4}\b", texto_completo):
        dados["datas_encontradas"] = datas

    if tipo_doc == "CRLV":
        if placa := _extrair_placa_ocr(texto_completo):
            dados["placa"] = placa
        if renavam := re.search(r"\b\d{11}\b", texto_completo):
            dados["renavam"] = renavam.group(0)

    return dados


def _extrair_linhas_ocr(saida: object) -> list[str]:
    if saida is None or not hasattr(saida, "txts"):
        return []
    txts = saida.txts
    return [str(t) for t in txts] if txts else []


def _montar_resultado(
    *,
    tipo_documento: TipoDocumento,
    placa: str | None,
    renavam: str | None,
    origem_extracao: OrigemExtracao,
    incluir_payload: bool,
    possui_qrcode: bool,
    qrcodes: list[DadosQRCode],
    texto_bruto: list[str],
    qr_doc: dict[str, Any] | None,
    campos_ocr: dict[str, Any] | None,
    tempo_processamento_ms: float | None,
    classificacao: dict[str, Any] | None = None,
) -> ResultadoDocumento:
    resultado: ResultadoDocumento = {
        "tipo_documento": tipo_documento,
        "placa": placa,
        "renavam": renavam,
        "origem_extracao": origem_extracao,
    }
    if tempo_processamento_ms is not None:
        resultado["tempo_processamento_ms"] = tempo_processamento_ms
    if classificacao is not None:
        resultado["classificacao"] = classificacao
    if not incluir_payload:
        return resultado

    payload: PayloadDocumento = {
        "possui_qrcode": possui_qrcode,
        "qrcodes": qrcodes,
        "texto_bruto": texto_bruto,
    }
    cpf = (qr_doc.get("cpf") if qr_doc else None) or (
        campos_ocr.get("cpf") if campos_ocr else None
    )
    cnpj = (qr_doc.get("cnpj") if qr_doc else None) or (
        campos_ocr.get("cnpj") if campos_ocr else None
    )
    datas = (qr_doc.get("datas_encontradas") if qr_doc else None) or (
        campos_ocr.get("datas_encontradas") if campos_ocr else None
    )
    if cpf:
        payload["cpf"] = cpf
    if cnpj:
        payload["cnpj"] = cnpj
    if datas:
        payload["datas_encontradas"] = datas
    if qr_doc is not None:
        payload["dados_qrcode"] = qr_doc["dados"]

    resultado["payload"] = payload
    return resultado


def processar_documento(
    origem: EntradaDocumento,
    *,
    pagina: int = 0,
    dpi: int = 250,
    motor_ocr: MotorOCR | None = None,
    incluir_payload: bool = False,
    incluir_tempo: bool = False,
    incluir_classificacao: bool = False,
) -> ResultadoDocumento:
    """Executa o pipeline completo: entrada -> QR Code VIO (CNH/CRLV) -> fallback OCR.

    Args:
        origem: Caminho em disco, bytes em memória ou stream binário (ex.: ``BytesIO``).
        pagina: Índice (base 0) da página em arquivos PDF.
        dpi: Resolução em DPI para renderização de PDFs.
        motor_ocr: Motor OCR opcional para injeção de dependência ou testes.
        incluir_payload: Se ``True``, inclui o bloco ``payload`` com dados brutos/detalhados.
        incluir_tempo: Se ``True``, inclui ``tempo_processamento_ms``.
        incluir_classificacao: Se ``True``, inclui ``classificacao`` com os critérios usados.

    Returns:
        Dicionário padronizado :class:`ResultadoDocumento`.

    Raises:
        ArquivoNaoEncontradoError: Se o caminho informado não existir.
        DocumentoInvalidoError: Se a entrada for inválida, corrompida ou página inexistente.
    """
    inicio = time.perf_counter() if incluir_tempo else 0.0
    img = carregar_imagem(origem, pagina=pagina, dpi=dpi)

    # 1. Fast path: decodifica QR Code VIO (CNH v2/v4/v5 ou CRLV-e v4/v5)
    qrcodes, payloads = _extrair_qrcodes_com_bytes(img, serializar_detalhes=incluir_payload)
    qr_doc = next(
        (dec for raw in payloads if (dec := decodificar_qrcode_documento(raw)) is not None),
        None,
    )

    if qr_doc is not None:
        tempo_ms = round((time.perf_counter() - inicio) * 1000, 2) if incluir_tempo else None
        classificacao_qr = (
            {
                "origem": "qrcode",
                "padrao": qr_doc["dados"].get("padrao"),
                "template_id": qr_doc["dados"].get("template_id"),
            }
            if incluir_classificacao
            else None
        )
        return _montar_resultado(
            tipo_documento=qr_doc["tipo_documento"],
            placa=qr_doc.get("placa"),
            renavam=qr_doc.get("renavam"),
            origem_extracao="qrcode",
            incluir_payload=incluir_payload,
            possui_qrcode=True,
            qrcodes=qrcodes,
            texto_bruto=[],
            qr_doc=qr_doc,
            campos_ocr=None,
            tempo_processamento_ms=tempo_ms,
            classificacao=classificacao_qr,
        )

    # 2. Fallback OCR (PP-OCRv6 multilíngue/PT-BR)
    ocr = motor_ocr or obter_motor_ocr()
    linhas_texto = _extrair_linhas_ocr(ocr(img))
    texto_completo = "\n".join(linhas_texto)

    # 3. Classificação por dicionário + extração de campos
    tipo_doc, detalhes_classificacao = _analisar_classificacao(texto_completo)
    campos = extrair_campos_basicos(texto_completo, tipo_doc)
    tempo_ms = round((time.perf_counter() - inicio) * 1000, 2) if incluir_tempo else None

    return _montar_resultado(
        tipo_documento=tipo_doc,
        placa=campos.get("placa"),
        renavam=campos.get("renavam"),
        origem_extracao="ocr",
        incluir_payload=incluir_payload,
        possui_qrcode=len(payloads) > 0,
        qrcodes=qrcodes,
        texto_bruto=linhas_texto,
        qr_doc=None,
        campos_ocr=campos,
        tempo_processamento_ms=tempo_ms,
        classificacao=detalhes_classificacao if incluir_classificacao else None,
    )
