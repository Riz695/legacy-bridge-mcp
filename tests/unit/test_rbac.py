import pytest

from legacy_bridge.protocol.session import Principal
from legacy_bridge.security.rbac import DEFAULT_POLICIES, Policy, RolePolicy


@pytest.fixture
def policy():
    return Policy(DEFAULT_POLICIES)


def test_analyst_cannot_see_invoices_or_payroll(policy):
    analyst = Principal("ann", "analyst")
    assert policy.can_use_tool(analyst, "erp_query")
    assert not policy.can_use_tool(analyst, "erp_open_invoices")
    assert not policy.can_use_tool(analyst, "hr_payroll_summary")
    assert "AR_INV" not in policy.tables_for(analyst)
    assert not policy.sees_compensation(analyst)


def test_finance_sees_invoices_and_compensation(policy):
    fin = Principal("fred", "finance")
    assert policy.can_use_tool(fin, "erp_open_invoices")
    assert policy.can_use_tool(fin, "hr_payroll_summary")
    assert "AR_INV" in policy.tables_for(fin)
    assert policy.sees_compensation(fin)


def test_admin_wildcard_allows_everything(policy):
    admin = Principal("root", "admin")
    assert policy.can_use_tool(admin, "anything_new")
    assert {"CUST_MST", "AR_INV"} <= policy.tables_for(admin)


def test_unknown_role_gets_nothing(policy):
    ghost = Principal("x", "intern")
    assert not policy.can_use_tool(ghost, "erp_query")
    assert policy.tables_for(ghost) == set()


def test_custom_policy_from_dict():
    p = Policy.from_config(
        {"ops": {"tools": ["erp_low_stock"], "tables": ["ITEM_MST"], "see_compensation": False}}
    )
    ops = Principal("o", "ops")
    assert p.can_use_tool(ops, "erp_low_stock")
    assert not p.can_use_tool(ops, "erp_query")
    assert p.tables_for(ops) == {"ITEM_MST"}
    assert isinstance(p.roles["ops"], RolePolicy)
