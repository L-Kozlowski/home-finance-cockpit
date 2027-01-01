import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from unittest import TestCase

from matplotlib.figure import Figure
from PyQt6.QtWidgets import QApplication

from home_finance_cockpit.services.spending import spending_snapshot
from home_finance_cockpit.storage import Database
from home_finance_cockpit.ui.analysis_summary import change_text, render_summary, summary_rows


class SummaryTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_gross_totals_categories_and_month_changes_ignore_refund(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        wallet = db.save_wallet("Main", "0", "PLN", "2026-01-01")
        cat = db.default_category_id()
        for day, amount in [
            ("2026-09-01", "-1000"),
            ("2026-10-01", "-1100"),
            ("2026-11-01", "-1200"),
        ]:
            db.save_transaction(wallet, amount, cat, "Expense", day)
        db.save_transaction(wallet, "500", cat, "Refund", "2026-11-02", analysis_kind="refund")
        data = spending_snapshot(db, "PLN", after_refunds=False)
        months, rows = summary_rows(data)
        self.assertEqual(months, ["2026-09", "2026-10", "2026-11"])
        self.assertEqual(rows, [(cat, [100000, 110000, 120000])])
        self.assertEqual(change_text(120000, 110000), ("+100.00", "+9.09%", 10000))
        ax = render_summary(Figure(), "months", data)
        self.assertEqual([bar.get_height() for bar in ax.patches], [1000, 1100, 1200])
        ax = render_summary(Figure(), "categories", data)
        self.assertEqual(ax.patches[0].get_width(), 3300)

    def test_empty_single_month_and_missing_previous_are_safe(self):
        db = Database(":memory:")
        self.addCleanup(db.close)
        data = spending_snapshot(db, "PLN", after_refunds=False)
        self.assertEqual(summary_rows(data), ([], []))
        render_summary(Figure(), "months", data)
        self.assertEqual(change_text(100, None), ("—", "—", None))
        self.assertEqual(change_text(100, 0), ("+1.00", "—", 100))


class SummaryCategorySelectionTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from copy import deepcopy
        from unittest.mock import Mock

        from PyQt6.QtWidgets import QWidget

        from home_finance_cockpit.ui.analysis_summary import AnalysisSummary

        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        wallet = self.db.save_wallet("Main", "0", "PLN", "2026-01-01")
        self.food = self.db.save_category("Food")
        self.housing = self.db.save_category("Housing")
        self.travel = self.db.save_category("Travel")
        for category, amount, day in [
            (self.food, "-100", "2026-09-01"),
            (self.food, "-200", "2026-10-01"),
            (self.housing, "-80", "2026-09-02"),
            (self.housing, "-40", "2026-10-02"),
            (self.travel, "-30", "2026-09-03"),
        ]:
            self.db.save_transaction(wallet, amount, category, "Expense", day)
        self.data = spending_snapshot(self.db, "PLN", after_refunds=False)
        self.original = deepcopy(self.data)
        self.owner = QWidget()
        self.owner.pick_category = Mock()
        self.view = AnalysisSummary(self.owner)
        self.addCleanup(self.owner.deleteLater)
        self.view.resize(1200, 750)
        self.view.refresh(self.data)

    def pick(self, root, tick=False):
        from matplotlib.backend_bases import MouseEvent
        from matplotlib.patches import Rectangle

        canvas = self.view.canvases[1]
        canvas.draw()
        ax = canvas.figure.axes[0]
        artist = next(
            artist
            for artist, target in ax._analysis_targets.items()
            if target == ("category", root)
            and (artist in ax.get_yticklabels() if tick else isinstance(artist, Rectangle))
        )
        box = artist.get_window_extent(canvas.get_renderer())
        event = MouseEvent(
            "button_press_event", canvas, (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, button=1
        )
        artist.pick(event)

    def test_multiple_categories_toggle_both_charts_and_table_without_drilldown(self):
        self.pick(self.food)
        self.assertEqual(self.view.excluded_categories, {self.food})
        self.assertEqual(self.view.visible_data["cost"], 15000)
        self.assertEqual(
            [bar.get_height() for bar in self.view.canvases[0].figure.axes[0].patches], [110, 40]
        )
        self.assertEqual(self.view.table.rowCount(), 3)
        self.assertEqual(
            [self.view.table.item(2, column).text() for column in (1, 2)], ["110.00", "40.00"]
        )
        self.pick(self.travel, tick=True)
        self.assertEqual(self.view.visible_data["cost"], 12000)
        self.assertEqual(self.view.table.rowCount(), 2)
        self.pick(self.food, tick=True)
        self.assertEqual(self.view.visible_data["cost"], 42000)
        self.assertEqual(self.view.excluded_categories, {self.travel})
        self.owner.pick_category.assert_not_called()
        self.assertEqual(self.data, self.original)

    def test_all_grey_categories_remain_pickable_and_can_be_restored(self):
        for root in (self.food, self.housing, self.travel):
            self.pick(root)
        self.assertEqual(self.view.visible_data["cost"], 0)
        self.assertEqual(self.view.table.rowCount(), 1)
        self.assertEqual(
            [bar.get_height() for bar in self.view.canvases[0].figure.axes[0].patches], [0, 0]
        )
        ax = self.view.canvases[1].figure.axes[0]
        self.assertEqual(len(ax.patches), 3)
        self.assertTrue(all(bar.get_alpha() == 0.35 for bar in ax.patches))
        self.pick(self.food)
        self.assertEqual(self.view.visible_data["cost"], 30000)
        self.assertEqual(self.view.table.rowCount(), 2)

    def test_selection_survives_refresh_and_signed_refund_totals_stay_consistent(self):
        from home_finance_cockpit.ui.analysis_summary import summary_scope

        self.pick(self.food)
        self.view.refresh(self.data)
        self.assertEqual(self.view.visible_data["cost"], 15000)
        wallet = self.db.wallets()[0]["id"]
        self.db.save_transaction(
            wallet, "500", self.food, "Refund", "2026-10-04", analysis_kind="refund"
        )
        data = spending_snapshot(self.db, "PLN", after_refunds=True)
        scoped = summary_scope({**data, "_summary_excluded_categories": [self.food]})
        self.assertEqual(scoped["cost"], 15000)
        self.assertEqual(
            [scoped["monthly"][month]["cost"] for month in scoped["months"]], [11000, 4000]
        )
        self.assertEqual(sum(scoped["categories"].values()), scoped["cost"])
        self.view.refresh(None)
        self.view.refresh(data)
        self.assertEqual(self.view.visible_data["cost"], 15000)
