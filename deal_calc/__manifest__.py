{
    "name": "Deal Calculator",
    "version": "19.0.3.8.3",
    "summary": "Price a deal from product kits and services, and solve the margin for a target price",
    "description": """
Deal Calculator
===============

A pricing workspace attached to CRM opportunities.

* Build a bid from product kits (products with a phantom bill of materials),
  standalone products and services.
* Set a margin per kit, override it per line, or enter a target price and let
  the calculator find the kit margin that fits under it.
* Tax-inclusive prices are rounded so that the tax-exclusive amount stays exact.
* Keep several variants per opportunity, mark one as the main variant and
  approve it into a sales quotation.
* Approved calculations are locked; every price change is logged.
""",
    "category": "Sales/CRM",
    "author": "KD4 Solutions",
    "license": "LGPL-3",
    "depends": ["crm", "sale_management", "sale_stock", "mrp"],
    "data": [
        "security/ir.model.access.csv",
        "security/deal_calc_rules.xml",
        "views/product_template_views.xml",
        "views/deal_calc_kit_views.xml",
        "views/deal_calc_views.xml",
        "views/deal_calc_price_log_views.xml",
        "views/crm_lead_views.xml",
        "views/menus.xml",
        "wizard/add_kit_wizard_views.xml",
        "wizard/add_product_wizard_views.xml",
        "wizard/add_service_wizard_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "deal_calc/static/src/form/collapse_chat_hub.js",
            "deal_calc/static/src/form/collapse_chat_hub.scss",
            "deal_calc/static/src/form/inline_autosave.js",
            "deal_calc/static/src/form/kit_name_clickable.js",
        ],
    },
    "application": True,
    "installable": True,
}

