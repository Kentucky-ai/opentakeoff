"""What an AI page read costs is quoted from the reading model's own listed prices (live test 2026-12-14: "Read 1 page" said only
"billed per use" and the Documents card "est. $0.00"). No listed price: it says the price is not known, never a made-up $0.
Fictional model ids and prices; the model list is a stub."""
import pytest

import claude
import document_reading
import kentucky_link
import llm
from agent_runtime import provider_settings
from modules.estimator_guide import pipeline
from test_selected_document_reading import project  # noqa: F401
from test_agent_runs import files  # noqa: F401

ROWS = [{"id": "fictional-vision-reader", "kind": "llm", "capabilities": {"vision": True},
         "pricing": {"input_per_mtok_usd": "1.00", "output_per_mtok_usd": "5.00"}},
        {"id": "fictional-text-chat", "kind": "llm", "capabilities": {"vision": False}},
        {"id": "plan-indexer", "kind": "extension"}]


@pytest.fixture
def models(monkeypatch):
    monkeypatch.setattr(kentucky_link, "rows", lambda: ROWS)
    monkeypatch.setattr(claude, "hosted_enabled", lambda: True)
    monkeypatch.setattr(claude, "extract_model", lambda: "fictional-vision-reader")
    monkeypatch.setattr(provider_settings, "selection", lambda: {"provider": "kentucky", "model": "fictional-text-chat"})


def test_the_reading_model_is_the_extract_model_the_company_has_else_its_chosen_one(models, monkeypatch):
    got = llm.drawing_reader()
    assert got == {"model": "fictional-vision-reader", "vision": True,
                   "pricing": {"input_per_mtok_usd": "1.00", "output_per_mtok_usd": "5.00"}}
    monkeypatch.setattr(claude, "extract_model", lambda: "not-in-my-models")
    assert llm.drawing_reader() == {"model": "fictional-text-chat", "vision": False, "pricing": None}


def test_a_page_read_is_priced_at_the_reading_models_rates(models):
    one = pipeline.read_price(1)
    expect = ((document_reading.PAGE_TOKEN_ALLOWANCE + document_reading.PROMPT_TOKEN_ALLOWANCE) * 1.00
              + pipeline.READ_OUTPUT_TOKENS_PER_PAGE * 5.00) / 1e6
    assert one["known"] is True and one["model"] == "fictional-vision-reader" and one["usd"] == pytest.approx(round(expect, 4))
    assert one["usd"] > 0.01, "a page on a listed model is cents, not the internal $0.0005 guess"
    eight = pipeline.read_price(8)                                       # two batches of four: two prompts
    assert eight["usd"] == pytest.approx(round((8 * document_reading.PAGE_TOKEN_ALLOWANCE + 2 * document_reading.PROMPT_TOKEN_ALLOWANCE)
                                               * 1e-6 + 8 * pipeline.READ_OUTPUT_TOKENS_PER_PAGE * 5e-6, 4))


def test_no_listed_price_is_said_as_unknown_never_zero(models, monkeypatch):
    monkeypatch.setattr(claude, "extract_model", lambda: "not-in-my-models")
    assert pipeline.read_price(3) == {"known": False, "model": "fictional-text-chat"}


def test_the_estimate_carries_the_quote_for_the_picked_pages(models, project):  # noqa: F811
    est = pipeline.estimate_parse(project, sheets=["plans.pdf#2"])
    assert est["pages"] == 1 and est["price"]["known"] is True and est["price"]["usd"] == pipeline.read_price(1)["usd"]
    assert "est_cost_usd" in est                                          # the internal guard figure stays for enforcement
