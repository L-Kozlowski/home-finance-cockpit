"""Bank-specific source transformations, applied before mapping and validation."""

import re
from dataclasses import replace

from home_finance_cockpit.localization import tr
from home_finance_cockpit.services.importing import suggested_mapping

BANK_PROFILES = (
    ("Domy\u015blny", "default"),
    ("Revolut", "revolut"),
    ("ING Bank", "ing"),
    ("mBank", "mbank"),
)
TITLE_COLUMN = "Tytu\u0142 (mBank)"
DATE_COLUMN = "Data transakcji (mBank)"
TRANSACTION_DATE = re.compile(
    r"(?:^|\s+)DATA\s+TRANSAKCJI\s*:\s*(.*?)\s*$", re.IGNORECASE | re.DOTALL
)


def validate_bank(bank):
    if bank not in {key for _, key in BANK_PROFILES}:
        raise ValueError(tr("Nieznany profil banku."))


def apply_bank_profile(file, bank):
    validate_bank(bank)
    if bank != "mbank":
        return file
    originals = {header.lstrip("#").strip(): header for header in file.headers}
    defaults = suggested_mapping(list(originals))
    overrides = {key: originals[value] for key, value in defaults.items() if value}
    titles = [
        header
        for header in file.headers
        if header.lstrip("#").strip().casefold() in ("tytu\u0142", "tytul")
    ]
    if len(titles) != 1:
        return replace(file, mapping_overrides=overrides)
    headers = list(file.headers)

    def add_column(base):
        name = base
        number = 2
        while name in headers:
            name = f"{base} ({number})"
            number += 1
        headers.append(name)
        return name

    title_column, date_column = add_column(TITLE_COLUMN), add_column(DATE_COLUMN)
    rows, extracted = [], {}
    for line, row in file.rows:
        title = row.get(titles[0], "").strip()
        match = TRANSACTION_DATE.search(title)
        if match:
            clean_title, day = title[: match.start()].strip(), match.group(1).strip()
        else:
            clean_title, day = title, row.get(overrides.get("date"), "")
        rows.append((line, {**row, title_column: clean_title, date_column: day}))
        extracted[line] = [clean_title, day]
    source_rows = [
        (
            line,
            list(values)
            + [""] * max(0, len(file.headers) - len(values))
            + extracted.get(line, ["", ""]),
        )
        for line, values in file.source_rows
    ]
    overrides.update(description=title_column, date=date_column)
    return replace(
        file, headers=headers, rows=rows, source_rows=source_rows, mapping_overrides=overrides
    )
