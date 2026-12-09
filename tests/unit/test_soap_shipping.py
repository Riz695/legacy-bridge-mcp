"""SOAP/XML connector against the ShipTrack 2003 simulator, plus shipping tools."""

import json

import pytest
from sqlalchemy import create_engine, text
from starlette.testclient import TestClient

from legacy_bridge.connectors.soap import SoapClient, SoapFault, xml_to_dict
from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.protocol.registry import Registry, ToolError
from legacy_bridge.protocol.session import McpServer, Principal
from legacy_bridge.security.rbac import Policy
from legacy_bridge.simulators.shiptrack import NAMESPACE, create_app
from legacy_bridge.tools.shipping import register_shipping_tools

USER, PASSWORD = "MCPBRIDGE", "s3cr3t-2003"


@pytest.fixture
def store_path(legacy_dir):
    return legacy_dir / "soap_mock" / "shipments.json"


@pytest.fixture
def http(store_path):
    app = create_app(store_path, username=USER, password=PASSWORD)
    with TestClient(app, base_url="http://shiptrack.local") as client:
        yield client


@pytest.fixture
def soap(http):
    return SoapClient(
        "http://shiptrack.local/ShipTrack/Service.asmx", NAMESPACE, USER, PASSWORD, http=http
    )


def any_tracking(store_path):
    store = json.loads(store_path.read_text())
    return next(iter(store.values()))


def test_get_shipment_status_round_trip(soap, store_path):
    shipment = any_tracking(store_path)
    body = soap.call("GetShipmentStatus", {"TrackingNumber": shipment["tracking"]})
    data = xml_to_dict(body)
    result = data["GetShipmentStatusResult"]
    assert result["TrackingNumber"] == shipment["tracking"]
    assert result["StatusCode"] == shipment["status"]
    events = result["Events"]["Event"]
    events = events if isinstance(events, list) else [events]
    assert len(events) == len(shipment["events"])


def test_unknown_tracking_number_is_soap_fault(soap):
    with pytest.raises(SoapFault, match="not found"):
        soap.call("GetShipmentStatus", {"TrackingNumber": "1ST0000000000"})


def test_bad_credentials_are_rejected(http):
    bad = SoapClient(
        "http://shiptrack.local/ShipTrack/Service.asmx", NAMESPACE, USER, "wrong", http=http
    )
    with pytest.raises(SoapFault, match="(?i)auth"):
        bad.call("GetShipmentStatus", {"TrackingNumber": "x"})


def test_request_envelope_escapes_xml(soap):
    envelope = soap.build_envelope("GetShipmentStatus", {"TrackingNumber": "<script>&"})
    assert "&lt;script&gt;&amp;" in envelope
    assert "<script>" not in envelope


def test_wsdl_is_served(http):
    resp = http.get("/ShipTrack/Service.asmx?wsdl")
    assert resp.status_code == 200 and "definitions" in resp.text


def test_xml_to_dict_repeats_become_lists():
    import xml.etree.ElementTree as ET

    el = ET.fromstring("<a xmlns='urn:x'><b>1</b><b>2</b><c><d>x</d></c><e/></a>")
    assert xml_to_dict(el) == {"b": ["1", "2"], "c": {"d": "x"}, "e": None}


def test_soap_fault_is_a_tool_error():
    assert issubclass(SoapFault, ToolError)


# ------------------------------------------------------------ tools


@pytest.fixture
def make_session(soap, sqlite_url):
    conn = SqlConnector(sqlite_url)

    async def _make(role="analyst"):
        reg = Registry()
        policy = Policy()
        register_shipping_tools(reg, soap, conn)
        server = McpServer("t", "1", reg, authorizer=policy.can_use_tool)
        s = server.new_session(Principal("p", role))
        await s.handle(
            {
                "jsonrpc": "2.0",
                "id": 0,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {}},
            }
        )
        return s

    yield _make
    conn.close()


async def call(session, name, args):
    resp = await session.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        }
    )
    return resp["result"]


async def test_track_by_order_number_joins_erp_and_soap(make_session, sqlite_url, store_path):
    with create_engine(sqlite_url).connect() as c:
        ord_no, trk = c.execute(
            text(
                "SELECT ORD_NO, SHIP_TRK FROM ORD_HDR WHERE SHIP_TRK IS NOT NULL ORDER BY ORD_NO DESC LIMIT 1"
            )
        ).one()
    s = await make_session()
    out = (await call(s, "shipping_track", {"order_no": ord_no}))["structuredContent"]
    expected = json.loads(store_path.read_text())[trk]
    assert out["tracking_number"] == trk
    assert out["order_no"] == ord_no
    assert out["status"] == expected["status"]
    assert out["carrier"] == expected["carrier"]
    assert out["events"][-1]["description"] == expected["events"][-1]["desc"]


async def test_track_needs_some_identifier(make_session):
    s = await make_session()
    res = await call(s, "shipping_track", {})
    assert res["isError"]


async def test_track_order_without_shipment(make_session, sqlite_url):
    with create_engine(sqlite_url).connect() as c:
        ord_no = c.execute(
            text("SELECT ORD_NO FROM ORD_HDR WHERE SHIP_TRK IS NULL LIMIT 1")
        ).scalar()
    s = await make_session()
    res = await call(s, "shipping_track", {"order_no": ord_no})
    assert res["isError"] and "not shipped" in res["content"][0]["text"]


async def test_rates_are_deterministic_and_ordered(make_session):
    s = await make_session()
    args = {"origin_zip": "43215", "dest_zip": "60601", "weight_lbs": 120}
    a = (await call(s, "shipping_rates", args))["structuredContent"]
    b = (await call(s, "shipping_rates", args))["structuredContent"]
    assert a == b
    prices = {q["service"]: q["total_usd"] for q in a["quotes"]}
    assert prices["GROUND"] < prices["EXPRESS"]
