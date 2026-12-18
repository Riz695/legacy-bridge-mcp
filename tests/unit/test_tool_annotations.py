"""Every real tool must declare all four MCP behaviour hints as explicit booleans.

Hosts use these to decide whether to warn before a call, and some directories
reject tools where any hint is missing or non-boolean.
"""

from legacy_bridge.protocol.registry import Registry
from legacy_bridge.security.rbac import Policy
from legacy_bridge.tools.erp import register_erp_tools
from legacy_bridge.tools.hr import register_hr_tools
from legacy_bridge.tools.shipping import register_shipping_tools

HINTS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")


def all_tools():
    # Registration only builds descriptors; connectors are not touched until a call.
    reg = Registry()
    policy = Policy()
    register_erp_tools(reg, object(), policy)
    register_hr_tools(reg, object(), policy)
    register_shipping_tools(reg, object(), None)
    return [t.describe() for t in reg.tools()]


def test_every_tool_declares_all_four_hints_as_booleans():
    tools = all_tools()
    assert tools
    for tool in tools:
        ann = tool.get("annotations", {})
        for hint in HINTS:
            assert isinstance(ann.get(hint), bool), f"{tool['name']}: {hint}={ann.get(hint)!r}"


def test_hints_match_read_only_behaviour():
    for tool in all_tools():
        ann = tool["annotations"]
        assert ann["readOnlyHint"] is True, tool["name"]
        assert ann["destructiveHint"] is False, tool["name"]
        assert ann["idempotentHint"] is True, tool["name"]


def test_only_the_external_soap_tools_are_open_world():
    open_world = {t["name"] for t in all_tools() if t["annotations"]["openWorldHint"]}
    assert open_world == {"shipping_track", "shipping_rates"}
