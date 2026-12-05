"""Reading a workload: stated values must be quoted, guesses are labelled, confidence is code's call."""
from types import SimpleNamespace as NS

from napkin import extract

HERO = "40M support tickets, 1536-dim embeddings, split across 3000 customer namespaces, 2000 queries per second, rewritten monthly"


def test_parser_reads_the_four_numbers_that_drive_the_bill():
    a = extract.parse(HERO)
    assert (a["docs"]["value"], a["dims"]["value"], a["namespaces"]["value"], a["qps"]["value"]) == (40e6, 1536, 3000, 2000)
    assert all(v["quote"] in HERO for v in a.values())


def test_rates_are_converted_to_per_second():
    assert extract.parse("300 searches per minute")["qps"]["value"] == 5


def test_dimension_count_is_not_read_as_a_document_count():
    a = extract.parse("We index 30M clinical notes with 768-dim embeddings")
    assert a["docs"]["value"] == 30e6 and a["dims"]["value"] == 768


def test_checker_rejects_a_quote_that_is_not_in_the_text():
    bad = {"docs": {"value": 90e6, "source": "stated", "quote": "90M tickets"}}
    assert extract.check(bad, HERO)


def test_checker_rejects_a_value_its_quote_does_not_say():
    bad = {"docs": {"value": 90e6, "source": "stated", "quote": "40M support tickets"}}
    assert "not what the quote says" in extract.check(bad, HERO)[0]


def test_vague_text_is_low_confidence():
    r = extract.extract("We have a lot of documents and growing fast.", use_claude=False)
    assert r["confidence"]["level"] == "low"


class Fake:
    def __init__(self, payload=None, error=None):
        self.payload, self.error = payload, error
        self.messages = NS(create=self.create)

    def create(self, **kw):
        if self.error:
            raise self.error
        return NS(content=[NS(type="tool_use", id="t", name="submit_workload", input=self.payload)])


def test_claude_value_with_a_made_up_quote_is_dropped_before_pricing():
    payload = {"docs": {"value": 40e6, "source": "stated", "quote": "40M support tickets"},
               "dims": {"value": 1536, "source": "stated", "quote": "1536-dim"},
               "namespaces": {"value": 50, "source": "stated", "quote": "50 namespaces"},
               "qps": {"value": 2000, "source": "stated", "quote": "2000 queries per second"}}
    r = extract.extract(HERO, use_claude=True, client=Fake(payload))
    assert r["source"] == "claude" and r["rejected"]
    assert r["assumptions"]["namespaces"]["source"] == "default"


def test_api_error_falls_back_to_the_parser_with_the_reason():
    class BadRequestError(Exception):
        body = {"error": {"message": "Your credit balance is too low."}}
    r = extract.extract(HERO, use_claude=True, client=Fake(error=BadRequestError()))
    assert r["source"] == "parser" and "credit balance" in r["errors"][0]
