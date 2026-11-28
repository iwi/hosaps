import httpx
import pytest

from app.metadata.providers.base import ProviderError
from app.metadata.providers.wikidata import USER_AGENT, WikidataClient, parse_entity


def item(qid):
    return {"snaktype": "value", "datatype": "wikibase-item",
            "datavalue": {"type": "wikibase-entityid", "value": {"id": qid}}}


def claim(snak, rank="normal", qualifiers=None, references=None):
    return {"mainsnak": snak, "rank": rank, "qualifiers": qualifiers or {}, "references": references or []}


def money(amount, unit="Q4917"):
    return {"snaktype": "value", "datatype": "quantity",
            "datavalue": {"type": "quantity", "value": {"amount": amount, "unit": f"http://www.wikidata.org/entity/{unit}"}}}


REAL_REF = [{"snaks": {"P248": [item("Q1")]}}]
WEAK_REF = [{"snaks": {"P143": [item("Q328")]}}]

ENTITY = {"claims": {
    "P2061": [claim(item("Q21037379"))],
    "P462": [claim(item("Q838368"), references=WEAK_REF), claim(item("Q22006653"), rank="deprecated")],
    "P166": [claim(item("Q102427"), references=REAL_REF, qualifiers={
        "P585": [{"snaktype": "value", "datavalue": {"value": {"time": "+1973-03-27T00:00:00Z"}}}]})],
    "P2142": [claim(money("+268500000"), rank="preferred", qualifiers={"P3005": [item("Q13780930")]}),
              claim(money("+1")), claim(money("+2"), rank="deprecated")],
    "P915": [claim(item("Q_NO_LABEL"))],
}}
LABELS = {"Q21037379": "1.85:1", "Q838368": "black-and-white", "Q22006653": "color",
          "Q102427": "Academy Award for Best Picture", "Q4917": "United States dollar", "Q13780930": "worldwide"}


def test_parse_entity():
    facts = {f.fact_type: f for f in parse_entity("Q47703", ENTITY, LABELS)}
    assert set(facts) == {"aspect_ratio", "color", "award", "box_office"}  # unlabelled location skipped
    assert facts["aspect_ratio"].value_text == "1.85:1" and facts["aspect_ratio"].entity_id == "Q21037379"
    assert facts["color"].value_text == "black-and-white"  # deprecated "color" ignored
    assert facts["color"].confidence == 0.7  # "imported from Wikipedia" isn't a real reference
    assert facts["award"].qualifiers == {"year": 1973} and facts["award"].confidence == 0.85
    box = facts["box_office"]  # only the preferred figure survives
    assert (box.value_text, box.value_num) == ("$268,500,000", 268500000.0)
    assert box.qualifiers == {"place": "worldwide", "currency": "United States dollar"}
    assert box.source_url == "https://www.wikidata.org/wiki/Q47703#P2142"


def make(handler):
    return WikidataClient(transport=httpx.MockTransport(handler), min_interval=0)


def test_facts_fetches_claims_then_labels():
    calls = []
    def handler(req: httpx.Request):
        assert req.headers["User-Agent"] == USER_AGENT and req.url.params["maxlag"] == "5"
        calls.append(req.url.params["props"])
        if req.url.params["props"] == "claims":
            return httpx.Response(200, json={"entities": {"Q47703": ENTITY, "Q404": {"missing": ""}}})
        ids = req.url.params["ids"].split("|")
        return httpx.Response(200, json={"entities": {
            q: {"labels": {"en": {"value": LABELS[q]}}} for q in ids if q in LABELS}})
    result = make(handler).facts(["Q47703", "Q404"])
    assert calls == ["claims", "labels"]
    assert len(result["Q47703"]) == 4 and result["Q404"] == []


def test_find_by_imdb():
    def handler(req):
        assert req.url.params["srsearch"] == "haswbstatement:P345=tt0079944"
        return httpx.Response(200, json={"query": {"search": [{"title": "Q200437"}]}})
    assert make(handler).find_by_imdb("tt0079944") == "Q200437"
    two = make(lambda req: httpx.Response(200, json={"query": {"search": [{"title": "Q1"}, {"title": "Q2"}]}}))
    assert two.find_by_imdb("tt1") is None  # ambiguous: don't guess


def test_maxlag_is_retried(monkeypatch):
    monkeypatch.setattr("app.metadata.providers.wikidata.time.sleep", lambda s: None)
    attempts = {"n": 0}
    def handler(req):
        attempts["n"] += 1
        if attempts["n"] == 1:
            return httpx.Response(200, json={"error": {"code": "maxlag"}}, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"query": {"search": []}})
    assert make(handler).find_by_imdb("tt1") is None and attempts["n"] == 2


def test_api_error_raises():
    with pytest.raises(ProviderError, match="bad"):
        make(lambda req: httpx.Response(200, json={"error": {"code": "x", "info": "bad"}})).find_by_imdb("tt1")
