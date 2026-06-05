"""
Testes de lógica pura (sem dependências externas nem dados de cliente).

Nota (showcase): a suíte completa do projeto (renderer de dashboard, snapshots,
integração com a API) usa fixtures sintéticas e será portada para este showcase.
Aqui ficam testes que rodam só com a biblioteca padrão.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from google_ads_core.excel_loader import _parse_keywords  # noqa: E402


def test_parse_keywords_multiline():
    assert _parse_keywords("brandx\nbrandx loja\nbrandy") == ["brandx", "brandx loja", "brandy"]


def test_parse_keywords_lowercases_and_strips():
    assert _parse_keywords("  BrandX  \n  BRANDY ") == ["brandx", "brandy"]


def test_parse_keywords_ignores_blank_lines():
    assert _parse_keywords("brandx\n\n   \nbrandy") == ["brandx", "brandy"]


def test_parse_keywords_empty_input():
    assert _parse_keywords("") == []
    assert _parse_keywords(None) == []
