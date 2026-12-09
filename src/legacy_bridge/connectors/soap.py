"""Minimal SOAP 1.1 client: build envelopes, POST them, turn XML into dicts.

Many enterprise integrations (logistics, insurance, banking, government) still
expose SOAP web services. The model should never see SOAP: the connector
speaks XML to the legacy service and hands clean JSON up to the tool layer.
Credentials go in a SOAP header and stay on the server; the model never sees them.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from typing import Any
from xml.sax.saxutils import escape

import httpx

from legacy_bridge.protocol.registry import ToolError

SOAP_ENV = "http://schemas.xmlsoap.org/soap/envelope/"


class SoapFault(ToolError):
    """The service returned a SOAP Fault or an unusable response."""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xml_to_dict(element: ET.Element) -> Any:
    """Namespace-free dict view of an element. Repeated children become lists."""
    children = list(element)
    if not children:
        text = (element.text or "").strip()
        return text or None
    out: dict[str, Any] = {}
    for child in children:
        key = _local(child.tag)
        value = xml_to_dict(child)
        if key in out:
            if not isinstance(out[key], list):
                out[key] = [out[key]]
            out[key].append(value)
        else:
            out[key] = value
    return out


class SoapClient:
    def __init__(
        self,
        endpoint: str,
        namespace: str,
        username: str,
        password: str,
        *,
        http: httpx.Client | None = None,
        timeout_s: float = 10.0,
    ) -> None:
        self.endpoint = endpoint
        self.namespace = namespace
        self.username = username
        self.password = password
        self.http = http or httpx.Client(timeout=timeout_s)

    def build_envelope(self, operation: str, params: dict[str, Any]) -> str:
        body = "".join(
            f"<tns:{k}>{escape(str(v))}</tns:{k}>" for k, v in params.items() if v is not None
        )
        return (
            '<?xml version="1.0" encoding="utf-8"?>'
            f'<soap:Envelope xmlns:soap="{SOAP_ENV}" xmlns:tns="{self.namespace}">'
            "<soap:Header><tns:AuthHeader>"
            f"<tns:UserName>{escape(self.username)}</tns:UserName>"
            f"<tns:Password>{escape(self.password)}</tns:Password>"
            "</tns:AuthHeader></soap:Header>"
            f"<soap:Body><tns:{operation}>{body}</tns:{operation}></soap:Body>"
            "</soap:Envelope>"
        )

    def call(self, operation: str, params: dict[str, Any]) -> ET.Element:
        """Invoke ``operation`` and return the ``<operation>Response`` element."""
        envelope = self.build_envelope(operation, params)
        try:
            resp = self.http.post(
                self.endpoint,
                content=envelope.encode("utf-8"),
                headers={
                    "Content-Type": "text/xml; charset=utf-8",
                    "SOAPAction": f'"{self.namespace}{operation}"',
                },
            )
        except httpx.HTTPError as exc:
            raise SoapFault(f"ShipTrack service unreachable: {exc.__class__.__name__}") from exc

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as exc:
            raise SoapFault(f"Service returned invalid XML (HTTP {resp.status_code})") from exc

        body = root.find(f"{{{SOAP_ENV}}}Body")
        if body is None:
            raise SoapFault("Response has no SOAP Body")
        fault = body.find(f"{{{SOAP_ENV}}}Fault")
        if fault is not None:
            reason = fault.findtext("faultstring") or "Unknown SOAP fault"
            raise SoapFault(f"ShipTrack fault: {reason}")
        response = body.find(f"{{{self.namespace}}}{operation}Response")
        if response is None:
            raise SoapFault(f"Response has no {operation}Response element")
        return response
