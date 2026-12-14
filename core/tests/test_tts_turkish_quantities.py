"""Notation-to-speech regressions without rewriting text responses."""
from aura_core.tts.turkish_numbers import speak_turkish_quantities as say


def test_spoken_turkish_lira_and_percent():
    sentence = "İndirim %12,5; toplam ₺1.250,50. Fark 0,07 TL; önceki indirim -25%."
    assert say(sentence) == (
        "İndirim yüzde on iki virgül beş; toplam bin iki yüz elli lira elli kuruş. "
        "Fark sıfır lira yedi kuruş; önceki indirim yüzde eksi yirmi beş."
    )
    assert say("₺-2,5 ve 1.000,00 TL.") == "eksi iki lira elli kuruş ve bin lira."
    assert say("%1.000.000.001") == "yüzde bir milyar bir"


def test_decimal_fraction_and_spacing():
    assert say("Ölçü 32,05; sonra 0,000 ve 3,50.") == (
        "Ölçü otuz iki virgül sıfır beş; sonra sıfır virgül sıfır sıfır sıfır ve üç virgül elli."
    )
    assert say("– Ölçüm −1.234,567; oran 15 %.") == (
        "– Ölçüm eksi bin iki yüz otuz dört virgül beş yüz altmış yedi; oran yüzde on beş."
    )


def test_unrecognized_or_risky_notation_stays_intact():
    for value in (
        "ID_A12,5", "1,2,3", "v1.2.3", "025%", "1000.000 TL", "1,234.56 USD",
        "18,125 TL", "08:12,5", "1.2.3:12,5", "₺1,1234567", "$5,50", "0,01 €",
        "+18,25%", "12,5/18", "%1234567890123", "12,1234567", "2026-02-14",
        "1,234 USD", "CHF 1,234", "total 1,234 eur.", "USD  0,024", "¥ 1,234", "1,234 TRY",
    ):
        assert say(value) == value


def test_ordinary_turkish_and_presentation_stays_unchanged():
    sentence = "Sayı 19, seçim 3. sürüm, İstanbul kahve ve çay."
    assert say(sentence) == sentence
    assert say("%1.234.567.890,567890 " * 1000) == "%1.234.567.890,567890 " * 1000
