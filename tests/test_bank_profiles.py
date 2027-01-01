"""Bank profiles preserve generic imports and extract mBank transaction dates."""

import csv
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook
from PyQt6.QtWidgets import QApplication

from home_finance_cockpit.services.bank_import import DATE_COLUMN, TITLE_COLUMN, apply_bank_profile
from home_finance_cockpit.services.import_files import read_import_file
from home_finance_cockpit.services.importing import commit_import, prepare_import, suggested_mapping
from home_finance_cockpit.storage import Database
from home_finance_cockpit.ui.import_dialog import ImportDialog


class BankProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = Database(":memory:")
        self.addCleanup(self.db.close)
        self.wallet = self.db.save_wallet("Main", "1000", "PLN", "2026-01-01")

    def file(self, rows, headers=None, excel=False):
        headers = headers or ["#Tytu\u0142", "#Kwota", "#Data operacji"]
        path = self.root / ("statement.xlsx" if excel else "statement.csv")
        if excel:
            book = Workbook()
            book.active.append(headers)
            for row in rows:
                book.active.append(row)
            book.save(path)
            book.close()
        else:
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream, delimiter=";")
                writer.writerow(headers)
                writer.writerows(rows)
        return path

    def plan(self, file):
        mapping = suggested_mapping(file.headers)
        mapping.update(file.mapping_overrides)
        return prepare_import(self.db, file, self.wallet, mapping)

    def test_csv_and_excel_extract_title_and_date_without_changing_source(self):
        for excel in (False, True):
            with self.subTest(excel=excel):
                original = "MOL/KRAKOW          DATA TRANSAKCJI: 2026-02-28"
                path = self.file([[original, "-32,00", "2026-03-02"]], excel=excel)
                file = read_import_file(path, bank="mbank")
                row = file.rows[0][1]
                self.assertEqual(row["#Tytu\u0142"], original)
                self.assertEqual(row[TITLE_COLUMN], "MOL/KRAKOW")
                self.assertEqual(row[DATE_COLUMN], "2026-02-28")
                self.assertEqual(file.source_rows[0][1][-2:], ["MOL/KRAKOW", "2026-02-28"])
                plan = self.plan(file)
                self.assertFalse(plan.errors)
                self.assertEqual(plan.rows[0]["date"], "2026-02-28")
                self.assertEqual(plan.rows[0]["description"], "MOL/KRAKOW")
                self.assertEqual(plan.rows[0]["amount_minor"], -3200)

    def test_existing_profiles_do_not_transform_rows(self):
        path = self.file([["Shop DATA TRANSAKCJI: 2026-02-28", "-10", "2026-03-02"]])
        base = read_import_file(path)
        for bank in ("default", "revolut", "ing"):
            file = read_import_file(path, bank=bank)
            self.assertEqual(file, base)
            self.assertIs(apply_bank_profile(base, bank), base)

    def test_missing_embedded_date_uses_the_normal_date_column(self):
        path = self.file([["Transfer", "-10", "2026-03-02"]])
        plan = self.plan(read_import_file(path, bank="mbank"))
        self.assertFalse(plan.errors)
        self.assertEqual(plan.rows[0]["description"], "Transfer")
        self.assertEqual(plan.rows[0]["date"], "2026-03-02")

    def test_invalid_embedded_date_is_rejected_without_falling_back(self):
        path = self.file([["Shop DATA TRANSAKCJI: 2026-02-30", "-10", "2026-03-02"]])
        plan = self.plan(read_import_file(path, bank="mbank"))
        self.assertTrue(plan.errors)
        self.assertFalse(plan.rows)

    def test_whitespace_case_and_missing_date_column(self):
        path = self.file(
            [["Biedronka /KRAKOW\n  data transakcji:   2026-02-28  ", "-20"]],
            headers=["#Tytu\u0142", "Kwota"],
        )
        file = read_import_file(path, bank="mbank")
        plan = self.plan(file)
        self.assertFalse(plan.errors)
        self.assertEqual(plan.rows[0]["description"], "Biedronka /KRAKOW")
        commit_import(self.db, plan)
        self.assertEqual(self.db.transactions()[0]["date"], "2026-02-28")
        self.assertTrue(self.plan(file).duplicates)

    def test_synthetic_column_names_do_not_overwrite_existing_values(self):
        path = self.file(
            [["Shop DATA TRANSAKCJI: 2026-02-28", "-10", "Keep title", "Keep date"]],
            headers=["#Tytu\u0142", "Kwota", TITLE_COLUMN, DATE_COLUMN],
        )
        file = read_import_file(path, bank="mbank")
        self.assertEqual(file.rows[0][1][TITLE_COLUMN], "Keep title")
        self.assertEqual(file.rows[0][1][DATE_COLUMN], "Keep date")
        self.assertEqual(file.rows[0][1][file.mapping_overrides["description"]], "Shop")
        self.assertEqual(file.rows[0][1][file.mapping_overrides["date"]], "2026-02-28")

    def test_unknown_bank_is_rejected(self):
        with self.assertRaises(ValueError):
            read_import_file(self.root / "missing.csv", bank="unknown")


class BankProfileUITests(unittest.TestCase):
    setUp = BankProfileTests.setUp
    file = BankProfileTests.file

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bank_selection_reloads_mapping_and_invalidates_confirmation(self):
        path = self.file(
            [["MOL/KRAKOW DATA TRANSAKCJI: 2026-02-28", "-32", "2026-03-02"]],
            headers=["#Tytu\u0142", "Amount", "Date"],
        )
        dialog = ImportDialog(None, self.db)
        self.addCleanup(dialog.deleteLater)
        self.assertEqual(
            [dialog.bank.itemData(i) for i in range(dialog.bank.count())],
            ["default", "revolut", "ing", "mbank"],
        )
        dialog.load_paths([str(path)])
        for index in range(dialog.bank.count()):
            self.assertFalse(dialog.bank.itemIcon(index).pixmap(24, 24).isNull())
        self.assertEqual(dialog.fields["date"].currentData(), "Date")
        dialog.source_accepted = dialog.mapping_accepted = True
        dialog.bank.setCurrentIndex(dialog.bank.findData("mbank"))
        self.assertFalse(dialog.source_accepted)
        self.assertFalse(dialog.mapping_accepted)
        self.assertEqual(dialog.fields["date"].currentData(), DATE_COLUMN)
        self.assertEqual(dialog.fields["description"].currentData(), TITLE_COLUMN)
        dialog.bank.setCurrentIndex(dialog.bank.findData("default"))
        self.assertEqual(dialog.fields["date"].currentData(), "Date")
        self.assertNotIn(DATE_COLUMN, dialog.file.headers)
