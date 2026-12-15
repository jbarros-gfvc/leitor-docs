from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pymupdf
import zxingcpp

from leitor_docs import (
    ArquivoNaoEncontradoError,
    DocumentoInvalidoError,
    LeitorDocsError,
    carregar_imagem,
    classificar_documento,
    decodificar_qrcode_documento,
    extrair_campos_basicos,
    ler_qrcode,
    ler_qrcode_bytes,
    main,
    parse_qrcode_cnh_v2,
    parse_qrcode_vio_multiblock,
    processar_documento,
    validar_cnpj,
    validar_cpf,
)
from leitor_docs.parsers import codificar_6bit, codificar_7bit, decodificar_6bit, decodificar_7bit

_CPF_VALIDO = "52998224725"
_CPF_VALIDO_FMT = "529.982.247-25"
_CNPJ_VALIDO = "17928799000183"
_CNPJ_VALIDO_FMT = "17.928.799/0001-83"


def _criar_png_bytes(altura: int = 48, largura: int = 64) -> bytes:
    img = np.full((altura, largura, 3), 255, dtype=np.uint8)
    ok, encoded = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("Falha ao gerar PNG sintético")
    return encoded.tobytes()


def _criar_pdf_bytes(texto: str = "CRLV TESTE") -> bytes:
    doc = pymupdf.open()
    try:
        page = doc.new_page(width=200, height=100)
        page.insert_text((20, 50), texto)
        return doc.tobytes()
    finally:
        doc.close()


def _criar_payload_cnh_v2(
    *,
    versao: int = 2,
    template_id: int = 4,
    cpf: str = _CPF_VALIDO,
    nome: str = "FULANO DE TAL",
    incluir_foto: bool = True,
    header_binario: bool = False,
) -> bytes:
    base = [
        nome,
        "1234567 SSP SP",
        cpf,
        "15/05/1990",
        "PAI DE TAL",
        "MAE DE TAL",
        "",
        "",
        "AB",
        "01234567890",
        "20/08/2032",
        "10/01/2010",
        "EAR",
        "SAO PAULO",
        "SP",
        "20/08/2022",
        "987654321",
        "SP123456789",
    ]
    if template_id == 83:
        base.insert(1, "FULANO CIVIL")

    packed = codificar_6bit("^".join(base))
    timestamp = 0x65000000
    header = (
        timestamp.to_bytes(4, "big") + bytes([versao])
        if header_binario
        else f"{timestamp:08x}{versao:02x}".encode("ascii")
    )
    assinatura = b"\xaa" * 256
    foto = b"\xfb\x01\x02\x03" if incluir_foto else b""
    payload = (
        template_id.to_bytes(2, "big")
        + len(packed).to_bytes(2, "big")
        + packed
        + assinatura
        + foto
    )
    return header + payload


def _criar_payload_crlv_v4(
    *,
    versao: int = 4,
    template_id: int = 70,
    placa: str = "DBL7842",
    renavam: str = "00537022074",
    doc_proprietario: str = _CNPJ_VALIDO,
) -> bytes:
    campos = [
        "85708860294",
        "",
        "SP",
        renavam,
        "",
        "2025",
        "EMPRESA TRANSPORTES ME",
        doc_proprietario,
        placa,
        "9BM958443DB906341",
        "TRACAO",
        "CAMINHAO TRATOR",
        "CABINE ESTENDIDA",
        "DIESEL",
        "2013",
        "2013",
        "M.BENZ/AXOR 2544 S",
        "2",
        "440",
        "",
        "ALUGUEL",
        "CINZA",
        "457910U0982142",
        "0.0",
        "29.0",
        "80.0",
        "4",
        "TUPI PAULISTA",
        "26/09/2025",
        "ALTERAÇÃO DOC. EIXOS",
    ]
    bloco = (
        codificar_7bit("^".join(campos))
        if versao == 4
        else codificar_6bit("^".join(campos).replace("Ç", "C").replace("Ã", "A"))
    )
    assinatura = b"\x30" * 70
    header = (0x68DA775C).to_bytes(4, "big") + bytes([versao])
    payload = (
        template_id.to_bytes(2, "big")
        + len(assinatura).to_bytes(2, "big")
        + assinatura
        + (0).to_bytes(2, "big")
        + len(bloco).to_bytes(2, "big")
        + bloco
    )
    return header + payload


def _qrcode_para_png_bytes(payload: bytes | str) -> bytes:
    bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode)
    img = np.array(bc.to_image(scale=4))
    ok, encoded = cv2.imencode(".png", img)
    if not ok:
        raise RuntimeError("Falha ao gerar PNG do QR Code")
    return encoded.tobytes()


class _FakeOCRResult:
    def __init__(self, txts: tuple[str, ...]) -> None:
        self.txts = txts


class _FakeOCRCRLV:
    def __call__(self, _img: object) -> _FakeOCRResult:
        return _FakeOCRResult(
            (
                "DETRAN- SP",
                "CERTIFICADO DE REGISTRO E LICENCIAMENTO DE VEÍCULO - DIGITAL",
                "CÓDIGO RENAVAM 12345678901",
                "PLACA ABC1D23 EXERCÍCIO 2025",
                "CPF 123.456.789-00",
            )
        )


class _OCRProibido:
    def __call__(self, _img: object) -> _FakeOCRResult:
        raise AssertionError("OCR não deveria ser executado quando o QR Code foi decodificado")


class ClassificacaoDicionarioTests(unittest.TestCase):
    def test_classifica_cnh_real(self) -> None:
        texto = (
            "REPÚBLICA FEDERATIVA DO BRASIL\n"
            "CARTEIRA NACIONAL DE HABILITAÇÃO\n"
            "NOME FULANO DE TAL\n"
            "DOC. IDENTIDADE 1234567\n"
            "CPF 529.982.247-25\n"
            "FILIAÇÃO PAI E MÃE\n"
            "VALIDADE 20/08/2032\n"
        )
        self.assertEqual(classificar_documento(texto), "CNH")

    def test_classifica_crlv_real(self) -> None:
        texto = (
            "DETRAN- SP\n"
            "CERTIFICADO DE REGISTRO E LICENCIAMENTO DE VEÍCULO - DIGITAL\n"
            "CÓDIGO RENAVAM 00537022074\n"
            "PLACA DBL7842 EXERCÍCIO 2025\n"
            "ANO FABRICAÇÃO 2013 ANO MODELO 2013\n"
            "NÚMERO DO CRV\n"
        )
        self.assertEqual(classificar_documento(texto), "CRLV")

    def test_classifica_foto_aproximada_com_1_exclusiva_e_3_comuns(self) -> None:
        # 1 exclusiva (PLACA) + 3 comuns (CODIGO, NUMERO, VEICULO) = 4 termos -> CRLV
        self.assertEqual(classificar_documento("CODIGO NUMERO VEICULO PLACA AHU1003"), "CRLV")
        # 1 exclusiva (HABILITACAO) + 3 comuns (NOME, CPF, VALIDADE) = 4 termos -> CNH
        self.assertEqual(
            classificar_documento("HABILITACAO NOME FULANO CPF VALIDADE"), "CNH"
        )

    def test_rejeita_anotacoes_manuscritas_com_menos_de_4_termos(self) -> None:
        self.assertEqual(classificar_documento("Placa DBL7842 Renavam 00537022074"), "DESCONHECIDO")
        self.assertEqual(
            classificar_documento("CNH 01234567890 CPF 529.982.247-25"), "DESCONHECIDO"
        )
        self.assertEqual(classificar_documento("CRLV Placa ABC1D23"), "DESCONHECIDO")

    def test_rejeita_outros_documentos_sem_chave_exclusiva(self) -> None:
        # CIN / RG antigo: vários termos comuns (>=4), mas 0 chaves exclusivas de CNH/CRLV
        rg_ou_cin = (
            "REPÚBLICA FEDERATIVA DO BRASIL\n"
            "CARTEIRA DE IDENTIDADE NACIONAL\n"
            "NOME FULANO DE TAL\n"
            "CPF 529.982.247-25\n"
            "NASCIMENTO 01/02/1990\n"
            "REGISTRO LOCAL DATA EMISSÃO\n"
        )
        self.assertEqual(classificar_documento(rg_ou_cin), "DESCONHECIDO")

    def test_evita_falso_positivo_de_substring(self) -> None:
        # ACCOUNT contém ACC, CURVA contém CRV, CORREIO contém COR
        texto = "ACCOUNT CURVA CORREIO REGISTRO NOME CPF DATA LOCAL"
        self.assertEqual(classificar_documento(texto), "DESCONHECIDO")


class ExtracaoCamposTests(unittest.TestCase):
    def test_extrai_cpf_cnpj_datas_placa_renavam(self) -> None:
        texto = "CRLV PLACA abc1d23 RENAVAM 00123456789 CNPJ 17.928.799/0001-83 DATA 26/09/2025"
        dados = extrair_campos_basicos(texto, "CRLV")
        self.assertEqual(dados["placa"], "ABC1D23")
        self.assertEqual(dados["renavam"], "00123456789")
        self.assertEqual(dados["cnpj"], "17.928.799/0001-83")
        self.assertEqual(dados["datas_encontradas"], ["26/09/2025"])

        texto_antiga = "CODIGO RENAVAM\n00991807960\nPLACA\nAHU1003\nANO FABRICAÇÃO\n2008"
        dados_antiga = extrair_campos_basicos(texto_antiga, "CRLV")
        self.assertEqual(dados_antiga["placa"], "AHU1003")
        self.assertEqual(dados_antiga["renavam"], "00991807960")

        # Confusão OCR na placa Mercosul: QAVOD50 -> QAV0D50 (O -> 0 na pos 3)
        texto_confusao = "CODIGO RENAVAM\n01226721521\nPLACA\nEXERCICIO\nQAVOD50\n2026"
        dados_confusao = extrair_campos_basicos(texto_confusao, "CRLV")
        self.assertEqual(dados_confusao["placa"], "QAV0D50")

        # Confusão OCR A <-> 4 e 7 <-> T
        dados_a4_t7 = extrair_campos_basicos("PLACA 7BCAD27", "CRLV")
        self.assertEqual(dados_a4_t7["placa"], "TBC4D27")
        dados_t7 = extrair_campos_basicos("PLACA ABC1D2T", "CRLV")
        self.assertEqual(dados_t7["placa"], "ABC1D27")

        # Não deve transformar palavra comum de 7 letras (sem dígitos) em placa
        dados_palavra = extrair_campos_basicos("PLACA VALIDOS SOLIDOS", "CRLV")
        self.assertNotIn("placa", dados_palavra)

        texto_cnh = "CNH CPF 123.456.789-00 NASC 01/02/1990 VAL 10/11/2030"
        dados_cnh = extrair_campos_basicos(texto_cnh, "CNH")
        self.assertEqual(dados_cnh["cpf"], "123.456.789-00")
        self.assertEqual(dados_cnh["datas_encontradas"], ["01/02/1990", "10/11/2030"])


class CarregamentoDiscoEMemoriaTests(unittest.TestCase):
    def test_carregar_imagem_png_unicode_e_memoria(self) -> None:
        png_bytes = _criar_png_bytes(50, 70)
        for entrada in (
            png_bytes,
            bytearray(png_bytes),
            memoryview(png_bytes),
            io.BytesIO(png_bytes),
        ):
            self.assertEqual(carregar_imagem(entrada).shape, (50, 70, 3))

        with tempfile.TemporaryDirectory() as tmpdir:
            caminho = Path(tmpdir) / "ação_joão.png"
            caminho.write_bytes(png_bytes)
            self.assertEqual(carregar_imagem(caminho).shape, (50, 70, 3))

    def test_carregar_pdf_e_excecoes(self) -> None:
        pdf_bytes = _criar_pdf_bytes()
        img_bytes = carregar_imagem(pdf_bytes, pagina=0, dpi=72)
        self.assertEqual(img_bytes.shape[2], 3)
        self.assertEqual(carregar_imagem(io.BytesIO(pdf_bytes), dpi=72).shape, img_bytes.shape)

        with self.assertRaises(DocumentoInvalidoError):
            carregar_imagem(pdf_bytes, pagina=2)

        with self.assertRaises(ArquivoNaoEncontradoError) as ctx_fnf:
            carregar_imagem("nao_existe_12345.png")
        self.assertIsInstance(ctx_fnf.exception, LeitorDocsError)
        self.assertIsInstance(ctx_fnf.exception, FileNotFoundError)

        for invalido in (b"", b"lixo", b"%PDF-1.7-corrompido"):
            with self.assertRaises(DocumentoInvalidoError):
                carregar_imagem(invalido)


class QRCodeParsersEPipelineTests(unittest.TestCase):
    def test_validar_cpf_cnpj_e_codecs(self) -> None:
        self.assertTrue(validar_cpf(_CPF_VALIDO))
        self.assertFalse(validar_cpf("111.111.111-11"))
        self.assertTrue(validar_cnpj(_CNPJ_VALIDO))
        self.assertFalse(validar_cnpj("00.000.000/0000-00"))

        amostra6 = "FULANO DE TAL^52998224725^AB^15/05/1990"
        self.assertEqual(decodificar_6bit(codificar_6bit(amostra6)).rstrip(), amostra6)
        amostra7 = "ALTERAÇÃO DOC. EIXOS^São Paulo^26/09/2025"
        self.assertEqual(decodificar_7bit(codificar_7bit(amostra7)).rstrip(), amostra7)

    def test_crlv_vio_v4_pula_ocr_e_suporta_payload_e_tempo(self) -> None:
        png_bytes = _qrcode_para_png_bytes(_criar_payload_crlv_v4())

        res = processar_documento(png_bytes, motor_ocr=_OCRProibido())
        self.assertEqual(
            res,
            {
                "tipo_documento": "CRLV",
                "placa": "DBL7842",
                "renavam": "00537022074",
                "origem_extracao": "qrcode",
            },
        )

        res_full = processar_documento(
            png_bytes,
            motor_ocr=_OCRProibido(),
            incluir_payload=True,
            incluir_tempo=True,
            incluir_classificacao=True,
        )
        self.assertIsInstance(res_full["tempo_processamento_ms"], float)
        self.assertEqual(res_full["classificacao"]["origem"], "qrcode")
        self.assertEqual(res_full["classificacao"]["template_id"], 70)
        self.assertEqual(res_full["payload"]["cnpj"], _CNPJ_VALIDO_FMT)
        self.assertEqual(res_full["payload"]["dados_qrcode"]["chassi"], "9BM958443DB906341")

        # CPF no CRLV + placa inválida rejeitada
        parsed_cpf = parse_qrcode_vio_multiblock(
            _criar_payload_crlv_v4(doc_proprietario=_CPF_VALIDO)
        )
        self.assertIsNotNone(parsed_cpf)
        assert parsed_cpf is not None
        self.assertEqual(parsed_cpf["cpf"], _CPF_VALIDO_FMT)
        self.assertIsNone(parse_qrcode_vio_multiblock(_criar_payload_crlv_v4(placa="INVALIDA")))

    def test_cnh_vio_v2_pula_ocr_e_template_83(self) -> None:
        png_bytes = _qrcode_para_png_bytes(_criar_payload_cnh_v2(template_id=4))
        res = processar_documento(png_bytes, motor_ocr=_OCRProibido(), incluir_payload=True)
        self.assertEqual(res["tipo_documento"], "CNH")
        self.assertEqual(res["origem_extracao"], "qrcode")
        self.assertIsNone(res["placa"])
        self.assertIsNone(res["renavam"])
        self.assertEqual(res["payload"]["cpf"], _CPF_VALIDO_FMT)
        self.assertEqual(res["payload"]["dados_qrcode"]["nome"], "FULANO DE TAL")

        parsed_83 = parse_qrcode_cnh_v2(
            _criar_payload_cnh_v2(template_id=83, header_binario=True, incluir_foto=False)
        )
        self.assertIsNotNone(parsed_83)
        assert parsed_83 is not None
        self.assertEqual(parsed_83["dados"]["nome_civil"], "FULANO CIVIL")

    def test_blindagem_e_fallback_ocr(self) -> None:
        # QR binário genérico -> preserva bytes e cai no OCR
        payload = b"\x00\x01\x02\xffTESTE"
        bc = zxingcpp.create_barcode(payload, zxingcpp.BarcodeFormat.QRCode)
        img = np.array(bc.to_image(scale=4))
        self.assertEqual(ler_qrcode_bytes(img), [payload])
        self.assertEqual(base64.b64decode(ler_qrcode(img)[0]["base64"]), payload)

        # CNH v3 ou CPF inválido -> rejeita parser e cai no OCR
        self.assertIsNone(decodificar_qrcode_documento(_criar_payload_cnh_v2(versao=3)))
        cnh_ruim = _criar_payload_cnh_v2(cpf="11111111111")
        self.assertIsNone(parse_qrcode_cnh_v2(cnh_ruim))

        res = processar_documento(
            _qrcode_para_png_bytes(cnh_ruim), motor_ocr=_FakeOCRCRLV(), incluir_payload=True
        )
        self.assertEqual(res["origem_extracao"], "ocr")
        self.assertEqual(res["tipo_documento"], "CRLV")
        self.assertEqual(res["placa"], "ABC1D23")
        self.assertNotIn("dados_qrcode", res["payload"])

    def test_cli_padrao_payload_time_e_classification(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            caminho_qr = Path(tmpdir) / "crlv_qr.png"
            caminho_qr.write_bytes(_qrcode_para_png_bytes(_criar_payload_crlv_v4()))

            stdout_enxuto = io.StringIO()
            with (
                patch("leitor_docs.core.obter_motor_ocr", side_effect=AssertionError("sem OCR")),
                redirect_stdout(stdout_enxuto),
            ):
                code = main([str(caminho_qr)])
            self.assertEqual(code, 0)
            self.assertEqual(
                json.loads(stdout_enxuto.getvalue()),
                {
                    "tipo_documento": "CRLV",
                    "placa": "DBL7842",
                    "renavam": "00537022074",
                    "origem_extracao": "qrcode",
                },
            )

            # Imagem sem QR -> cai no OCR e retorna classificacao + payload + tempo
            caminho_ocr = Path(tmpdir) / "crlv_ocr.png"
            caminho_ocr.write_bytes(_criar_png_bytes())
            stdout_ocr = io.StringIO()
            with (
                patch("leitor_docs.core.obter_motor_ocr", return_value=_FakeOCRCRLV()),
                redirect_stdout(stdout_ocr),
            ):
                code_ocr = main([str(caminho_ocr), "--payload", "--time", "--classification"])
            self.assertEqual(code_ocr, 0)
            data = json.loads(stdout_ocr.getvalue())
            self.assertEqual(data["origem_extracao"], "ocr")
            self.assertIsInstance(data["tempo_processamento_ms"], float)
            self.assertIn("RENAVAM", data["classificacao"]["CRLV"]["exclusivas"])
            self.assertGreaterEqual(data["classificacao"]["CRLV"]["total"], 4)
            self.assertIn("payload", data)

        stderr_buf = io.StringIO()
        with redirect_stderr(stderr_buf):
            self.assertEqual(main(["nao_existe.pdf"]), 1)
        self.assertIn("Erro:", stderr_buf.getvalue())


if __name__ == "__main__":
    unittest.main()
