"""The administrator may also set the final (auction) price.

Rule: the administrator can do everything. The gate used to let in only the
calculation author and the sales manager, so an admin (and a seed run as
superuser) hit the "only the author may set the final price" error and nobody
could unblock a stuck calculation.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "deal_calc", "dc_final_price")
class TestFinalPriceRights(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.author = new_test_user(cls.env, login="dc_fp_author", groups="base.group_user,sales_team.group_sale_salesman")
        cls.stranger = new_test_user(cls.env, login="dc_fp_other", groups="base.group_user,sales_team.group_sale_salesman")
        cls.admin = new_test_user(cls.env, login="dc_fp_admin", groups="base.group_user,base.group_system")
        cls.calc = cls.env["deal.calc"].create({"name": "TEST final price 2099", "user_id": cls.author.id})

    def test_01_author_may_set_final_price(self):
        self.calc.with_user(self.author)._dc_check_final_price_rights()

    def test_02_administrator_may_set_final_price(self):
        self.calc.with_user(self.admin)._dc_check_final_price_rights()
        self.calc.sudo()._dc_check_final_price_rights()

    def test_03_other_salesman_may_not(self):
        with self.assertRaises(UserError):
            self.calc.with_user(self.stranger)._dc_check_final_price_rights()
