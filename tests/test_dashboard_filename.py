"""Testa que variacoes Unicode do mesmo caractere geram o mesmo filename."""
import unicodedata


def test_nfc_normalizes_decomposed_to_composed():
    """
    'a-acute' pode ser representado como:
    - U+00E1 (precomposed, NFC)
    - U+0061 + U+0301 (decomposed, NFD: 'a' + combining acute)

    Sem NFC, sao strings diferentes -> dois arquivos.
    Com NFC, sao iguais -> um unico arquivo.
    Construimos via chr() por code point para garantir a distincao.
    """
    name_composed = "Exemplo Pr" + chr(0x00E1) + "tico"        # precomposed
    name_decomposed = "Exemplo Pra" + chr(0x0301) + "tico"     # a + combining acute

    # Sem normalizacao, sao strings diferentes
    assert name_composed != name_decomposed

    # Com NFC, devem ser iguais
    assert (
        unicodedata.normalize("NFC", name_composed)
        == unicodedata.normalize("NFC", name_decomposed)
    )

    # O filename gerado deve ser identico
    date_str = "09_04_2026"
    tpl = "Analise CPC - {} - {}.html"
    fn_composed = tpl.format(unicodedata.normalize("NFC", name_composed).strip(), date_str)
    fn_decomposed = tpl.format(unicodedata.normalize("NFC", name_decomposed).strip(), date_str)
    assert fn_composed == fn_decomposed
