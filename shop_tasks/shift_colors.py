"""Presentation-only shift colors keyed by stable IDs, not names or times."""

from html import escape
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap

PALETTE = (
    {"background": "#86bfff", "foreground": "#102b4e", "accent": "#0057c2"},
    {"background": "#ffd24d", "foreground": "#503500", "accent": "#9a5b00"},
    {"background": "#66cc88", "foreground": "#103d24", "accent": "#08783c"},
    {"background": "#f0e8ff", "foreground": "#513080", "accent": "#7c3aed"},
    {"background": "#e2f5f3", "foreground": "#175951", "accent": "#007f73"},
    {"background": "#fdebf1", "foreground": "#81304d", "accent": "#b83265"},
)
NEUTRAL = {"background": "#f0f2f5", "foreground": "#303846", "accent": "#64748b"}


def shift_style(shift_id):
    return PALETTE[(shift_id - 1) % len(PALETTE)] if shift_id else NEUTRAL


def shift_icon(shift_id):
    square = QPixmap(14, 14)
    square.fill(QColor(shift_style(shift_id)["accent"]))
    return QIcon(square)


def tint_shift_combo(combo):
    for index in range(combo.count()):
        style = shift_style(combo.itemData(index))
        combo.setItemIcon(index, shift_icon(combo.itemData(index)))
        combo.setItemData(
            index, QColor(style["background"]), Qt.ItemDataRole.BackgroundRole
        )
        combo.setItemData(
            index, QColor(style["foreground"]), Qt.ItemDataRole.ForegroundRole
        )
    style = shift_style(combo.currentData())
    combo.setStyleSheet(
        f"QComboBox {{ background: {style['background']}; color: {style['foreground']}; border: 2px solid {style['accent']}; padding: 3px; }} QComboBox QAbstractItemView {{ background: white; color: #202633; selection-background-color: #dbeafe; selection-color: #10233d; }}"
    )


def assignment_ids(occurrence):
    return (
        [occurrence["owner"]]
        if occurrence.get("owner")
        else occurrence["data"]["shifts"]
    )


def assignment_text(store, ids, at=None):
    if not ids:
        return "All shifts"
    names = {s["id"]: s["name"] for s in store.shifts(at)}
    for row in store.db.execute("SELECT id,name FROM shifts"):
        names.setdefault(row["id"], row["name"])
    return ", ".join(names.get(sid, f"Shift {sid}") for sid in dict.fromkeys(ids))


def paint_shift_row(table, row, shift_ids):
    unique = set(shift_ids)
    style = shift_style(next(iter(unique)) if len(unique) == 1 else None)
    for col in range(table.columnCount()):
        item = table.item(row, col)
        if item is not None:
            item.setBackground(QColor(style["background"]))
            item.setForeground(QColor(style["foreground"]))


def shift_legend_text(shifts):
    badges = []
    entries = [(shift["id"], shift["name"]) for shift in shifts]
    entries.append((None, "Gray = Multiple or all shifts"))
    for shift_id, name in entries:
        c = shift_style(shift_id)
        badges.append(
            f'<span style="background-color:{c["background"]};color:{c["foreground"]};"> &#9632; {escape(name)} </span>'
        )
    return "Shift colors: " + " &nbsp; ".join(badges)
