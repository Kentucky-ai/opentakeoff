"""Live e2e: Floors & Rooms POST /floor-model/cv/start answered a bare 500 "internal error" when the model's service
reset the connection. An unreachable service (connection error, timeout, 502/503/504) is a clear 503: unreachable,
try again, nothing charged."""
import asyncio
import json

import httpx
import pytest

import floor_model


def _hosted(monkeypatch):
    import claude
    monkeypatch.setattr(floor_model, "mode", lambda: "gateway")
    monkeypatch.setattr(claude, "hosted_url", lambda: "https://floor.test")
    monkeypatch.setattr(claude, "hosted_token", lambda: "fictional-account-token")


def _pdf(tmp_path):
    from pdf_fixtures import real_pdf     # the tests' own PDF writer: PyMuPDF stays behind the pdf boundary
    (tmp_path / "set.pdf").write_bytes(real_pdf("fictional plan"))
    return tmp_path / "set.pdf"


@pytest.mark.parametrize("error", [httpx.ConnectError("reset"), httpx.ReadError("connection reset by peer"),
                                   httpx.ReadTimeout("timed out"), httpx.RemoteProtocolError("server disconnected")])
def test_a_dropped_connection_is_unreachable_not_internal(tmp_path, monkeypatch, error):
    _hosted(monkeypatch)

    def handler(request):
        raise error

    with pytest.raises(floor_model.FloorModelError) as got:
        floor_model.start(_pdf(tmp_path), 0, 9.0, transport=httpx.MockTransport(handler))
    assert got.value.status == 503 and got.value.code == "model_unreachable"
    assert "could not be reached" in str(got.value) and "Nothing was charged" in str(got.value) and "try again" in str(got.value)


@pytest.mark.parametrize("code", [502, 503, 504])
def test_a_gateway_error_is_unreachable(tmp_path, monkeypatch, code):
    _hosted(monkeypatch)
    t = httpx.MockTransport(lambda r: httpx.Response(code, text="upstream connect error"))
    with pytest.raises(floor_model.FloorModelError) as got:
        floor_model.start(_pdf(tmp_path), 0, 9.0, transport=t)
    assert got.value.status == 503 and got.value.code == "model_unreachable"


def test_any_uncaught_transport_error_answers_503_not_internal_error():
    import main
    handler = main.app.exception_handlers[httpx.TransportError]
    resp = asyncio.run(handler(_Req(), httpx.ConnectError("reset")))
    body = json.loads(resp.body)
    assert resp.status_code == 503 and body["detail"]["code"] == "service_unreachable"
    assert "Try again" in body["detail"]["message"]


class _Req:
    method = "POST"

    class url:  # noqa: N801
        path = "/api/projects/p1/floor-model/cv/start"
