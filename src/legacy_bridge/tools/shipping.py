"""Shipping tools over the ShipTrack 2003 SOAP service.

``shipping_track`` is a small cross-system join: given an ERP order number it
reads the tracking number from ``ORD_HDR.SHIP_TRK`` (SQL) and then asks the
carrier system (SOAP). The model sees one clean answer.
"""

from __future__ import annotations

from typing import Any

from legacy_bridge.connectors.soap import SoapClient, xml_to_dict
from legacy_bridge.connectors.sql import SqlConnector
from legacy_bridge.protocol.registry import Registry, Tool, ToolError
from legacy_bridge.protocol.session import CallContext

READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def register_shipping_tools(registry: Registry, soap: SoapClient, erp: SqlConnector | None) -> None:
    def track(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        tracking = args.get("tracking_number")
        order_no = args.get("order_no")
        if not tracking and order_no is None:
            raise ToolError("Give either tracking_number or order_no.")
        if not tracking:
            if erp is None:
                raise ToolError("Order lookup needs the ERP connector.")
            rows = erp.run(
                "SELECT SHIP_TRK, ORD_STAT FROM ORD_HDR WHERE ORD_NO = :n", {"n": int(order_no)}
            ).rows
            if not rows:
                raise ToolError(f"Order {order_no} does not exist in ORION ERP.")
            tracking, status = rows[0]
            if not tracking:
                raise ToolError(f"Order {order_no} has not shipped yet (ERP status {status}).")
        result = xml_to_dict(soap.call("GetShipmentStatus", {"TrackingNumber": tracking}))
        r = result["GetShipmentStatusResult"]
        events = [
            {
                "date": e["EventDate"],
                "code": e["EventCode"],
                "description": e["Description"],
                "location": e["Location"],
            }
            for e in _as_list((r.get("Events") or {}).get("Event"))
        ]
        out: dict[str, Any] = {
            "tracking_number": r["TrackingNumber"],
            "carrier": r["Carrier"],
            "status": r["StatusCode"],
            "ship_date": r["ShipDate"],
            "estimated_delivery": r["EstDelivery"],
            "destination": r["Destination"],
            "events": events,
            "source": "ShipTrack 2003 SOAP service (GetShipmentStatus)",
        }
        if order_no is not None:
            out = {"order_no": int(order_no), **out}
            out["source"] = "ORION ERP ORD_HDR.SHIP_TRK + " + out["source"]
        return out

    def rates(args: dict[str, Any], ctx: CallContext) -> dict[str, Any]:
        result = xml_to_dict(
            soap.call(
                "GetRateQuote",
                {
                    "OriginZip": args["origin_zip"],
                    "DestZip": args["dest_zip"],
                    "WeightLbs": args["weight_lbs"],
                },
            )
        )
        quotes = [
            {
                "service": q["ServiceLevel"],
                "total_usd": float(q["TotalCharge"]),
                "transit_days": int(q["TransitDays"]),
            }
            for q in _as_list((result.get("GetRateQuoteResult") or {}).get("Quote"))
        ]
        return {
            "origin_zip": args["origin_zip"],
            "dest_zip": args["dest_zip"],
            "weight_lbs": args["weight_lbs"],
            "quotes": quotes,
            "source": "ShipTrack 2003 SOAP service (GetRateQuote)",
        }

    registry.add_tool(
        Tool(
            "shipping_track",
            "Track a shipment in the ShipTrack carrier system. Pass an ERP order number (the tracking "
            "number is looked up in ORION automatically) or a tracking number.",
            {
                "type": "object",
                "properties": {
                    "order_no": {
                        "type": "integer",
                        "description": "ORION order number, e.g. 500123",
                    },
                    "tracking_number": {
                        "type": "string",
                        "description": "ShipTrack number, e.g. 1ST4829301746",
                    },
                },
                "additionalProperties": False,
            },
            track,
            title="Track shipment",
            annotations={**READ_ONLY, "openWorldHint": True},
        )
    )
    registry.add_tool(
        Tool(
            "shipping_rates",
            "Get freight rate quotes (GROUND, EXPRESS, FREIGHT) between two US ZIP codes.",
            {
                "type": "object",
                "properties": {
                    "origin_zip": {"type": "string", "pattern": "^[0-9]{5}$"},
                    "dest_zip": {"type": "string", "pattern": "^[0-9]{5}$"},
                    "weight_lbs": {"type": "number", "exclusiveMinimum": 0, "maximum": 20000},
                },
                "required": ["origin_zip", "dest_zip", "weight_lbs"],
                "additionalProperties": False,
            },
            rates,
            title="Freight rate quote",
            annotations={**READ_ONLY, "openWorldHint": True},
        )
    )
