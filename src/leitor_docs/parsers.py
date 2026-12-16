"""Parsers offline (100% stdlib) para QR Codes VIO de CNH e CRLV-e.

Suporta:
- **CNH (SERPRO/VIO v2)**: envelope hex/binário + 6-bit MSB-first (templates 2, 4 e 83).
- **CRLV-e / CNH (VIO multibloco v4 7-bit e v5 6-bit)**: templates CRLV 10, 12, 62, 70 e CNH.

Referência de especificação binária/templates:
``helviojunior/digital-document-checker`` (Licença MIT).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

ALFABETO_6BIT = " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_"
ALFABETO_7BIT = (
    " ABCÇDEFGHIJKLMNOPQRSTUVWXYZabcçdefghijklmnopqrstuvwxyz0123456789"
    "áàéíóúüñÁÀÉÍÓÚÜÑÃãÂâÔôÕõ=+-/\\*_|()[]{}<>#%&@'\".:;,!?$\n~^êÊºª§"
)
_INDICE_6BIT = {ch: idx for idx, ch in enumerate(ALFABETO_6BIT)}
_INDICE_7BIT = {ch: idx for idx, ch in enumerate(ALFABETO_7BIT)}

_CNH_ASSINATURA_BYTES = 256

_CNH_CAMPOS_PADRAO = (
    "nome",
    "identidade",
    "cpf",
    "data_nascimento",
    "filiacao_pai",
    "filiacao_mae",
    "permissao",
    "acc",
    "categoria",
    "numero_registro",
    "data_validade",
    "data_primeira_habilitacao",
    "observacoes",
    "local_emissao",
    "uf_emissao",
    "data_emissao",
    "numero_validacao_cnh",
    "numero_renach",
)

_CNH_CAMPOS_TEMPLATE_83 = (
    "nome",
    "nome_civil",
    "identidade",
    "cpf",
    "data_nascimento",
    "filiacao_pai",
    "filiacao_mae",
    "permissao",
    "acc",
    "categoria",
    "numero_registro",
    "data_validade",
    "data_primeira_habilitacao",
    "observacoes",
    "local_emissao",
    "uf_emissao",
    "data_emissao",
    "numero_validacao_cnh",
    "numero_renach",
)

_CRLV_CAMPOS_62_70 = (
    "codigo_seguranca_cla",
    "numero_crv",
    "uf",
    "renavam",
    "rntrc",
    "exercicio",
    "nome",
    "cpf_cnpj",
    "placa",
    "chassi",
    "especie",
    "tipo",
    "carroceria",
    "combustivel",
    "ano_fabricacao",
    "ano_modelo",
    "marca_modelo",
    "lotacao",
    "potencia",
    "cilindradas",
    "categoria",
    "cor",
    "motor",
    "capacidade_maxima_carga",
    "pbt",
    "cmt",
    "eixos",
    "local",
    "data",
    "observacoes",
)

_CRLV_CAMPOS_12 = (
    "numero_tipografico",
    "codigo_seguranca",
    "via",
    "uf",
    "renavam",
    "rntrc",
    "exercicio",
    "nome",
    "cpf_cnpj",
    "placa",
    "chassi",
    "especie",
    "tipo",
    "carroceria",
    "combustivel",
    "ano_fabricacao",
    "ano_modelo",
    "marca_modelo",
    "capacidade",
    "potencia",
    "cilindradas",
    "categoria",
    "cor",
    "motor",
    "local",
    "data",
    "observacoes",
)

_CRLV_CAMPOS_10 = (
    "numero",
    "codigo_seguranca",
    "via",
    "uf",
    "renavam",
    "rntrc",
    "exercicio",
    "nome",
    "cpf_cnpj",
    "placa",
    "chassi",
    "especie",
    "tipo",
    "combustivel",
    "ano_fabricacao",
    "ano_modelo",
    "marca_modelo",
    "capacidade",
    "potencia",
    "cilindradas",
    "categoria",
    "cor",
    "motor",
    "local",
    "data",
    "validade",
    "observacoes",
)

_CNH_TEMPLATES: dict[int, tuple[str, ...]] = {
    2: _CNH_CAMPOS_PADRAO,
    4: _CNH_CAMPOS_PADRAO,
    83: _CNH_CAMPOS_TEMPLATE_83,
}

_CRLV_TEMPLATES: dict[int, tuple[str, ...]] = {
    10: _CRLV_CAMPOS_10,
    12: _CRLV_CAMPOS_12,
    62: _CRLV_CAMPOS_62_70,
    70: _CRLV_CAMPOS_62_70,
}

_PLACA_RE = re.compile(r"^[A-Z]{3}-?\d[A-Z0-9]\d{2}$")


def validar_cpf(cpf: str) -> bool:
    """Valida CPF pelos dois dígitos verificadores (módulo 11).

    Args:
        cpf: CPF com ou sem máscara.

    Returns:
        ``True`` se possuir 11 dígitos válidos e não repetidos; caso contrário, ``False``.
    """
    digitos = re.sub(r"\D", "", cpf)
    if len(digitos) != 11 or digitos == digitos[0] * 11:
        return False

    numeros = [int(d) for d in digitos]
    soma1 = sum(numeros[i] * (10 - i) for i in range(9))
    dv1 = (soma1 * 10) % 11
    dv1 = 0 if dv1 == 10 else dv1
    if numeros[9] != dv1:
        return False

    soma2 = sum(numeros[i] * (11 - i) for i in range(10))
    dv2 = (soma2 * 10) % 11
    dv2 = 0 if dv2 == 10 else dv2
    return numeros[10] == dv2


def formatar_cpf(cpf: str) -> str:
    """Formata 11 dígitos como ``000.000.000-00``.

    Args:
        cpf: CPF com ou sem pontuação.

    Returns:
        CPF formatado ou a string original sem espaços nas bordas se não tiver 11 dígitos.
    """
    digitos = re.sub(r"\D", "", cpf)
    if len(digitos) != 11:
        return cpf.strip()
    return f"{digitos[0:3]}.{digitos[3:6]}.{digitos[6:9]}-{digitos[9:11]}"


def validar_cnpj(cnpj: str) -> bool:
    """Valida CNPJ pelos dois dígitos verificadores (módulo 11).

    Args:
        cnpj: CNPJ com ou sem máscara.

    Returns:
        ``True`` se possuir 14 dígitos válidos e não repetidos; caso contrário, ``False``.
    """
    digitos = re.sub(r"\D", "", cnpj)
    if len(digitos) != 14 or digitos == digitos[0] * 14:
        return False

    numeros = [int(d) for d in digitos]
    pesos1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    resto1 = sum(numeros[i] * pesos1[i] for i in range(12)) % 11
    dv1 = 0 if resto1 < 2 else 11 - resto1
    if numeros[12] != dv1:
        return False

    pesos2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    resto2 = sum(numeros[i] * pesos2[i] for i in range(13)) % 11
    dv2 = 0 if resto2 < 2 else 11 - resto2
    return numeros[13] == dv2


def formatar_cnpj(cnpj: str) -> str:
    """Formata 14 dígitos como ``00.000.000/0000-00``.

    Args:
        cnpj: CNPJ com ou sem pontuação.

    Returns:
        CNPJ formatado ou a string original sem espaços nas bordas se não tiver 14 dígitos.
    """
    digitos = re.sub(r"\D", "", cnpj)
    if len(digitos) != 14:
        return cnpj.strip()
    return f"{digitos[0:2]}.{digitos[2:5]}.{digitos[5:8]}/{digitos[8:12]}-{digitos[12:14]}"


def _decodificar_nbits(dados: bytes, n_bits: int, alfabeto: str) -> str:
    if not dados:
        return ""
    total_bits = len(dados) * 8
    total_simbolos = total_bits // n_bits
    mascara = (1 << n_bits) - 1
    limite = len(alfabeto)
    valor = int.from_bytes(dados, "big")
    chars: list[str] = []
    for i in range(total_simbolos):
        shift = total_bits - (i + 1) * n_bits
        simbolo = (valor >> shift) & mascara
        if simbolo >= limite:
            raise ValueError(f"Símbolo {simbolo} fora do alfabeto de {n_bits} bits")
        chars.append(alfabeto[simbolo])
    return "".join(chars)


def _codificar_nbits(texto: str, n_bits: int, indice: dict[str, int]) -> bytes:
    if not texto:
        return b""
    acc = 0
    for ch in texto:
        if ch not in indice:
            raise ValueError(f"Caractere fora do alfabeto de {n_bits} bits: {ch!r}")
        acc = (acc << n_bits) | indice[ch]
    total_bits = len(texto) * n_bits
    sobra = (8 - (total_bits % 8)) % 8
    acc <<= sobra
    return acc.to_bytes((total_bits + sobra) // 8, "big")


def decodificar_6bit(dados: bytes) -> str:
    """Decodifica fluxo empacotado em 6 bits por caractere (MSB-first, ASCII 32..95).

    Args:
        dados: Sequência de bytes empacotada em 6 bits.

    Returns:
        Texto decodificado.

    Raises:
        ValueError: Se algum símbolo decodificado exceder ``ALFABETO_6BIT``.
    """
    return _decodificar_nbits(dados, 6, ALFABETO_6BIT)


def codificar_6bit(texto: str) -> bytes:
    """Codifica texto no alfabeto ASCII 32..95 em 6 bits por símbolo (MSB-first).

    Args:
        texto: Texto contendo apenas caracteres presentes em ``ALFABETO_6BIT``.

    Returns:
        Bytes empacotados com padding zero à direita no último byte.

    Raises:
        ValueError: Se algum caractere não pertencer a ``ALFABETO_6BIT``.
    """
    return _codificar_nbits(texto, 6, _INDICE_6BIT)


def decodificar_7bit(dados: bytes) -> str:
    """Decodifica fluxo empacotado em 7 bits por caractere (MSB-first, padrão VIO v4).

    Args:
        dados: Sequência de bytes empacotada em 7 bits.

    Returns:
        Texto decodificado.

    Raises:
        ValueError: Se algum símbolo decodificado exceder ``ALFABETO_7BIT``.
    """
    return _decodificar_nbits(dados, 7, ALFABETO_7BIT)


def codificar_7bit(texto: str) -> bytes:
    """Codifica texto no alfabeto VIO v4 em 7 bits por símbolo (MSB-first).

    Args:
        texto: Texto contendo apenas caracteres presentes em ``ALFABETO_7BIT``.

    Returns:
        Bytes empacotados com padding zero à direita no último byte.

    Raises:
        ValueError: Se algum caractere não pertencer a ``ALFABETO_7BIT``.
    """
    return _codificar_nbits(texto, 7, _INDICE_7BIT)


def _extrair_envelope_vio(dados: bytes) -> tuple[int, int, bytes] | None:
    """Extrai ``(timestamp, versao, payload)`` do cabeçalho hex (10B) ou binário (5B)."""
    if len(dados) < 10:
        return None
    try:
        head = dados[:10].decode("ascii")
        return int(head[:8], 16), int(head[8:10], 16), dados[10:]
    except (ValueError, UnicodeDecodeError):
        return int.from_bytes(dados[0:4], "big"), dados[4], dados[5:]


def _normalizar_data(valor: str) -> str:
    limpo = valor.strip()
    if re.fullmatch(r"\d{8}", limpo):
        return f"{limpo[0:2]}/{limpo[2:4]}/{limpo[4:8]}"
    return limpo


def _formatar_timestamp(timestamp: int) -> str | None:
    try:
        return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _montar_cnh(
    valores: list[str],
    *,
    versao: int,
    template_id: int,
    timestamp: int,
    possui_foto_bpg: bool,
) -> dict[str, Any] | None:
    ordem = _CNH_TEMPLATES.get(template_id)
    if ordem is None:
        return None

    campos: dict[str, Any] = {
        nome: valores[i] for i, nome in enumerate(ordem) if i < len(valores) and valores[i]
    }
    cpf_bruto = str(campos.get("cpf", ""))
    if not campos.get("nome") or not validar_cpf(cpf_bruto):
        return None

    cpf_fmt = formatar_cpf(cpf_bruto)
    campos["cpf"] = cpf_fmt

    datas: list[str] = []
    for chave in ("data_nascimento", "data_validade", "data_primeira_habilitacao", "data_emissao"):
        bruto = campos.get(chave)
        if isinstance(bruto, str) and bruto:
            norm = _normalizar_data(bruto)
            campos[chave] = norm
            datas.append(norm)

    detalhes: dict[str, Any] = {
        "padrao": f"VIO_CNH_V{versao}",
        "versao_vio": versao,
        "template_id": template_id,
        "possui_foto_bpg": possui_foto_bpg,
        **campos,
    }
    if emitido_em := _formatar_timestamp(timestamp):
        detalhes["emitido_em"] = emitido_em

    res: dict[str, Any] = {"tipo_documento": "CNH", "cpf": cpf_fmt, "dados": detalhes}
    if datas:
        res["datas_encontradas"] = datas
    return res


def _montar_crlv(
    valores: list[str],
    *,
    versao: int,
    template_id: int,
    timestamp: int,
) -> dict[str, Any] | None:
    ordem = _CRLV_TEMPLATES.get(template_id)
    if ordem is None:
        return None

    campos: dict[str, Any] = {
        nome: valores[i] for i, nome in enumerate(ordem) if i < len(valores) and valores[i]
    }
    placa = str(campos.get("placa", "")).upper().strip()
    renavam = re.sub(r"\D", "", str(campos.get("renavam", "")))
    if not _PLACA_RE.match(placa) or not (9 <= len(renavam) <= 11):
        return None

    campos["placa"] = placa
    campos["renavam"] = renavam

    cpf_fmt: str | None = None
    cnpj_fmt: str | None = None
    doc = str(campos.get("cpf_cnpj", ""))
    if doc:
        if validar_cpf(doc):
            cpf_fmt = formatar_cpf(doc)
            campos["cpf_cnpj"] = cpf_fmt
        elif validar_cnpj(doc):
            cnpj_fmt = formatar_cnpj(doc)
            campos["cpf_cnpj"] = cnpj_fmt

    datas: list[str] = []
    for chave in ("data", "validade"):
        bruto = campos.get(chave)
        if isinstance(bruto, str) and bruto:
            norm = _normalizar_data(bruto)
            campos[chave] = norm
            datas.append(norm)

    detalhes: dict[str, Any] = {
        "padrao": f"VIO_CRLV_V{versao}",
        "versao_vio": versao,
        "template_id": template_id,
        **campos,
    }
    if emitido_em := _formatar_timestamp(timestamp):
        detalhes["emitido_em"] = emitido_em

    res: dict[str, Any] = {
        "tipo_documento": "CRLV",
        "placa": placa,
        "renavam": renavam,
        "dados": detalhes,
    }
    if cpf_fmt:
        res["cpf"] = cpf_fmt
    if cnpj_fmt:
        res["cnpj"] = cnpj_fmt
    if datas:
        res["datas_encontradas"] = datas
    return res


def parse_qrcode_cnh_v2(dados: bytes) -> dict[str, Any] | None:
    """Decodifica QR Code da CNH (padrão VIO v2) com validação estrita.

    Args:
        dados: Payload binário bruto lido do QR Code.

    Returns:
        Dicionário estruturado (``tipo_documento``, ``cpf``, ``dados`` e opcionalmente
        ``datas_encontradas``) ou ``None`` se o payload não for uma CNH VIO v2 válida.
    """
    envelope = _extrair_envelope_vio(dados)
    if envelope is None:
        return None

    timestamp, versao, payload = envelope
    if versao != 2 or len(payload) < 4:
        return None

    template_id = int.from_bytes(payload[0:2], "big")
    if template_id not in _CNH_TEMPLATES:
        return None

    tamanho_campos = int.from_bytes(payload[2:4], "big")
    fim_campos = 4 + tamanho_campos
    if tamanho_campos <= 0 or len(payload) < fim_campos:
        return None

    try:
        texto_campos = decodificar_6bit(payload[4:fim_campos]).strip()
    except ValueError:
        return None

    if "^" not in texto_campos:
        return None

    valores = [parte.strip() for parte in texto_campos.split("^")]
    return _montar_cnh(
        valores,
        versao=versao,
        template_id=template_id,
        timestamp=timestamp,
        possui_foto_bpg=len(payload) > fim_campos + _CNH_ASSINATURA_BYTES,
    )


def parse_qrcode_vio_multiblock(dados: bytes) -> dict[str, Any] | None:
    """Decodifica QR Code VIO multibloco (v4 7-bit e v5 6-bit) para CRLV-e e CNH.

    Args:
        dados: Payload binário bruto lido do QR Code.

    Returns:
        Dicionário estruturado de ``CRLV`` ou ``CNH`` ou ``None`` se inválido.
    """
    envelope = _extrair_envelope_vio(dados)
    if envelope is None:
        return None

    timestamp, versao, payload = envelope
    if versao not in (4, 5) or len(payload) < 8:
        return None

    template_id = int.from_bytes(payload[0:2], "big")
    if template_id not in _CRLV_TEMPLATES and template_id not in _CNH_TEMPLATES:
        return None

    len_assinatura = int.from_bytes(payload[2:4], "big")
    pos_len_foto = 4 + len_assinatura
    if len(payload) < pos_len_foto + 2:
        return None

    len_foto = int.from_bytes(payload[pos_len_foto : pos_len_foto + 2], "big")
    pos_len_campos = pos_len_foto + 2 + len_foto
    if len(payload) < pos_len_campos + 2:
        return None

    len_campos = int.from_bytes(payload[pos_len_campos : pos_len_campos + 2], "big")
    inicio_campos = pos_len_campos + 2
    fim_campos = inicio_campos + len_campos
    if len_campos <= 0 or len(payload) < fim_campos:
        return None

    bloco = payload[inicio_campos:fim_campos]
    try:
        texto_campos = (
            decodificar_7bit(bloco) if versao == 4 else decodificar_6bit(bloco)
        ).strip()
    except ValueError:
        return None

    if "^" not in texto_campos:
        return None

    valores = [parte.strip() for parte in texto_campos.split("^")]
    if template_id in _CRLV_TEMPLATES:
        return _montar_crlv(valores, versao=versao, template_id=template_id, timestamp=timestamp)
    return _montar_cnh(
        valores,
        versao=versao,
        template_id=template_id,
        timestamp=timestamp,
        possui_foto_bpg=len_foto > 0,
    )


def decodificar_qrcode_documento(dados: bytes) -> dict[str, Any] | None:
    """Decodifica bytes de QR Code VIO (CNH v2 ou CRLV-e/CNH v4-v5).

    Args:
        dados: Payload binário bruto lido do QR Code.

    Returns:
        Dicionário estruturado do documento decodificado ou ``None`` se não reconhecido.
    """
    if not dados:
        return None
    return parse_qrcode_cnh_v2(dados) or parse_qrcode_vio_multiblock(dados)
