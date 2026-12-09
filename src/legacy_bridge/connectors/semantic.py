"""Semantic layer: what the cryptic ORION column names actually mean.

Legacy schemas are unreadable for a model (and for new employees). This
catalog is the institutional knowledge that usually lives in one veteran's
head, written down once and served to the model through ``erp_describe_table``.
"""

from __future__ import annotations

from typing import Any

DATE_NOTE = "Date stored as an integer in YYYYMMDD form (e.g. 20261130)."

CATALOG: dict[str, dict[str, Any]] = {
    "CUST_MST": {
        "business_name": "Customer master",
        "description": "One row per customer account.",
        "columns": {
            "CUST_NO": {"meaning": "Customer number (primary key)."},
            "CUST_NM": {"meaning": "Customer name (legal/trading name, upper case)."},
            "CUST_TYP": {
                "meaning": "Customer type.",
                "codes": {"R": "Retail", "W": "Wholesale (10% price discount)", "G": "Government"},
            },
            "CITY_NM": {"meaning": "City."},
            "ST_CD": {"meaning": "US state code."},
            "CR_LMT": {"meaning": "Credit limit in USD."},
            "STAT_CD": {
                "meaning": "Account status.",
                "codes": {"A": "Active", "I": "Inactive", "H": "Credit hold"},
            },
            "CRT_DT": {"meaning": f"Date the account was created. {DATE_NOTE}"},
        },
    },
    "ITEM_MST": {
        "business_name": "Item master",
        "description": "Products the company sells, with stock levels per warehouse.",
        "columns": {
            "ITEM_NO": {"meaning": "Item number / SKU (primary key)."},
            "ITEM_DESC": {"meaning": "Item description."},
            "UOM_CD": {
                "meaning": "Unit of measure.",
                "codes": {"EA": "Each", "BX": "Box", "CS": "Case", "FT": "Foot"},
            },
            "UNIT_PRC": {"meaning": "List price per unit of measure, USD."},
            "QTY_OH": {"meaning": "Quantity on hand."},
            "RORD_PT": {
                "meaning": "Reorder point: reorder when quantity on hand falls below this."
            },
            "WHSE_CD": {
                "meaning": "Warehouse.",
                "codes": {"COL": "Columbus OH", "PIT": "Pittsburgh PA", "DET": "Detroit MI"},
            },
        },
    },
    "ORD_HDR": {
        "business_name": "Sales order header",
        "description": "One row per sales order. Join ORD_DTL on ORD_NO for lines.",
        "columns": {
            "ORD_NO": {"meaning": "Order number (primary key)."},
            "CUST_NO": {"meaning": "Customer number (joins CUST_MST.CUST_NO)."},
            "ORD_DT": {"meaning": f"Order date. {DATE_NOTE}"},
            "ORD_STAT": {
                "meaning": "Order status.",
                "codes": {"O": "Open", "S": "Shipped", "I": "Invoiced", "X": "Cancelled"},
            },
            "SHIP_TRK": {
                "meaning": "Carrier tracking number in the ShipTrack system (use shipping_track)."
            },
        },
    },
    "ORD_DTL": {
        "business_name": "Sales order lines",
        "description": "Line items of each order. Line value = ORD_QTY * UNIT_PRC.",
        "columns": {
            "ORD_NO": {"meaning": "Order number (joins ORD_HDR.ORD_NO)."},
            "LN_NO": {"meaning": "Line number within the order."},
            "ITEM_NO": {"meaning": "Item number (joins ITEM_MST.ITEM_NO)."},
            "ORD_QTY": {"meaning": "Quantity ordered."},
            "UNIT_PRC": {"meaning": "Actual price charged per unit, USD (after discounts)."},
        },
    },
    "AR_INV": {
        "business_name": "Accounts receivable invoices",
        "description": "Invoices sent to customers. Balance due = INV_AMT - PD_AMT. Terms are net 30.",
        "columns": {
            "INV_NO": {"meaning": "Invoice number (primary key)."},
            "ORD_NO": {"meaning": "Order invoiced (joins ORD_HDR.ORD_NO)."},
            "CUST_NO": {"meaning": "Customer billed (joins CUST_MST.CUST_NO)."},
            "INV_DT": {"meaning": f"Invoice date. {DATE_NOTE}"},
            "DUE_DT": {"meaning": f"Payment due date. {DATE_NOTE}"},
            "INV_AMT": {"meaning": "Invoice total, USD."},
            "PD_AMT": {"meaning": "Amount paid so far, USD."},
            "INV_STAT": {
                "meaning": "Invoice status.",
                "codes": {"O": "Open (balance outstanding)", "P": "Paid in full"},
            },
        },
    },
}
