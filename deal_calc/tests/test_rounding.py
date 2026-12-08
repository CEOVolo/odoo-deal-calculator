from odoo.tests import TransactionCase, tagged

from ..models.deal_calc_kit_item import ceil6, compute_sell_vat


@tagged("post_install", "-at_install")
class TestRounding(TransactionCase):

    def test_expensive_prices_unchanged(self):
        """From 60 up the step is 6, as before: a purely sub-cent overshoot does not raise the price."""
        self.assertEqual(ceil6(56694.01), 56700)
        self.assertEqual(ceil6(62646.000000000007), 62646)
        self.assertEqual(compute_sell_vat(1000, 0), 1002)
        self.assertEqual(ceil6(60), 60)
        self.assertEqual(ceil6(61), 66)

    def test_cheap_prices_keep_scale(self):
        """Cheap item: the step is 0.60 (6-60) and 0.06 (below 6), not 6."""
        self.assertAlmostEqual(ceil6(2.2025), 2.22, places=2)   # mask: not 6
        self.assertAlmostEqual(ceil6(0.53), 0.54, places=2)     # shoe covers: not 6
        self.assertAlmostEqual(ceil6(14.3), 14.4, places=2)
        self.assertAlmostEqual(ceil6(59.99), 60.0, places=2)
        self.assertAlmostEqual(ceil6(5.99), 6.0, places=2)
        self.assertAlmostEqual(compute_sell_vat(1.74, 21), 2.22, places=2)

    def test_vat_divisible(self):
        """A VAT-inclusive price divides by 1.2 with no cent remainder at any step."""
        for raw in (0.53, 1.03, 2.2025, 4.7, 7.77, 14.3, 33.33, 59.99, 61, 145.8, 999.5, 56694.01):
            price = ceil6(raw)
            self.assertGreaterEqual(price, round(raw, 2))
            novat = price / 1.2
            self.assertAlmostEqual(novat, round(novat, 2), places=6, msg="%s → %s" % (raw, price))
