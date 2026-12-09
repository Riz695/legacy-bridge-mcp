"""ShipTrack 2003: a simulated legacy SOAP 1.1 web service (think ASP.NET .asmx).

Operations (POST /ShipTrack/Service.asmx):

* ``GetShipmentStatus(TrackingNumber)``
* ``GetRateQuote(OriginZip, DestZip, WeightLbs)``

Requires a SOAP ``AuthHeader`` with UserName/Password. ``GET ?wsdl`` returns a
minimal WSDL. Data comes from ``legacy_systems/soap_mock/shipments.json``.

Run standalone:  ``legacy-bridge simulate shiptrack --port 8081``
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

NAMESPACE = "http://shiptrack.example.com/2003/"
SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"


def _envelope(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="utf-8"?>'
        f'<soap:Envelope xmlns:soap="{SOAP_ENV}"><soap:Body>{body}</soap:Body></soap:Envelope>'
    )


def _fault(code: str, message: str, status: int = 500) -> Response:
    body = f"<soap:Fault><faultcode>soap:{code}</faultcode><faultstring>{escape(message)}</faultstring></soap:Fault>"
    return Response(_envelope(body), status_code=status, media_type="text/xml; charset=utf-8")


def _el(name: str, value: Any) -> str:
    return f"<{name}>{escape(str(value))}</{name}>"


def rate_quotes(origin_zip: str, dest_zip: str, weight_lbs: float) -> list[dict[str, Any]]:
    zone = abs(int(origin_zip[:3]) - int(dest_zip[:3])) // 100 + 2
    base = 14.50 + 0.38 * weight_lbs * math.sqrt(zone)
    quotes = [
        {"service": "GROUND", "total": round(base, 2), "days": min(2 + zone // 2, 7)},
        {"service": "EXPRESS", "total": round(base * 2.6 + 9.0, 2), "days": 1 if zone < 5 else 2},
    ]
    if weight_lbs >= 100:
        quotes.append(
            {
                "service": "FREIGHT",
                "total": round(95 + 0.11 * weight_lbs * zone, 2),
                "days": 3 + zone // 3,
            }
        )
    return quotes


def create_app(store_path: Path, *, username: str, password: str) -> Starlette:
    def store() -> dict[str, Any]:
        return json.loads(Path(store_path).read_text())

    async def service(request: Request) -> Response:
        if request.method == "GET":
            return Response(WSDL, media_type="text/xml; charset=utf-8")
        try:
            root = ET.fromstring(await request.body())
        except ET.ParseError:
            return _fault("Client", "Malformed XML request", 400)
        header = root.find(f"{{{SOAP_ENV}}}Header/{{{NAMESPACE}}}AuthHeader")
        user = header.findtext(f"{{{NAMESPACE}}}UserName") if header is not None else None
        pwd = header.findtext(f"{{{NAMESPACE}}}Password") if header is not None else None
        if user != username or pwd != password:
            return _fault("Client", "Authentication failed: invalid AuthHeader credentials", 401)
        body = root.find(f"{{{SOAP_ENV}}}Body")
        op = next(iter(body), None) if body is not None else None
        if op is None:
            return _fault("Client", "Empty SOAP Body", 400)
        name = op.tag.rsplit("}", 1)[-1]
        args = {child.tag.rsplit("}", 1)[-1]: (child.text or "").strip() for child in op}

        if name == "GetShipmentStatus":
            shipment = store().get(args.get("TrackingNumber", ""))
            if shipment is None:
                return _fault("Client", f"Shipment {args.get('TrackingNumber')} not found")
            events = "".join(
                "<Event>"
                + _el("EventDate", e["date"])
                + _el("EventCode", e["code"])
                + _el("Description", e["desc"])
                + _el("Location", e["loc"])
                + "</Event>"
                for e in shipment["events"]
            )
            result = (
                _el("TrackingNumber", shipment["tracking"])
                + _el("Carrier", shipment["carrier"])
                + _el("StatusCode", shipment["status"])
                + _el("ShipDate", shipment["ship_date"])
                + _el("EstDelivery", shipment["eta"])
                + _el("Destination", shipment["destination"])
                + f"<Events>{events}</Events>"
            )
            xml = f'<GetShipmentStatusResponse xmlns="{NAMESPACE}"><GetShipmentStatusResult>{result}</GetShipmentStatusResult></GetShipmentStatusResponse>'
            return Response(_envelope(xml), media_type="text/xml; charset=utf-8")

        if name == "GetRateQuote":
            try:
                weight = float(args["WeightLbs"])
                quotes = rate_quotes(args["OriginZip"], args["DestZip"], weight)
            except (KeyError, ValueError):
                return _fault("Client", "GetRateQuote needs numeric OriginZip, DestZip, WeightLbs")
            items = "".join(
                "<Quote>"
                + _el("ServiceLevel", q["service"])
                + _el("TotalCharge", f"{q['total']:.2f}")
                + _el("TransitDays", q["days"])
                + "</Quote>"
                for q in quotes
            )
            xml = f'<GetRateQuoteResponse xmlns="{NAMESPACE}"><GetRateQuoteResult>{items}</GetRateQuoteResult></GetRateQuoteResponse>'
            return Response(_envelope(xml), media_type="text/xml; charset=utf-8")

        return _fault("Client", f"Unknown operation {name}")

    async def health(request: Request) -> Response:
        return Response("OK", media_type="text/plain")

    return Starlette(
        routes=[
            Route("/ShipTrack/Service.asmx", service, methods=["GET", "POST"]),
            Route("/health", health),
        ]
    )


WSDL = f"""<?xml version="1.0" encoding="utf-8"?>
<wsdl:definitions xmlns:wsdl="http://schemas.xmlsoap.org/wsdl/"
  xmlns:soap="http://schemas.xmlsoap.org/wsdl/soap/" xmlns:tns="{NAMESPACE}"
  targetNamespace="{NAMESPACE}" name="ShipTrackService">
  <wsdl:portType name="ShipTrackSoap">
    <wsdl:operation name="GetShipmentStatus"/>
    <wsdl:operation name="GetRateQuote"/>
  </wsdl:portType>
  <wsdl:service name="ShipTrackService">
    <wsdl:port name="ShipTrackSoap" binding="tns:ShipTrackSoap">
      <soap:address location="/ShipTrack/Service.asmx"/>
    </wsdl:port>
  </wsdl:service>
</wsdl:definitions>
"""
