{
    "name": "Deal Calculator - OWL UI",
    "version": "19.0.3.38.1",
    "summary": "Full-screen OWL interface for the Deal Calculator",
    "description": """
Deal Calculator - OWL UI
========================

A full-screen client action for the Deal Calculator, built with OWL on top of
the deal_calc models (thin client: every change is saved over RPC at once).

* KPI cards with the delta to the customer budget and to the target price.
* Margin steppers (one percentage point per click) plus free input.
* One flat table with kit sections and standalone lines.
* Inline pickers for kits, products and services instead of wizards.
* Approving the calculation creates the sales quotation for the opportunity.
""",
    "category": "Sales/CRM",
    "author": "KD4 Solutions",
    "license": "LGPL-3",
    "depends": ["deal_calc", "web", "sale", "sale_margin"],
    "data": [
        "views/deal_calc_owl_client_action.xml",
        "views/deal_calc_form_inherit.xml",
        "views/menus.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "deal_calc_owl/static/src/calculator/**/*",
        ],
    },
    "application": False,
    "installable": True,
}
