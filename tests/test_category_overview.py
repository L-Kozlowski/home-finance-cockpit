import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtWidgets import QApplication, QWidget

from home_finance_cockpit.localization import set_language
from home_finance_cockpit.services.spending import spending_snapshot
from home_finance_cockpit.storage import Database
from home_finance_cockpit.ui.category_overview import CategoryOverview, expense_groups


class CategoryOverviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        self.wallet = self.db.save_wallet("Main", "0", "PLN", "2026-01-01")
        self.root = self.db.save_category("Food", icon_name="food")
        self.child = self.db.save_category("Grocery", parent_id=self.root, icon_name="cart")
        for amount, category, day, kind in [
            ("-100", self.child, "2026-10-01", "standard"),
            ("-50", self.root, "2026-10-02", "standard"),
            ("20", self.child, "2026-10-03", "refund"),
            ("-900", self.root, "2026-09-01", "standard"),
            ("-400", self.root, "2026-10-04", "transfer"),
        ]:
            self.db.save_transaction(
                self.wallet, amount, category, "Example", day, analysis_kind=kind
            )
        self.owner = QWidget()
        self.view = CategoryOverview(self.owner)
        self.addCleanup(self.owner.deleteLater)

    def data(self, **kwargs):
        return spending_snapshot(self.db, "PLN", month="2026-10", after_refunds=False, **kwargs)

    def test_localized_overview_and_left_aligned_table(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QLabel

        from home_finance_cockpit.ui.navigation import PAGES

        self.addCleanup(set_language, "pl")
        for code, title, header, amount in (
            ("pl", "Wydatki łącznie", "Kategoria / podkategoria", "150,00 PLN"),
            ("en", "Total expenses", "Category / subcategory", "150.00 PLN"),
        ):
            set_language(code)
            view = CategoryOverview(self.owner)
            view.refresh(self.data())
            captions = [widget.text() for widget in view.findChildren(QLabel)]
            self.assertIn(title, captions)
            self.assertNotIn("Na co wydajesz pieniądze?", captions)
            self.assertEqual(view.tree.headerItem().text(0), header)
            self.assertEqual(view.metrics[0][0].text(), amount)
            for column in range(4):
                self.assertEqual(
                    view.tree.headerItem().textAlignment(column),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                )
                self.assertEqual(
                    view.tree.topLevelItem(0).textAlignment(column),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                )
            view.deleteLater()
        self.assertEqual(PAGES[0][0], PAGES[0][2])
        self.assertEqual(PAGES[4][0], PAGES[4][2])

    def test_counts_totals_and_children_match_expenses_not_inflows(self):
        data = self.data()
        groups, _ = expense_groups(data)
        self.assertEqual(groups[self.root]["amount"], data["gross"])
        self.assertEqual(groups[self.root]["count"], 2)
        self.assertEqual(sum(c["amount"] for c in groups[self.root]["children"].values()), 15000)
        self.view.refresh(data)
        item = self.view.tree.topLevelItem(0)
        self.assertEqual(item.text(1), "2")
        self.assertEqual(item.childCount(), 2)
        self.assertFalse(item.icon(0).isNull())
        self.assertFalse(item.child(0).icon(0).isNull())
        self.assertEqual(self.view.ring.total, 15000)

    def test_filters_empty_state_and_expansion_survive_refresh(self):
        self.view.refresh(self.data())
        self.view.tree.collapseAll()
        self.view.refresh(self.data())
        self.assertFalse(self.view.tree.topLevelItem(0).isExpanded())
        self.view.refresh(self.data(amount_max=-7500))
        self.assertEqual(self.view.ring.total, 10000)
        self.assertEqual(self.view.ring.count, 1)
        self.view.refresh(None)
        self.assertEqual(self.view.tree.topLevelItemCount(), 0)
        self.assertEqual(self.view.legend.topLevelItemCount(), 0)
        self.assertEqual(self.view.ring.total, 0)

    def test_multiple_legend_exclusions_update_chart_table_and_metrics_and_can_be_restored(self):
        from copy import deepcopy

        from PyQt6.QtCore import Qt
        from PyQt6.QtTest import QTest

        from home_finance_cockpit.ui.theme import display_color

        housing = self.db.save_category("Housing", icon_name="home")
        general = self.db.default_category_id()
        self.db.save_transaction(self.wallet, "-80", housing, "Rent", "2026-10-05")
        self.db.save_transaction(self.wallet, "-5", general, "Unknown", "2026-10-06")
        data = self.data()
        original = deepcopy(data)
        self.owner.resize(1200, 750)
        self.view.resize(1200, 750)
        self.owner.show()
        self.view.show()
        self.addCleanup(self.owner.close)
        self.view.refresh(data)
        self.app.processEvents()

        def click(root):
            item = next(
                self.view.legend.topLevelItem(i)
                for i in range(self.view.legend.topLevelItemCount())
                if self.view.legend.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) == root
            )
            QTest.mouseClick(
                self.view.legend.viewport(),
                Qt.MouseButton.LeftButton,
                pos=self.view.legend.visualItemRect(item).center(),
            )

        click(self.root)
        self.assertEqual(self.view.ring.total, 8500)
        self.assertEqual(self.view.tree.topLevelItemCount(), 2)
        self.assertNotIn(self.root, self.view.ring.category_ids)
        item = self.view.legend.topLevelItem(0)
        self.assertTrue(item.font(0).strikeOut())
        self.assertEqual(item.foreground(0).color().name(), display_color("#7b8fa6"))
        click(housing)
        self.assertEqual(self.view.ring.total, 500)
        self.assertEqual(self.view.ring.count, 1)
        click(general)
        self.assertEqual(self.view.ring.total, 0)
        self.assertEqual(self.view.tree.topLevelItemCount(), 0)
        self.assertEqual(self.view.ring.values, [])
        self.assertEqual(self.view.legend.topLevelItemCount(), 3)
        click(self.root)
        self.assertEqual(self.view.ring.total, 15000)
        self.assertEqual(self.view.ring.count, 2)
        self.assertEqual(self.view.tree.topLevelItem(0).childCount(), 2)
        self.assertFalse(self.view.legend.topLevelItem(0).font(0).strikeOut())
        self.assertEqual(data, original)
        self.assertEqual(
            self.db.transactions(transaction_id=self.db.transactions()[0]["id"])[0][
                "include_in_reports"
            ],
            True,
        )

    def test_ring_segment_click_hides_category_and_keeps_exclusion_after_refresh(self):
        from math import cos, radians, sin

        from PyQt6.QtCore import QPoint, Qt
        from PyQt6.QtTest import QTest

        housing = self.db.save_category("Housing")
        self.db.save_transaction(self.wallet, "-80", housing, "Rent", "2026-10-05")
        self.owner.show()
        self.view.show()
        self.addCleanup(self.owner.close)
        self.view.refresh(self.data())
        self.app.processEvents()
        ring = self.view.ring
        box, _ = ring.ring_geometry()
        radius = box.width() / 2
        angle = radians(0.5 * 360 * ring.values[0][0] / ring.total)
        point = QPoint(
            round(box.center().x() + radius * sin(angle)),
            round(box.center().y() - radius * cos(angle)),
        )
        self.assertEqual(ring.category_ids[0], self.root)
        QTest.mouseClick(ring, Qt.MouseButton.LeftButton, pos=point)
        self.assertIn(self.root, self.view.excluded_categories)
        self.assertEqual(ring.total, 8000)
        self.view.refresh(self.data())
        self.assertEqual(ring.total, 8000)
        QTest.mouseClick(ring, Qt.MouseButton.LeftButton, pos=ring.rect().center())
        self.assertEqual(self.view.excluded_categories, {self.root})
        self.view.toggle_category(self.root)
        self.assertEqual(ring.total, 23000)
