import pytest

from readout import render
from readout.schema import Edition
from readout.speech import check_spoken, sentences, spoken


@pytest.mark.parametrize("text, said", [
    ("23 shells", "twenty three shells"),
    ("In 2017, a team", "In twenty seventeen, a team"),
    ("by 2005.", "by two thousand five."),
    ("2048 tokens", "two thousand forty eight tokens"),
    ("1,250 GPUs", "one thousand two hundred fifty G P Us"),
    ("the 21st day", "the twenty first day"),
    ("10% off", "ten percent off"),
    ("$4.59", "four dollars and fifty nine cents"),
    ("₹500", "five hundred rupees"),
    ("3.5 km", "three point five kilometres"),
    ("at 3:05", "at three oh five"),
    ("150-200 words", "one hundred fifty to two hundred words"),
    ("a KV cache", "a K V cache"),
    ("RAG and JSON", "rag and jason"),
])
def test_spoken(text, said):
    assert spoken(text) == said
    check_spoken(spoken(text))


def test_check_spoken_rejects_digits_and_symbols():
    for bad in ["twenty 3", "ten %", "#tag", "a/b"]:
        with pytest.raises(ValueError):
            check_spoken(bad)


def test_sentences():
    assert sentences("Hi there. I am Inky! “Yes?” she said. ok") == ["Hi there.", "I am Inky!", "“Yes?”", "she said.", "ok"]


def _raw():
    return render.load_edition(render.CONTENT_DIR / "2026-12-16.json").model_dump(mode="json")


def test_read_aloud_speak_is_separate_from_text():
    ra = render.load_edition(render.CONTENT_DIR / "2026-12-16.json").read_aloud
    assert "60 seconds" in ra.text and "500 million" in ra.text
    assert "sixty seconds" in ra.speak and "five hundred million" in ra.speak
    assert len(sentences(ra.text)) == len(sentences(ra.speak))


def test_speak_derived_when_missing():
    raw = _raw()
    raw["read_aloud"].pop("speak")
    assert "sixty seconds" in Edition.model_validate(raw).read_aloud.speak


def test_speak_with_digits_or_wrong_sentences_rejected():
    raw = _raw()
    raw["read_aloud"]["speak"] = raw["read_aloud"]["speak"].replace("sixty", "60")
    with pytest.raises(ValueError, match="spell out"):
        Edition.model_validate(raw)
    raw = _raw()
    raw["read_aloud"]["speak"] = raw["read_aloud"]["speak"].replace("Inky did not.", "Inky did not,")
    with pytest.raises(ValueError, match="same sentences"):
        Edition.model_validate(raw)
