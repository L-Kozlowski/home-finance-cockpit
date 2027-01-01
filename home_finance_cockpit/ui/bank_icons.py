"""Vector bank-profile badges for the transaction importer."""

from pathlib import Path

from PyQt6.QtGui import QIcon

from home_finance_cockpit.ui.components import icon

ASSETS = Path(__file__).resolve().parent / "assets" / "banks"


def bank_icon(bank):
    if bank == "default":
        return icon("bank")
    return QIcon(str(ASSETS / f"{bank}.svg"))
