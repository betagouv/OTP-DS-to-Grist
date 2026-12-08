from datetime import datetime, timezone

from utils.formatter import (
    format_json_value,
    format_numbers,
    to_local_iso,
    unwrap_json_list,
)


def test_liste_json_simple():
    assert (
        unwrap_json_list('["Axe 1 : Transitions climatiques"]')
        == "Axe 1 : Transitions climatiques"
    )


def test_liste_json_multiple():
    assert unwrap_json_list('["Axe 1", "Axe 2"]') == "Axe 1, Axe 2"


def test_string_normale():
    assert unwrap_json_list("65 - Haute-Pyrénées") == "65 - Haute-Pyrénées"


def test_string_vide():
    assert unwrap_json_list("") == ""


def test_json_invalide():
    assert unwrap_json_list("[pas du json]") == "[pas du json]"


def test_liste_vide():
    assert unwrap_json_list("[]") == ""


def test_liste_nombres():
    assert unwrap_json_list("[1, 2, 3]") == "1, 2, 3"


def test_liste_types_mixtes():
    assert unwrap_json_list('[1, "a"]') == "1, a"


def test_none_en_entree():
    assert unwrap_json_list(None) is None


def test_valeur_par_defaut_none():
    champ = {}
    raw = champ.get("stringValue") or champ.get("value")
    result = unwrap_json_list(raw)
    assert result is None


def test_to_local_iso_aware_utc():
    value = datetime(2026, 9, 3, 9, 50, tzinfo=timezone.utc)
    assert to_local_iso(value) == "2026-09-03T11:50:00"


def test_to_local_iso_none():
    assert to_local_iso(None) is None


def test_format_json_value_none():
    assert format_json_value(None) is None


def test_format_json_value_simple():
    assert format_json_value("abc") == '"abc"'


def test_format_json_value_dict():
    assert format_json_value({"a": 1}) == '{"a": 1}'


def test_format_json_value_tronque():
    result = format_json_value("abcdefghijklmnopqrstuvwxyz", max_length=10)
    assert result == '"abcdefghi' + "..."


class TestFormatNumbers:
    """Tests unitaires pour format_numbers"""

    def test_empty(self):
        assert format_numbers(set()) == ""

    def test_sorted_numerically(self):
        """Tri numérique, pas lexicographique : 9 avant 10 avant 100"""
        assert format_numbers({"100", "10", "9"}) == "9, 10, 100"

    def test_at_limit_not_truncated(self):
        numbers = {str(i) for i in range(1, 4)}
        assert format_numbers(numbers, limit=3) == "1, 2, 3"

    def test_above_limit_truncated_with_remaining_count(self):
        numbers = {str(i) for i in range(1, 6)}
        assert format_numbers(numbers, limit=3) == "1, 2, 3, … (+2)"

    def test_default_limit_is_20(self):
        numbers = {str(i) for i in range(1, 26)}
        assert format_numbers(numbers).endswith("19, 20, … (+5)")
