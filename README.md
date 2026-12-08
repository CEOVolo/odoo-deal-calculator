# Odoo Deal Calculator

A pricing workspace for Odoo CRM, for companies that answer tenders and quote bundles. Build the offer from
product kits, products and services, set the margins, or start from the customer's budget and let the
calculator find the margin that fits.

Built for a distributor that prices public tenders, and published as a generic module set for Odoo 19.

![The calculator: a kit priced to fit the tender budget](docs/screenshots/calculator.png)

## Features

- **Kits from bills of materials.** A kit is a product with a phantom bill of materials. It enters the
  calculation with its components, and on the quotation it stays one line, with the components on the
  delivery.
- **Margins three ways.** A margin per kit, an override per line, or a target price per kit, for which the
  calculator finds the closest kit margin.
- **Exact VAT rounding.** Prices including VAT are rounded so that the price excluding VAT stays exact to the
  cent.
- **Budget control.** Cards with purchase cost, sales with and without VAT, margin and profit, and the
  difference to the budget announced in the tender.
- **Variants.** Several calculations per opportunity, one of them marked as the main variant.
- **From calculation to quotation.** Approving a calculation creates the sales quotation for the
  opportunity, and the approved calculation is locked. The final price agreed at an auction can still be
  entered later; each such change is logged with who, when, and the old and new value.
- **A fast screen.** A full-screen OWL client action with margin steppers and inline pickers for kits,
  products and services. Every change is saved at once.

![All calculations with their margins and the difference to the tender budget](docs/screenshots/calculations.png)

![The quotation created from an approved calculation](docs/screenshots/quotation.png)

## Modules

| Module | What it does |
| --- | --- |
| `deal_calc` | Models, rules and the classic list and form views: kits, lines, margins, target prices, variants, approval, price log |
| `deal_calc_owl` | The full-screen calculator built with OWL, and the quotation it creates |

## Installation

Odoo 19, tested on the Community edition.

1. Put both module folders on your addons path.
2. Update the apps list and install **Deal Calculator - OWL UI** (it installs **Deal Calculator** too).
3. Open an opportunity in CRM and click **Calculator**.

Dependencies are standard Odoo modules: `crm`, `sale_management`, `sale_stock`, `sale_margin`, `mrp` and `web`.

## Demo

The [medical distribution demo](https://github.com/CEOVolo/odoo-medical-distribution) prices its tenders with
this calculator: two variants of one tender, one of them solved for a kit target price, and a won tender
approved into a quotation and delivered.

## Tests

```bash
odoo -d calc-test -i deal_calc_owl --test-enable --test-tags=/deal_calc,/deal_calc_owl --stop-after-init
```

## License

LGPL-3, see [LICENSE](LICENSE).
