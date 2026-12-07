from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

from .config import TrackerConfig
from .normalize import status_for_price


DARK = "1F2937"
BLUE = "2563EB"
GREEN = "166534"
RED = "991B1B"
AMBER = "854D0E"
LIGHT_GREEN = "DCFCE7"
LIGHT_RED = "FEE2E2"
LIGHT_BLUE = "DBEAFE"
LIGHT_GRAY = "F3F4F6"
WHITE = "FFFFFF"
BORDER = Side(style="thin", color="E5E7EB")


def export_to_excel(db_path: str | Path, output_path: str | Path, config: TrackerConfig) -> Path:
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    frames = build_frames(db_path, config)

    wb = Workbook()
    wb.remove(wb.active)

    write_dashboard(wb, frames, config)
    write_current_best(wb, frames["current_best"])
    write_candidates(wb, frames["candidates"])
    write_price_log(wb, frames["price_log"])
    write_settings(wb, config)
    write_how_to_use(wb)

    wb.save(output)
    return output


def build_frames(db_path: str | Path, config: TrackerConfig) -> dict[str, pd.DataFrame]:
    with sqlite3.connect(db_path) as conn:
        products = pd.read_sql_query("SELECT * FROM products", conn)
        snapshots = pd.read_sql_query("SELECT * FROM price_snapshots", conn)
        daily = pd.read_sql_query("SELECT * FROM daily_summary", conn)

    if products.empty or snapshots.empty:
        return {
            "dashboard_group": _empty_dashboard(config),
            "dashboard_store": pd.DataFrame(columns=["store", "best_group", "best_price", "best_url"]),
            "current_best": _empty_current_best(),
            "candidates": _empty_candidates(),
            "price_log": _empty_price_log(),
            "daily": daily,
        }

    snapshots["checked_at"] = pd.to_datetime(snapshots["checked_at"], errors="coerce", utc=True)
    joined = snapshots.merge(
        products,
        left_on="product_id",
        right_on="id",
        suffixes=("_snapshot", "_product"),
    )
    joined = joined.sort_values(["product_id", "checked_at", "id_snapshot"])
    joined["previous_price"] = joined.groupby("product_id")["price"].shift(1)
    joined["delta_rub"] = joined["price"] - joined["previous_price"]
    joined["delta_percent"] = joined["delta_rub"] / joined["previous_price"]
    joined["checked_date"] = joined["checked_at"].dt.date.astype(str)

    latest_idx = joined.groupby("product_id")["checked_at"].idxmax()
    latest = joined.loc[latest_idx].copy()
    latest = latest.sort_values(["group_id", "store", "price"], na_position="last")

    in_stock = latest[(latest["in_stock"] == 1) & latest["price"].notna()].copy()
    if in_stock.empty:
        current_best = _empty_current_best()
    else:
        best_idx = in_stock.groupby(["group_id", "store"])["price"].idxmin()
        current_best = in_stock.loc[best_idx].copy()
        current_best = _shape_current_best(current_best, joined, config)

    dashboard_group, dashboard_store = _build_dashboard_frames(current_best, joined, config)
    candidates = _shape_candidates(latest)
    price_log = _shape_price_log(joined)

    return {
        "dashboard_group": dashboard_group,
        "dashboard_store": dashboard_store,
        "current_best": current_best,
        "candidates": candidates,
        "price_log": price_log,
        "daily": daily,
    }


def _shape_current_best(best: pd.DataFrame, joined: pd.DataFrame, config: TrackerConfig) -> pd.DataFrame:
    target_by_group = {group.id: group.target_price for group in config.groups}
    all_time_min = joined.groupby("group_id")["price"].min().to_dict()
    rows: list[dict[str, Any]] = []

    for _, row in best.sort_values(["group_id", "store", "price"]).iterrows():
        target = target_by_group.get(row["group_id"])
        previous = _previous_price(joined, int(row["product_id"]), row["checked_at"])
        rows.append(
            {
                "group_id": row["group_id"],
                "store": row["store"],
                "title": row["title"],
                "vendor": row.get("vendor"),
                "current_price": row["price"],
                "previous_price": previous,
                "delta_rub": None if pd.isna(previous) else row["price"] - previous,
                "delta_percent": None if pd.isna(previous) or previous == 0 else (row["price"] - previous) / previous,
                "all_time_min": all_time_min.get(row["group_id"]),
                "target_price": target,
                "status": status_for_price(row["price"], previous, target),
                "in_stock": bool(row["in_stock"]),
                "seller": row.get("seller"),
                "url": row.get("url"),
                "checked_at": _dt_to_string(row["checked_at"]),
            }
        )
    return pd.DataFrame(rows, columns=_empty_current_best().columns)


def _build_dashboard_frames(
    current_best: pd.DataFrame, joined: pd.DataFrame, config: TrackerConfig
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if current_best.empty:
        return _empty_dashboard(config), pd.DataFrame(columns=["store", "best_group", "best_price", "best_url"])

    group_rows: list[dict[str, Any]] = []
    target_by_group = {group.id: group.target_price for group in config.groups}
    display_by_group = {group.id: group.display_name for group in config.groups}
    daily_min = joined[joined["price"].notna()].groupby(["group_id", "checked_date"])["price"].min().reset_index()

    for group in config.groups:
        subset = current_best[current_best["group_id"] == group.id]
        if subset.empty:
            group_rows.append(_empty_dashboard_row(group.id, group.display_name, group.target_price))
            continue
        row = subset.loc[subset["current_price"].idxmin()]
        history = daily_min[daily_min["group_id"] == group.id].sort_values("checked_date")
        previous_day = None
        if len(history) >= 2:
            previous_day = float(history.iloc[-2]["price"])
        current = float(row["current_price"]) if pd.notna(row["current_price"]) else None
        delta = None if current is None or previous_day is None else current - previous_day
        delta_pct = None if delta is None or not previous_day else delta / previous_day
        group_rows.append(
            {
                "group_id": group.id,
                "name": display_by_group.get(group.id, group.id),
                "best_store": row["store"],
                "best_price": current,
                "previous_day_price": previous_day,
                "delta_rub": delta,
                "delta_percent": delta_pct,
                "all_time_min": joined[joined["group_id"] == group.id]["price"].min(),
                "target_price": target_by_group.get(group.id),
                "status": status_for_price(current, previous_day, target_by_group.get(group.id)),
                "best_url": row["url"],
                "checked_at": row["checked_at"],
            }
        )

    store_rows: list[dict[str, Any]] = []
    for store, subset in current_best.groupby("store"):
        row = subset.loc[subset["current_price"].idxmin()]
        store_rows.append(
            {
                "store": store,
                "best_group": row["group_id"],
                "best_price": row["current_price"],
                "best_url": row["url"],
            }
        )

    return pd.DataFrame(group_rows), pd.DataFrame(store_rows)


def _shape_candidates(latest: pd.DataFrame) -> pd.DataFrame:
    if latest.empty:
        return _empty_candidates()
    df = latest.copy()
    shaped = pd.DataFrame(
        {
            "group_id": df["group_id"],
            "store": df["store"],
            "title": df["title"],
            "vendor": df["vendor"],
            "price": df["price"],
            "old_price": df["old_price"],
            "in_stock": df["in_stock"].map(lambda value: bool(value)),
            "seller": df["seller"],
            "url": df["url"],
            "external_id": df["external_id"],
            "checked_at": df["checked_at"].map(_dt_to_string),
        }
    )
    return shaped.sort_values(["group_id", "store", "price"], na_position="last")


def _shape_price_log(joined: pd.DataFrame) -> pd.DataFrame:
    if joined.empty:
        return _empty_price_log()
    df = joined.copy()
    shaped = pd.DataFrame(
        {
            "checked_at": df["checked_at"].map(_dt_to_string),
            "store": df["store"],
            "group_id": df["group_id"],
            "title": df["title"],
            "vendor": df["vendor"],
            "price": df["price"],
            "previous_price": df["previous_price"],
            "delta_rub": df["delta_rub"],
            "delta_percent": df["delta_percent"],
            "in_stock": df["in_stock"].map(lambda value: bool(value)),
            "seller": df["seller"],
            "url": df["url"],
        }
    )
    return shaped.sort_values(["checked_at", "store", "group_id", "price"], na_position="last")


def write_dashboard(wb: Workbook, frames: dict[str, pd.DataFrame], config: TrackerConfig) -> None:
    ws = wb.create_sheet("Dashboard")
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:L1")
    ws["A1"] = "PC Parts Price Tracker"
    ws["A1"].fill = PatternFill("solid", fgColor=DARK)
    ws["A1"].font = Font(color=WHITE, bold=True, size=16)
    ws["A1"].alignment = Alignment(horizontal="center")

    latest = _latest_timestamp(frames["price_log"])
    ws["A3"] = "Дата последнего обновления"
    ws["B3"] = latest or "нет данных"
    ws["A4"] = "База SQLite"
    ws["B4"] = str(config.database_path)

    ws["A6"] = "Лучшие цены по группам"
    ws["A6"].font = Font(bold=True, color=WHITE)
    ws["A6"].fill = PatternFill("solid", fgColor=BLUE)
    write_dataframe(ws, frames["dashboard_group"], start_row=7, table_name="DashboardGroupTable")

    store_start = 7 + max(len(frames["dashboard_group"]), 1) + 4
    ws.cell(store_start, 1, "Лучшие цены по магазинам")
    ws.cell(store_start, 1).font = Font(bold=True, color=WHITE)
    ws.cell(store_start, 1).fill = PatternFill("solid", fgColor=BLUE)
    write_dataframe(ws, frames["dashboard_store"], start_row=store_start + 1, table_name="DashboardStoreTable")

    apply_delta_formatting(ws, "F", 8, 7 + max(len(frames["dashboard_group"]), 1))
    apply_delta_formatting(ws, "G", 8, 7 + max(len(frames["dashboard_group"]), 1))
    apply_status_formatting(ws, "J", 8, 7 + max(len(frames["dashboard_group"]), 1))
    apply_sheet_basics(ws)


def write_current_best(wb: Workbook, df: pd.DataFrame) -> None:
    ws = wb.create_sheet("Current_Best")
    write_dataframe(ws, df, table_name="CurrentBestTable")
    apply_delta_formatting(ws, "G", 2, max(len(df) + 1, 2))
    apply_delta_formatting(ws, "H", 2, max(len(df) + 1, 2))
    apply_status_formatting(ws, "K", 2, max(len(df) + 1, 2))
    apply_sheet_basics(ws)


def write_candidates(wb: Workbook, df: pd.DataFrame) -> None:
    ws = wb.create_sheet("Candidates")
    write_dataframe(ws, df, table_name="CandidatesTable")
    apply_sheet_basics(ws)


def write_price_log(wb: Workbook, df: pd.DataFrame) -> None:
    ws = wb.create_sheet("Price_Log")
    write_dataframe(ws, df, table_name="PriceLogTable")
    apply_delta_formatting(ws, "H", 2, max(len(df) + 1, 2))
    apply_delta_formatting(ws, "I", 2, max(len(df) + 1, 2))
    apply_sheet_basics(ws)


def write_settings(wb: Workbook, config: TrackerConfig) -> None:
    ws = wb.create_sheet("Settings")
    rows = [["Section", "Key", "Value", "Comment"]]
    rows.append(["Region", "city", config.region.get("city", ""), "Used when a store supports regional settings"])
    rows.append(["Region", "currency", config.region.get("currency", "RUB"), "Visual currency in exports"])
    rows.append(["Limits", "results_per_store", config.results_per_store, "Maximum accepted matches per group/store"])
    rows.append(["Request", "delay_seconds", config.request.delay_seconds, "Base delay between requests"])
    rows.append(["Request", "timeout_seconds", config.request.timeout_seconds, "HTTP timeout"])
    for store in config.stores:
        rows.append(["Store", store.id, "enabled" if store.enabled else "disabled", store.name])
    for group in config.groups:
        rows.append(["Group", group.id, group.display_name, f"target: {group.target_price}"])
        rows.append(["Aliases", group.id, ", ".join(group.aliases), "Search terms"])
        rows.append(["Filter", group.id, group.include_regex or "", "Required regex"])
    rows.append(["Global exclude", "terms", ", ".join(config.global_exclude), "Filtered from product titles"])

    for row in rows:
        ws.append(row)
    style_header(ws, 1, 1, len(rows[0]))
    add_table(ws, "A1:D" + str(len(rows)), "SettingsTable")
    apply_sheet_basics(ws)


def write_how_to_use(wb: Workbook) -> None:
    ws = wb.create_sheet("How_to_use")
    ws.sheet_view.showGridLines = False
    ws.merge_cells("A1:D1")
    ws["A1"] = "Как пользоваться PC Price Tracker"
    ws["A1"].fill = PatternFill("solid", fgColor=DARK)
    ws["A1"].font = Font(color=WHITE, bold=True, size=14)
    ws["A1"].alignment = Alignment(horizontal="center")
    steps = [
        "1. Создайте виртуальное окружение и установите зависимости: pip install -r requirements.txt",
        "2. Запустите сбор и экспорт: python -m pc_price_tracker run",
        "3. Меняйте группы, алиасы, магазины, лимиты и целевые цены в config.yml.",
        "4. Excel создается заново в output/pc_price_tracker_generated.xlsx, оригинальный файл-референс не изменяется.",
        "5. Для ежедневного запуска используйте run_price_tracker.bat в Windows Task Scheduler.",
        "6. Если магазин вернул защитную страницу или поменял верстку, ошибка попадет в лог, остальные магазины продолжат работу.",
    ]
    for row, text in enumerate(steps, start=3):
        ws.cell(row, 1, text)
        ws.cell(row, 1).alignment = Alignment(wrap_text=True, vertical="top")
    ws.column_dimensions["A"].width = 120


def write_dataframe(
    ws,
    df: pd.DataFrame,
    *,
    start_row: int = 1,
    start_col: int = 1,
    table_name: str | None = None,
) -> None:
    safe_df = df.copy()
    if safe_df.empty:
        safe_df = pd.DataFrame(columns=df.columns)

    headers = list(safe_df.columns)
    for col_offset, header in enumerate(headers):
        ws.cell(start_row, start_col + col_offset, header)
    style_header(ws, start_row, start_col, len(headers))

    for row_offset, (_, row) in enumerate(safe_df.iterrows(), start=1):
        for col_offset, value in enumerate(row.tolist()):
            cell = ws.cell(start_row + row_offset, start_col + col_offset, _excel_value(value))
            header = headers[col_offset]
            if header == "url" or header.endswith("_url"):
                if value:
                    cell.hyperlink = str(value)
                    cell.style = "Hyperlink"

    last_row = start_row + max(len(safe_df), 1)
    last_col = start_col + max(len(headers), 1) - 1
    if table_name and headers and len(safe_df) > 0:
        ref = f"{get_column_letter(start_col)}{start_row}:{get_column_letter(last_col)}{last_row}"
        add_table(ws, ref, table_name)

    format_columns(ws, headers, start_row + 1, last_row, start_col)


def style_header(ws, row: int, col: int, width: int) -> None:
    for offset in range(width):
        cell = ws.cell(row, col + offset)
        cell.fill = PatternFill("solid", fgColor=DARK)
        cell.font = Font(color=WHITE, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = Border(bottom=BORDER)


def add_table(ws, ref: str, name: str) -> None:
    table = Table(displayName=name, ref=ref)
    table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    ws.add_table(table)


def format_columns(ws, headers: list[str], first_row: int, last_row: int, start_col: int = 1) -> None:
    for index, header in enumerate(headers, start=start_col):
        letter = get_column_letter(index)
        width = min(max(len(header) + 2, 12), 48)
        for row in range(1, max(ws.max_row, 1) + 1):
            value = ws.cell(row, index).value
            if value is not None:
                width = min(max(width, len(str(value)) + 2), 64)
        ws.column_dimensions[letter].width = width

        if first_row <= last_row:
            for row in range(first_row, last_row + 1):
                cell = ws.cell(row, index)
                cell.alignment = Alignment(vertical="top", wrap_text=header in {"title", "url", "best_url"})
                if "percent" in header:
                    cell.number_format = "0.0%"
                elif "price" in header or header in {"delta_rub", "all_time_min"}:
                    cell.number_format = '#,##0 "₽"'


def apply_sheet_basics(ws) -> None:
    ws.freeze_panes = "A2"
    for row in ws.iter_rows():
        for cell in row:
            cell.border = Border(bottom=BORDER)
    ws.auto_filter.ref = ws.dimensions


def apply_delta_formatting(ws, column: str, first_row: int, last_row: int) -> None:
    if last_row < first_row:
        return
    rng = f"{column}{first_row}:{column}{last_row}"
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="lessThan", formula=["0"], font=Font(color=GREEN), fill=PatternFill("solid", fgColor=LIGHT_GREEN)),
    )
    ws.conditional_formatting.add(
        rng,
        CellIsRule(operator="greaterThan", formula=["0"], font=Font(color=RED), fill=PatternFill("solid", fgColor=LIGHT_RED)),
    )


def apply_status_formatting(ws, column: str, first_row: int, last_row: int) -> None:
    if last_row < first_row:
        return
    rng = f"{column}{first_row}:{column}{last_row}"
    ws.conditional_formatting.add(
        rng,
        FormulaRule(formula=[f'{column}{first_row}="ниже цели"'], font=Font(color=GREEN), fill=PatternFill("solid", fgColor=LIGHT_GREEN)),
    )
    ws.conditional_formatting.add(
        rng,
        FormulaRule(formula=[f'{column}{first_row}="подешевело"'], font=Font(color=GREEN), fill=PatternFill("solid", fgColor=LIGHT_GREEN)),
    )
    ws.conditional_formatting.add(
        rng,
        FormulaRule(formula=[f'{column}{first_row}="подорожало"'], font=Font(color=RED), fill=PatternFill("solid", fgColor=LIGHT_RED)),
    )
    ws.conditional_formatting.add(
        rng,
        FormulaRule(formula=[f'{column}{first_row}="нет данных"'], font=Font(color=AMBER), fill=PatternFill("solid", fgColor=LIGHT_GRAY)),
    )


def _previous_price(joined: pd.DataFrame, product_id: int, checked_at) -> float | None:
    history = joined[(joined["product_id"] == product_id) & (joined["checked_at"] < checked_at)]
    if history.empty:
        return None
    value = history.sort_values("checked_at").iloc[-1]["price"]
    return None if pd.isna(value) else float(value)


def _empty_current_best() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "group_id",
            "store",
            "title",
            "vendor",
            "current_price",
            "previous_price",
            "delta_rub",
            "delta_percent",
            "all_time_min",
            "target_price",
            "status",
            "in_stock",
            "seller",
            "url",
            "checked_at",
        ]
    )


def _empty_candidates() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "group_id",
            "store",
            "title",
            "vendor",
            "price",
            "old_price",
            "in_stock",
            "seller",
            "url",
            "external_id",
            "checked_at",
        ]
    )


def _empty_price_log() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "checked_at",
            "store",
            "group_id",
            "title",
            "vendor",
            "price",
            "previous_price",
            "delta_rub",
            "delta_percent",
            "in_stock",
            "seller",
            "url",
        ]
    )


def _empty_dashboard(config: TrackerConfig) -> pd.DataFrame:
    return pd.DataFrame(
        [
            _empty_dashboard_row(group.id, group.display_name, group.target_price)
            for group in config.groups
        ]
    )


def _empty_dashboard_row(group_id: str, name: str, target_price: float | None) -> dict[str, Any]:
    return {
        "group_id": group_id,
        "name": name,
        "best_store": "",
        "best_price": None,
        "previous_day_price": None,
        "delta_rub": None,
        "delta_percent": None,
        "all_time_min": None,
        "target_price": target_price,
        "status": "нет данных",
        "best_url": "",
        "checked_at": "",
    }


def _excel_value(value: Any) -> Any:
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    return value


def _dt_to_string(value: Any) -> str:
    if pd.isna(value):
        return ""
    try:
        return value.strftime("%Y-%m-%d %H:%M:%S")
    except AttributeError:
        return str(value)


def _latest_timestamp(price_log: pd.DataFrame) -> str | None:
    if price_log.empty or "checked_at" not in price_log:
        return None
    values = price_log["checked_at"].dropna()
    if values.empty:
        return None
    return str(values.max())
