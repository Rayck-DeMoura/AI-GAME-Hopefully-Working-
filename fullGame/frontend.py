"""Launch the standalone Total Conquest desktop game frontend."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, simpledialog
from typing import Any, Callable

from databaseAndRules import SHOP_ITEMS, TROOP_CLASSES


WIDTH = 1360
HEIGHT = 850
WINDOW_WIDTH = 1496
WINDOW_HEIGHT = 935
ROWS = 40
COLUMNS = 40
TILE_WIDTH = 21
TILE_HEIGHT = 16
MAP_X = 44
MAP_Y = 151
MAP_WIDTH = COLUMNS * TILE_WIDTH
MAP_HEIGHT = ROWS * TILE_HEIGHT
CONTENT_Y_OFFSET = 20

COLORS = {
    "background": "#1a1511",
    "paper": "#332820",
    "paper_light": "#47372b",
    "wood": "#201711",
    "wood_light": "#684b31",
    "gold": "#bd9254",
    "ink": "#f0dfc0",
    "muted": "#c4a982",
    "grass": "#9fc76e",
    "grass_alt": "#94bd65",
    "forest": "#55784e",
    "water": "#67aac2",
    "mountain": "#b7ad91",
}

def _terrain_clusters(
    centers: tuple[tuple[int, int, int], ...],
) -> set[tuple[int, int]]:
    return {
        (row, column)
        for center_row, center_column, radius in centers
        for row in range(max(0, center_row - radius), min(ROWS, center_row + radius + 1))
        for column in range(max(0, center_column - radius), min(COLUMNS, center_column + radius + 1))
        if (row - center_row) ** 2 + (column - center_column) ** 2 <= radius**2
        and (row * 13 + column * 7) % 6 != 0
    }


FORESTS = _terrain_clusters(
    ((4, 7, 3), (7, 29, 4), (17, 15, 3), (21, 34, 3), (31, 8, 4), (34, 27, 4))
)
WATER = _terrain_clusters(
    ((5, 19, 2), (6, 21, 3), (23, 8, 2), (24, 10, 3), (29, 21, 2), (13, 35, 2))
)
MOUNTAINS = _terrain_clusters(
    ((3, 25, 3), (14, 8, 4), (16, 29, 3), (26, 13, 4), (35, 18, 3))
)


def _road_path(
    start: tuple[int, int], end: tuple[int, int],
) -> set[tuple[int, int]]:
    row, column = start
    end_row, end_column = end
    path = {(row, column)}
    while column != end_column:
        column += 1 if end_column > column else -1
        path.add((row, column))
    while row != end_row:
        row += 1 if end_row > row else -1
        path.add((row, column))
    return path


def _road_route(*waypoints: tuple[int, int]) -> set[tuple[int, int]]:
    route: set[tuple[int, int]] = set()
    for start, end in zip(waypoints, waypoints[1:]):
        route.update(_road_path(start, end))
    return route


ROADS: set[tuple[int, int]] = set()
for _route in (
    ((3, 19), (7, 19), (7, 25), (12, 25), (12, 16), (17, 16), (17, 19)),
    ((17, 19), (17, 25), (20, 25), (20, 34), (17, 34), (17, 35)),
    ((17, 19), (21, 19), (21, 13), (25, 13), (25, 8), (29, 8)),
    ((17, 19), (23, 19), (23, 23), (29, 23), (29, 17), (34, 17), (34, 19)),
    ((17, 16), (17, 10), (12, 10), (12, 5), (8, 5)),
):
    ROADS.update(_road_route(*_route))

PLAYERS = {
    (1, 1): ("A", "#2f7b76", "Green Reach"),
    (1, 38): ("B", "#6687c5", "Blue Realm"),
    (38, 1): ("G", "#a38a45", "Gold March"),
    (38, 38): ("R", "#ce7051", "Red Kingdom"),
}
SITES = {
    (3, 19): ("CITY", "⌂", "#b99247"),
    (34, 19): ("TOWN", "⌂", "#c5a65e"),
    (17, 35): ("RUINS", "▥", "#8f8067"),
    (29, 8): ("MINE", "⚒", "#756b59"),
    (17, 19): ("CAMP", "⚑", "#a76b43"),
}


class TotalConquestGame:
    """Draw and handle the desktop game's map, HUD, and action controls."""

    def __init__(
        self,
        root: tk.Tk,
        on_action: Callable[[dict[str, Any]], None] | None = None,
        on_end_turn: Callable[[], None] | None = None,
    ) -> None:
        self.root = root
        self.on_action = on_action
        self.on_end_turn = on_end_turn
        self.multiplayer = on_action is not None
        self.multiplayer_players: list[dict[str, Any]] = []
        self.local_player_id: int | None = None
        self.active_player_id: int | None = None
        self.turn = 4
        self.seconds_left = 120
        self._stopped = False
        self._tick_job: str | None = None
        self.selected_action = ""
        self.status_message = "Choose an action or select a map sector."
        self._vertical_offset = 0
        self._redraw_job: str | None = None

        root.title("Total Conquest")
        root.configure(bg=COLORS["wood"])
        root.geometry(f"{WINDOW_WIDTH}x{WINDOW_HEIGHT}")
        root.minsize(1232, 814)
        root.state("zoomed")

        self.canvas = tk.Canvas(
            root,
            bg=COLORS["background"],
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", self._on_resize)
        self.canvas.bind("<Button-1>", self._on_click)
        self._draw()
        self._tick_job = self.root.after(1000, self._tick)

    def stop(self) -> None:
        self._stopped = True
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None

    def _sx(self, x: float) -> float:
        return x * self.canvas.winfo_width() / WIDTH

    def _sy(self, y: float) -> float:
        return (y + self._vertical_offset) * self.canvas.winfo_height() / HEIGHT

    def _scale(self) -> float:
        return min(
            self.canvas.winfo_width() / WIDTH,
            self.canvas.winfo_height() / HEIGHT,
        )

    def _font_size(self, size: int) -> int:
        return max(9, round(size * self._scale() * 1.15))

    def _rect(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        fill: str,
        outline: str | None = None,
        width: int = 1,
        tags: tuple[str, ...] = (),
    ) -> int:
        return self.canvas.create_rectangle(
            self._sx(x1), self._sy(y1), self._sx(x2), self._sy(y2),
            fill=fill,
            outline=outline or fill,
            width=self._font_size(width),
            tags=tags,
        )

    def _text(
        self,
        x: float,
        y: float,
        text: str,
        size: int = 14,
        color: str = "#304239",
        bold: bool = False,
        anchor: str = "center",
        tags: tuple[str, ...] = (),
    ) -> int:
        return self.canvas.create_text(
            self._sx(x), self._sy(y),
            text=text,
            fill=color,
            font=("Georgia", self._font_size(size), "bold" if bold else "normal"),
            anchor=anchor,
            tags=tags,
        )

    def _draw(self) -> None:
        if self.canvas.winfo_width() < 10 or self.canvas.winfo_height() < 10:
            return
        self.canvas.delete("all")
        self._rect(0, 0, WIDTH, HEIGHT, "#211913")
        self._draw_battlefield_header()
        self._draw_header()
        self._vertical_offset = CONTENT_Y_OFFSET
        try:
            self._draw_map()
            self._draw_sidebar()
        finally:
            self._vertical_offset = 0
        self._text(30, 842, self.status_message, 11, "#d5c3a5", anchor="w")

    def update_multiplayer_state(self, match: dict[str, Any]) -> None:
        """Render the authoritative match snapshot supplied by the LAN server."""
        if not self.multiplayer:
            return
        players = match.get("players", [])
        if isinstance(players, list):
            self.multiplayer_players = [
                player
                for player in players
                if isinstance(player, dict) and isinstance(player.get("id"), int)
            ]
        local_id = match.get("local_player_id")
        if isinstance(local_id, int):
            self.local_player_id = local_id
        active_id = match.get("active_player_id")
        if isinstance(active_id, int):
            self.active_player_id = active_id
        turn = match.get("turn_number")
        if isinstance(turn, int) and turn > 0:
            self.turn = turn
        seconds = match.get("seconds_remaining")
        if isinstance(seconds, int):
            self.seconds_left = max(0, seconds)
        if match.get("game_over"):
            self.selected_action = ""
        self._draw()

    def show_notice(self, message: str) -> None:
        self.status_message = message
        self._draw()

    def _send_action(self, action: dict[str, Any], status: str) -> None:
        if self.on_action is not None:
            self.on_action(action)
        self.status_message = status
        self._draw()

    def _draw_header(self) -> None:
        self._rect(16, 37, 326, 97, "#17110d", "#a08055", 3)
        self._rect(22, 43, 320, 91, "#2b2119", "#58422d", 1)
        self.canvas.create_oval(
            self._sx(16), self._sy(39), self._sx(64), self._sy(87),
            fill="#d2a34f", outline="#f2d38a", width=self._font_size(3),
        )
        self.canvas.create_oval(
            self._sx(21), self._sy(44), self._sx(59), self._sy(82),
            fill="#9d3e32", outline="#47291d", width=self._font_size(2),
        )
        self._text(40, 63, "T", 25, "#f1d49a", True)
        self._text(75, 58, "TOTAL CONQUEST", 25, "#b18a57", True, "w")
        self._text(76, 80, "A realm of strategy", 13, "#e1c89d", anchor="w")

        self._rect(790, 42, 968, 92, "#17110d", "#a08055", 3)
        self._rect(797, 48, 961, 86, "#2b2119", "#58422d", 1)
        roman = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")
        self._text(879, 65, f"TURN {roman[(self.turn - 1) % len(roman)]}", 16, "#f0dfc0", True)
        self._rect(989, 42, 1111, 92, "#17110d", "#a08055", 3)
        self._rect(996, 48, 1104, 86, "#2b2119", "#58422d", 1)
        timer = f"{self.seconds_left // 60:02}:{self.seconds_left % 60:02}"
        self._text(1050, 65, timer, 16, "#f0dfc0", True)
        if self.multiplayer and self.active_player_id != self.local_player_id:
            end_fill, end_edge = "#51483c", "#74624b"
            end_text = "WAITING"
        else:
            end_fill, end_edge = "#9d7433", "#d0a956"
            end_text = "END TURN"
        self._rect(1123, 42, 1341, 92, end_fill, end_edge, 3,
                   tags=("end-turn",))
        self._rect(1130, 48, 1334, 86, end_fill, "#e0bc70", 1,
                   tags=("end-turn",))
        self._text(1232, 65, end_text, 16, "#fff0d6", True,
                   tags=("end-turn",))
        self._rect(0, 104, WIDTH, 110, "#bd9254")

    def _draw_battlefield_header(self) -> None:
        self._rect(0, 0, WIDTH, 112, "#715238")
        self.canvas.create_polygon(
            self._sx(0), self._sy(35),
            self._sx(62), self._sy(19),
            self._sx(127), self._sy(34),
            self._sx(205), self._sy(13),
            self._sx(294), self._sy(31),
            self._sx(371), self._sy(20),
            self._sx(472), self._sy(38),
            self._sx(570), self._sy(16),
            self._sx(687), self._sy(32),
            self._sx(798), self._sy(17),
            self._sx(914), self._sy(37),
            self._sx(1025), self._sy(18),
            self._sx(1153), self._sy(34),
            self._sx(1264), self._sy(13),
            self._sx(WIDTH), self._sy(35),
            self._sx(WIDTH), self._sy(112),
            self._sx(0), self._sy(112),
            fill="#493321", outline="",
        )
        self.canvas.create_polygon(
            self._sx(0), self._sy(54),
            self._sx(75), self._sy(34),
            self._sx(142), self._sy(51),
            self._sx(220), self._sy(28),
            self._sx(302), self._sy(55),
            self._sx(405), self._sy(38),
            self._sx(506), self._sy(56),
            self._sx(615), self._sy(31),
            self._sx(728), self._sy(52),
            self._sx(845), self._sy(36),
            self._sx(954), self._sy(57),
            self._sx(1070), self._sy(32),
            self._sx(1194), self._sy(55),
            self._sx(1304), self._sy(34),
            self._sx(WIDTH), self._sy(49),
            self._sx(WIDTH), self._sy(82),
            self._sx(0), self._sy(82),
            fill="#2a1d14", outline="",
        )
        for x, y, radius in (
            (18, 20, 2), (112, 14, 2), (365, 18, 2), (478, 11, 2),
            (707, 17, 2), (922, 12, 2), (1150, 19, 2), (1325, 14, 2),
        ):
            self.canvas.create_oval(
                self._sx(x - radius), self._sy(y - radius),
                self._sx(x + radius), self._sy(y + radius),
                fill="#d0a16b", outline="",
            )
        for x, base_y, height in (
            (72, 100, 34), (175, 100, 30), (280, 101, 38), (415, 101, 32),
            (510, 100, 36), (876, 101, 31), (976, 101, 37), (1086, 100, 33),
            (1220, 101, 39), (1303, 100, 31),
        ):
            self.canvas.create_oval(
                self._sx(x - 7), self._sy(base_y - height - 11),
                self._sx(x + 7), self._sy(base_y - height + 3),
                fill="#241a13", outline="#725438",
            )
            self.canvas.create_polygon(
                self._sx(x - 11), self._sy(base_y - height + 1),
                self._sx(x + 10), self._sy(base_y - height + 1),
                self._sx(x + 14), self._sy(base_y),
                self._sx(x + 13), self._sy(base_y + 5),
                self._sx(x - 14), self._sy(base_y + 5),
                self._sx(x - 14), self._sy(base_y),
                fill="#2b1f16", outline="#725438",
            )
            self.canvas.create_line(
                self._sx(x + 2), self._sy(base_y - height - 3),
                self._sx(x + 22), self._sy(base_y - height - 10),
                fill="#211710", width=self._font_size(3),
            )
        for x, y in ((81, 16), (401, 26), (920, 22), (1098, 14), (1260, 25)):
            self.canvas.create_line(
                self._sx(x), self._sy(y),
                self._sx(x + 8), self._sy(y - 4),
                self._sx(x + 17), self._sy(y),
                fill="#211710", width=self._font_size(2), smooth=True,
            )
        for x, y, radius in (
            (34, 30, 2), (156, 50, 3), (329, 12, 2), (440, 42, 2),
            (719, 12, 3), (884, 47, 2), (1044, 10, 2), (1215, 43, 3),
            (1340, 19, 2),
        ):
            self.canvas.create_oval(
                self._sx(x - radius), self._sy(y - radius),
                self._sx(x + radius), self._sy(y + radius),
                fill="#251a13", outline="#785a3a",
            )

    def _draw_action_menu(self) -> None:
        actions = (
            ("Attack", "⚔", "#771d1b", "#bb5b50", "Select which troops\nto attack with."),
            ("Move", "♞", "#174263", "#6493ad", "See how many\nsquares you can move."),
            ("Alliance", "🤝", "#315b35", "#76a06c", "Select a player to\npropose a truce with."),
            ("Forfeit", "⚑", "#493725", "#94734b", "Are you sure you\nwant to forfeit?"),
            ("Store", "🛒", "#79531e", "#c39a55", "Browse and purchase\nbuffs, weapons, troops."),
            ("Inventory", "▣", "#49305e", "#9a79b0", "View your deployments\nand weapons."),
        )
        card_width = 205
        gap = 16
        start_x = 22
        card_y = 132
        self.canvas.create_line(
            self._sx(680), self._sy(82), self._sx(680), self._sy(115),
            fill="#c7aa7b", width=self._font_size(3),
        )
        self.canvas.create_line(
            self._sx(start_x + card_width / 2),
            self._sy(116),
            self._sx(start_x + 5 * (card_width + gap) + card_width / 2),
            self._sy(116),
            fill="#c7aa7b", width=self._font_size(2),
        )
        for index, (action, icon, fill, border, description) in enumerate(actions):
            x = start_x + index * (card_width + gap)
            center_x = x + card_width / 2
            self.canvas.create_line(
                self._sx(center_x), self._sy(116),
                self._sx(center_x), self._sy(card_y - 4),
                fill="#c7aa7b", width=self._font_size(2),
                arrow=tk.LAST, arrowshape=(8, 9, 3),
            )
            tags = ("action", f"action:{action}")
            self._rect(x + 4, card_y + 5, x + card_width + 4, card_y + 103,
                       "#0d0907", tags=tags)
            self._rect(x, card_y, x + card_width, card_y + 98,
                       fill, border, 3, tags)
            self._rect(x + 4, card_y + 4, x + card_width - 4, card_y + 94,
                       fill, "#d1b17e", 1, tags)
            self._text(center_x, card_y + 38, icon, 31, "#f1dfbf", True, tags=tags)
            self._text(center_x, card_y + 76, action if action != "Alliance" else "Temp Truce",
                       17, "#f2e7d2", True, tags=tags)
            self._rect(x, 239, x + card_width, 286, "#241b15", "#75593b", 1)
            self._text(center_x, 262, description, 11, "#e0d2bb", tags=tags)

        self._draw_action_panels(start_x, 296, card_width, gap, 435)
        self._rect(501, 758, 859, 827, "#120e0b", "#9b7950", 3,
                   tags=("end-turn",))
        self._rect(507, 764, 853, 821, "#2b2119", "#58422d", 1,
                   tags=("end-turn",))
        self._text(680, 786, "Return to Your Turn", 17, "#f0dfc0", True,
                   tags=("end-turn",))
        self._text(680, 807, "(after completing your action)", 10, "#d6c3a3",
                   tags=("end-turn",))
        self.canvas.create_line(
            self._sx(40), self._sy(744), self._sx(40), self._sy(775),
            self._sx(482), self._sy(775), fill="#c7aa7b",
            width=self._font_size(2), smooth=True,
        )
        self.canvas.create_line(
            self._sx(1320), self._sy(744), self._sx(1320), self._sy(775),
            self._sx(878), self._sy(775), fill="#c7aa7b",
            width=self._font_size(2), smooth=True,
        )

    def _draw_action_panels(
        self, start_x: int, y: int, width: int, gap: int, height: int,
    ) -> None:
        panels = (
            ("Available to Attack", "#48251f"),
            ("Movement Range", "#203747"),
            ("Truce Proposal", "#263a27"),
            ("Forfeit Game", "#3f201d"),
            ("Store", "#403019"),
            ("Inventory", "#31263d"),
        )
        for index, (title, fill) in enumerate(panels):
            x = start_x + index * (width + gap)
            self._rect(x + 3, y + 5, x + width + 3, y + height + 5,
                       "#0d0907")
            self._rect(x, y, x + width, y + height, "#1c1713", "#80613f", 2)
            self._rect(x + 4, y + 4, x + width - 4, y + 34, fill, "#856543", 1)
            self._text(x + width / 2, y + 19, title, 12, "#eadbc0", True)
            self._rect(x + 8, y + 43, x + width - 8, y + height - 12,
                       "#110e0c", "#65503a", 1)

        self._draw_mini_map(start_x + 12, y + 52, 181, 176, False)
        self._text(start_x + width / 2, y + 239, "Available to Attack",
                   11, "#e3d2b3", True)
        for row, name, color in (
            (y + 264, "Infantry", "#bc4944"),
            (y + 291, "Cavalry", "#d27a55"),
            (y + 318, "Artillery", "#ab3938"),
        ):
            self.canvas.create_oval(
                self._sx(start_x + 27), self._sy(row - 8),
                self._sx(start_x + 43), self._sy(row + 8),
                fill=color, outline="#e7c99b",
            )
            self._text(start_x + 52, row, name, 10, "#e4d7c2", anchor="w")
        self._draw_small_button(start_x + 23, y + 378, width - 46,
                                "Confirm Attack", "#8e3932", "Attack")

        x = start_x + width + gap
        self._draw_mini_map(x + 12, y + 52, 181, 176, True)
        self._text(x + width / 2, y + 239, "Movement Range",
                   11, "#d8e1df", True)
        self._text(x + width / 2, y + 270, "3 squares", 10, "#d1c5ae")
        self._draw_small_button(x + 23, y + 378, width - 46,
                                "Confirm Move", "#355879", "Move")

        x = start_x + 2 * (width + gap)
        realms = (
            ("Red Empire", "#c74543"),
            ("Blue Federation", "#4d83b6"),
            ("Green Alliance", "#68a14b"),
            ("Yellow Dominion", "#d2b74e"),
        )
        for index, (name, color) in enumerate(realms):
            row_y = y + 88 + index * 49
            self.canvas.create_rectangle(
                self._sx(x + 16), self._sy(row_y - 16),
                self._sx(x + 33), self._sy(row_y + 1),
                fill=color, outline="#e7d6b8",
            )
            self._text(x + 43, row_y - 7, name, 10, "#eadfc9", anchor="w")
            self._rect(x + 15, row_y + 12, x + width - 15, row_y + 13,
                       "#4b3b2d")
        self._text(x + width / 2, y + 303, "Propose a temporary truce",
                   10, "#cbbd9e")
        self._draw_small_button(x + 23, y + 378, width - 46,
                                "Propose Truce", "#496c39", "Alliance")

        x = start_x + 3 * (width + gap)
        self._text(x + width / 2, y + 130, "☠", 42, "#c53337", True)
        self._text(x + width / 2, y + 180, "This will end\nthe game.", 13,
                   "#e34d4c", True)
        self._draw_small_button(x + 14, y + 284, 78, "Cancel", "#50483d", "Forfeit")
        self._draw_small_button(x + 104, y + 284, 78, "Confirm", "#87332d", "Forfeit")

        x = start_x + 4 * (width + gap)
        store_rows = (
            ("♟", "+1 Troop", "100 Gold"),
            ("⚒", "Artillery", "200 Gold"),
            ("✪", "Defense Boost", "150 Gold"),
        )
        for index, (icon, name, price) in enumerate(store_rows):
            row_y = y + 98 + index * 72
            self._text(x + 30, row_y + 8, icon, 19, "#d3b26e", True)
            self._text(x + 52, row_y, name, 10, "#e5d7bf", True, "w")
            self._text(x + 52, row_y + 20, price, 9, "#dfbd67", anchor="w")
            self._rect(x + 15, row_y + 36, x + width - 15, row_y + 37,
                       "#554331")
        self._draw_small_button(x + 23, y + 378, width - 46,
                                "Purchase", "#88632c", "Store")

        x = start_x + 5 * (width + gap)
        inventory_rows = (
            ("♟", "Infantry", "x12"),
            ("♜", "Tanks", "x4"),
            ("⚒", "Artillery", "x2"),
        )
        for index, (icon, name, count) in enumerate(inventory_rows):
            row_y = y + 111 + index * 83
            self._text(x + 37, row_y, icon, 21, "#c6aa79", True)
            self._text(x + 65, row_y - 4, name, 11, "#e5d7bf", True, "w")
            self._text(x + 65, row_y + 17, count, 10, "#c9b596", anchor="w")
            self._rect(x + 15, row_y + 34, x + width - 15, row_y + 35,
                       "#554331")
        self._draw_small_button(x + 23, y + 378, width - 46,
                                "Close", "#614778", "Inventory")

    def _draw_mini_map(
        self, x: int, y: int, width: int, height: int, movement: bool,
    ) -> None:
        sample_rows = 12
        sample_columns = 20
        cell_width = width / sample_columns
        cell_height = height / sample_rows
        for mini_row in range(sample_rows):
            for mini_column in range(sample_columns):
                row = mini_row * ROWS // sample_rows
                column = mini_column * COLUMNS // sample_columns
                coordinate = (row, column)
                color = COLORS["grass"] if (row + column) % 2 == 0 else "#759c50"
                if coordinate in WATER:
                    color = "#286584"
                elif coordinate in MOUNTAINS:
                    color = "#827966"
                elif coordinate in FORESTS:
                    color = "#426043"
                if movement and abs(row - 17) + abs(column - 19) <= 5:
                    color = "#2676a0"
                tag = f"sector:{row}:{column}"
                self._rect(
                    x + mini_column * cell_width, y + mini_row * cell_height,
                    x + (mini_column + 1) * cell_width,
                    y + (mini_row + 1) * cell_height,
                    color, "#243529", 1, (tag,),
                )
        for (row, column), (_, color, _) in PLAYERS.items():
            mini_row = min(sample_rows - 1, row * sample_rows // ROWS)
            mini_column = min(sample_columns - 1, column * sample_columns // COLUMNS)
            center_x = x + (mini_column + .5) * cell_width
            center_y = y + (mini_row + .5) * cell_height
            self.canvas.create_oval(
                self._sx(center_x - 5), self._sy(center_y - 5),
                self._sx(center_x + 5), self._sy(center_y + 5),
                fill=color, outline="#f2dfbd", width=self._font_size(1),
            )

    def _draw_small_button(
        self, x: int, y: int, width: int, label: str, color: str, action: str,
    ) -> None:
        tags = ("action", f"action:{action}")
        self._rect(x, y + 4, x + width, y + 34, "#090706", tags=tags)
        self._rect(x, y, x + width, y + 30, color, "#b28a5b", 2, tags=tags)
        self._text(x + width / 2, y + 15, label, 11, "#fff0d6", True, tags=tags)

    def _draw_map(self) -> None:
        self._rect(18, 96, 912, 818, "#17120f", COLORS["wood_light"], 3)
        self._rect(23, 101, 907, 813, "#c7b184", COLORS["gold"], 2)
        self._text(39, 120, "SECTOR MAP // GREEN REACH", 11, COLORS["ink"], True, "w")
        self._text(890, 120, "16 × 16 GRID" if self.multiplayer else "40 × 40 GRID",
                   10, COLORS["ink"], True, "e")

        for row in range(ROWS):
            for column in range(COLUMNS):
                self._draw_tile(row, column)
        self._draw_roads()
        if self.multiplayer:
            self._draw_multiplayer_sector_grid()
        self._draw_sites()
        self._draw_players()
        self._draw_compass()

    def _draw_multiplayer_sector_grid(self) -> None:
        for boundary in range(1, 16):
            x = MAP_X + boundary * MAP_WIDTH / 16
            y = MAP_Y + boundary * MAP_HEIGHT / 16
            self.canvas.create_line(
                self._sx(x), self._sy(MAP_Y),
                self._sx(x), self._sy(MAP_Y + MAP_HEIGHT),
                fill="#526744", width=self._font_size(1),
            )
            self.canvas.create_line(
                self._sx(MAP_X), self._sy(y),
                self._sx(MAP_X + MAP_WIDTH), self._sy(y),
                fill="#526744", width=self._font_size(1),
            )

    def _draw_tile(self, row: int, column: int) -> None:
        x = MAP_X + column * TILE_WIDTH
        y = MAP_Y + row * TILE_HEIGHT
        color = COLORS["grass_alt"] if (row + column) % 2 else COLORS["grass"]
        if (row, column) in WATER:
            color = COLORS["water"]
        elif (row, column) in MOUNTAINS:
            color = COLORS["mountain"]
        self._rect(x, y, x + TILE_WIDTH, y + TILE_HEIGHT, color, "#88aa68")

        if (row, column) in FORESTS:
            self._draw_tree(x, y, row, column)
        elif (row, column) in MOUNTAINS:
            self._draw_mountain(x, y)
        elif (row, column) in WATER:
            self._draw_water(x, y, row, column)

    def _draw_tree(self, x: int, y: int, row: int, column: int) -> None:
        offset = (row * 5 + column * 3) % 2
        self.canvas.create_polygon(
            self._sx(x + 1), self._sy(y + 14),
            self._sx(x + 10), self._sy(y + 1 + offset),
            self._sx(x + 20), self._sy(y + 14),
            fill=COLORS["forest"], outline="#456441",
        )

    def _draw_mountain(self, x: int, y: int) -> None:
        self.canvas.create_polygon(
            self._sx(x + 1), self._sy(y + 15),
            self._sx(x + 10), self._sy(y + 1),
            self._sx(x + 20), self._sy(y + 15),
            fill="#a69d88", outline="#938a76",
        )
        self.canvas.create_polygon(
            self._sx(x + 8), self._sy(y + 5),
            self._sx(x + 10), self._sy(y + 1),
            self._sx(x + 13), self._sy(y + 6),
            fill="#f1eee1", outline="",
        )

    def _draw_water(self, x: int, y: int, row: int, column: int) -> None:
        for offset in (5, 11):
            self.canvas.create_line(
                self._sx(x + 2), self._sy(y + offset + (row + column) % 2),
                self._sx(x + 19), self._sy(y + offset + (row + column) % 2),
                fill="#b9e0e7", width=self._font_size(1), smooth=True,
            )

    def _draw_roads(self) -> None:
        road_set = set(ROADS)
        directions = ((-1, 0), (1, 0), (0, -1), (0, 1))
        for row, column in ROADS:
            center_x = MAP_X + column * TILE_WIDTH + TILE_WIDTH / 2
            center_y = MAP_Y + row * TILE_HEIGHT + TILE_HEIGHT / 2
            for row_delta, column_delta in directions:
                if (row + row_delta, column + column_delta) in road_set:
                    self.canvas.create_line(
                        self._sx(center_x), self._sy(center_y),
                        self._sx(center_x + column_delta * TILE_WIDTH / 2),
                        self._sy(center_y + row_delta * TILE_HEIGHT / 2),
                        fill="#c6a674", width=self._font_size(2),
                    )

    def _draw_sites(self) -> None:
        for (row, column), (label, icon, color) in SITES.items():
            center_x = MAP_X + column * TILE_WIDTH + TILE_WIDTH / 2
            center_y = MAP_Y + row * TILE_HEIGHT + TILE_HEIGHT / 2
            radius_x = TILE_WIDTH * 0.43
            radius_y = TILE_HEIGHT * 0.43
            self.canvas.create_oval(
                self._sx(center_x - radius_x), self._sy(center_y - radius_y),
                self._sx(center_x + radius_x), self._sy(center_y + radius_y),
                fill=COLORS["wood"], outline="#f0d99f",
                width=self._font_size(2),
            )
            self._text(center_x, center_y, icon, 8, color, True)

    def _draw_players(self) -> None:
        if self.multiplayer:
            colors = ("#2f7b76", "#6687c5", "#a38a45", "#ce7051")
            for index, player in enumerate(self.multiplayer_players):
                position = player.get("pos")
                if (
                    not player.get("active", True)
                    or not isinstance(position, (list, tuple))
                    or len(position) != 2
                ):
                    continue
                board_row, board_column = position
                if not (
                    isinstance(board_row, int)
                    and isinstance(board_column, int)
                    and 0 <= board_row < 16
                    and 0 <= board_column < 16
                ):
                    continue
                row = min(ROWS - 1, ((2 * board_row + 1) * ROWS) // 32)
                column = min(COLUMNS - 1, ((2 * board_column + 1) * COLUMNS) // 32)
                center_x = MAP_X + column * TILE_WIDTH + TILE_WIDTH / 2
                center_y = MAP_Y + row * TILE_HEIGHT + TILE_HEIGHT / 2
                color = colors[index % len(colors)]
                radius_x = TILE_WIDTH * 0.43
                radius_y = TILE_HEIGHT * 0.45
                self.canvas.create_oval(
                    self._sx(center_x - radius_x), self._sy(center_y - radius_y),
                    self._sx(center_x + radius_x), self._sy(center_y + radius_y),
                    fill=color, outline="#fff7df", width=self._font_size(1),
                )
                label = str(player.get("id", "?"))
                troops = player.get("troops", "?")
                self._text(center_x, center_y, f"{label}\n{troops}", 6,
                           "#ffffff", True)
            return

        for (row, column), (initial, color, name) in PLAYERS.items():
            center_x = MAP_X + column * TILE_WIDTH + TILE_WIDTH / 2
            center_y = MAP_Y + row * TILE_HEIGHT + TILE_HEIGHT / 2
            radius_x = TILE_WIDTH * 0.4
            radius_y = TILE_HEIGHT * 0.4
            self.canvas.create_oval(
                self._sx(center_x - radius_x), self._sy(center_y - radius_y),
                self._sx(center_x + radius_x), self._sy(center_y + radius_y),
                fill=color, outline="#fff7df", width=self._font_size(1),
            )
            self.canvas.create_oval(
                self._sx(center_x - radius_x - 1), self._sy(center_y - radius_y - 1),
                self._sx(center_x + radius_x + 1), self._sy(center_y + radius_y + 1),
                outline=COLORS["gold"], width=self._font_size(1),
            )
            self._text(center_x, center_y, initial, 8, "#ffffff", True)

    def _draw_compass(self) -> None:
        x, y = 870, 164
        self.canvas.create_oval(
            self._sx(x - 20), self._sy(y - 20),
            self._sx(x + 20), self._sy(y + 20),
            fill=COLORS["paper_light"], outline="#859783",
        )
        self._text(x, y, "N", 10, COLORS["ink"], True)
        self.canvas.create_polygon(
            self._sx(x), self._sy(y - 14),
            self._sx(x - 5), self._sy(y + 5),
            self._sx(x), self._sy(y + 1),
            self._sx(x + 5), self._sy(y + 5),
            fill="#b65f4d", outline="",
        )

    def _draw_sidebar(self) -> None:
        self._rect(946, 112, 1345, 818, "#17120f")
        self._rect(941, 107, 1340, 813, COLORS["paper"], COLORS["gold"], 2)
        local_player = next(
            (
                player for player in self.multiplayer_players
                if player.get("id") == self.local_player_id
            ),
            None,
        ) if self.multiplayer else None
        kingdom_name = (
            str(local_player.get("name", "Your Kingdom"))
            if local_player else "Green Reach"
        )
        self._text(966, 138, "YOUR KINGDOM", 10, COLORS["muted"], True, "w")
        self._text(966, 171, kingdom_name, 18 if len(kingdom_name) > 14 else 22,
                   COLORS["ink"], True, "w")
        self._rect(966, 191, 1315, 192, "#c5aa78")

        for x in (966, 1081, 1196):
            self._rect(x, 203, x + 105, 249, "#45372b", "#876944")
        self._stat(966, str(local_player.get("troops", 0)) if local_player else "12", "UNITS")
        battle_power = (
            str(round(local_player.get("troops", 0) * local_player.get("equipment_bonus", 1.0)))
            if local_player else "84"
        )
        self._stat(1081, battle_power, "BATTLE POWER")
        self._stat(1196, str(len(self.multiplayer_players)) if self.multiplayer else "3",
                   "PLAYERS" if self.multiplayer else "CITIES")

        self._text(966, 273, "THE REALMS", 10, COLORS["muted"], True, "w")
        self._text(1315, 273, "TROOPS / BP", 8, COLORS["muted"], True, "e")
        if self.multiplayer:
            colors = ("#2f7b76", "#6687c5", "#a38a45", "#ce7051")
            for index, player in enumerate(self.multiplayer_players[:4]):
                active_suffix = "" if player.get("active", True) else " (OUT)"
                self._player_row(
                    966,
                    300 + index * 33,
                    colors[index % len(colors)],
                    str(player.get("name", player.get("id", "Player")))[:16]
                    + active_suffix,
                    f"{player.get('troops', '?')} troops",
                )
        else:
            self._player_row(966, 300, "#2f7b76", "You", "12 / 84 BP")
            self._player_row(966, 333, "#6687c5", "Blue Realm", "5-8 / ~43 BP")
            self._player_row(966, 366, "#a38a45", "Gold March", "3-6 / ~31 BP")
            self._player_row(966, 399, "#ce7051", "Red Kingdom", "4-7 / ~38 BP")
        self._text(966, 423, "Enemy troop counts are estimates.", 8, COLORS["muted"], anchor="w")

        self._rect(966, 440, 1315, 441, "#c5aa78")
        self._rect(966, 452, 1315, 523, "#45372b", "#876944")
        self._text(980, 465, "SELECTED ARMY", 9, COLORS["muted"], True, "w")
        if local_player:
            selected_stats = (
                f"Troops: {local_player.get('troops', 0)}  "
                f"Gold: {local_player.get('resources', 0)}"
            )
            equipment_stats = (
                f"Equipment x{local_player.get('equipment_bonus', 1.0):.2f}"
            )
        else:
            selected_stats = "Infantry x8    HP 10/10    BP 56"
            equipment_stats = "Square formation    Attack x1.0"
        self._text(980, 486, selected_stats, 10, COLORS["ink"], True, "w")
        self._text(980, 508, equipment_stats, 9, COLORS["muted"], anchor="w")

        self._text(966, 544, "EQUIPMENT", 9, COLORS["muted"], True, "w")
        self._text(1315, 544, "POSSIBLE RARITIES", 8, COLORS["muted"], True, "e")
        self._rect(966, 555, 1315, 606, "#45372b", "#876944")
        inventory = local_player.get("inventory", []) if local_player else []
        equipment_text = ", ".join(inventory[-2:]) if inventory else "No equipment earned yet"
        self._text(980, 571, equipment_text[:38], 10, COLORS["ink"], True, "w")
        self._text(980, 592, "Common  •  Rare  •  Epic  •  Legendary", 8, COLORS["muted"], True, "w")

        self._text(966, 628, "ACTIONS", 9, COLORS["muted"], True, "w")
        self._text(1315, 628, "ONE MOVE PER TURN", 8, COLORS["muted"], True, "e")
        buttons = (
            (966, 642, "Move", "#59734c"),
            (1143, 642, "Attack", "#a34d3d"),
            (966, 681, "Recruit", "#526d88"),
            (1143, 681, "Inventory", "#71604e"),
            (966, 720, "Alliance", "#5d7763"),
            (1143, 720, "Help", "#8c733f"),
            (966, 759, "Forfeit", "#8c4135"),
            (1143, 759, "Store", "#a17b36"),
        )
        for x, y, label, color in buttons:
            self._draw_action_button(x, y, label, color)

    def _stat(self, x: int, value: str, label: str) -> None:
        self._text(x + 8, 220, value, 18, "#334b3d", True, "w")
        self._text(x + 8, 239, label, 7, COLORS["muted"], True, "w")

    def _player_row(
        self, x: int, y: int, color: str, name: str, stats: str,
    ) -> None:
        self._rect(x, y - 13, 1315, y + 13, "#403228", "#584433")
        self.canvas.create_oval(
            self._sx(x + 5), self._sy(y - 7),
            self._sx(x + 19), self._sy(y + 7),
            fill=color, outline="",
        )
        self._text(x + 28, y, name, 11, COLORS["ink"], True, "w")
        self._text(1310, y, stats, 8, COLORS["muted"], anchor="e")

    def _draw_action_button(
        self, x: int, y: int, label: str, color: str,
    ) -> None:
        tags = ("action", f"action:{label}")
        icons = {
            "Move": "➤",
            "Attack": "⚔",
            "Recruit": "♟",
            "Inventory": "▣",
            "Alliance": "⚑",
            "Help": "?",
            "Forfeit": "✖",
            "Store": "♜",
        }
        self._rect(x, y + 5, x + 164, y + 38, "#110d0b", tags=tags)
        self._rect(x, y, x + 164, y + 34, color, "#c5a06b", 2, tags)
        self._rect(x + 3, y + 3, x + 161, y + 31, color, "#ffffff", 1, tags)
        self._text(x + 27, y + 17, icons[label], 17, "#f0d7a8", True, tags=tags)
        self._text(x + 96, y + 17, label, 12, "#fff3dd", True, tags=tags)

    def _on_click(self, event: tk.Event) -> None:
        x = event.x * WIDTH / max(1, self.canvas.winfo_width())
        y = event.y * HEIGHT / max(1, self.canvas.winfo_height())
        if 42 <= y <= 92 and x >= 1123:
            if self.multiplayer:
                if self.active_player_id != self.local_player_id:
                    self.show_notice("It is not your turn.")
                elif self.on_end_turn is not None:
                    self.active_player_id = None
                    self.on_end_turn()
                    self.show_notice("Ending your turn...")
                return
            self.turn += 1
            self.seconds_left = 120
            self.status_message = "Your turn has ended."
            self._draw()
            return

        current = self.canvas.find_withtag("current")
        if current:
            tags = self.canvas.gettags(current[-1])
            action_tag = next((tag for tag in tags if tag.startswith("action:")), None)
            if action_tag:
                self.selected_action = action_tag.split(":", 1)[1]
                if self.multiplayer:
                    self._handle_multiplayer_action(self.selected_action)
                    return
                self.status_message = f"{self.selected_action} selected."
                self._draw()
                return

        map_y = y - CONTENT_Y_OFFSET
        if MAP_X <= x < MAP_X + MAP_WIDTH and MAP_Y <= map_y < MAP_Y + MAP_HEIGHT:
            column = int((x - MAP_X) // TILE_WIDTH)
            row = int((map_y - MAP_Y) // TILE_HEIGHT)
            if self.multiplayer:
                if self.active_player_id != self.local_player_id:
                    self.show_notice("Wait for your turn before choosing an action.")
                    return
                board_row = min(15, row * 16 // ROWS)
                board_column = min(15, column * 16 // COLUMNS)
                if self.selected_action == "Move":
                    self._send_action(
                        {"action": "move", "position": [board_row, board_column]},
                        f"Move requested to sector {board_row + 1}-{board_column + 1}.",
                    )
                elif self.selected_action == "Attack":
                    target = next(
                        (
                            player for player in self.multiplayer_players
                            if player.get("id") != self.local_player_id
                            and player.get("active", True)
                            and player.get("pos") == [board_row, board_column]
                        ),
                        None,
                    )
                    if target is None:
                        self.show_notice("Select an opponent's position to attack.")
                        return
                    self._send_action(
                        {"action": "attack", "target_id": target["id"]},
                        f"Attack requested against {target.get('name', 'opponent')}.",
                    )
                elif self.selected_action == "Alliance":
                    target = next(
                        (
                            player for player in self.multiplayer_players
                            if player.get("id") != self.local_player_id
                            and player.get("active", True)
                            and player.get("pos") == [board_row, board_column]
                        ),
                        None,
                    )
                    if target is None:
                        self.show_notice(
                            "Select an active opponent's position to propose a truce."
                        )
                        return
                    self._send_action(
                        {"action": "alliance", "target_id": target["id"]},
                        f"Truce proposal sent to {target.get('name', 'opponent')}.",
                    )
                else:
                    self.show_notice(
                        "Choose Move, Attack, or Alliance, then select a map sector."
                    )
                self.selected_action = ""
                return
            if (row, column) in SITES:
                self.status_message = f"{SITES[(row, column)][0]} selected."
            elif (row, column) in PLAYERS:
                self.status_message = f"{PLAYERS[(row, column)][2]} selected."
            else:
                self.status_message = f"Sector {row + 1}-{column + 1} selected."
            self._draw()

    def _handle_multiplayer_action(self, action: str) -> None:
        if action not in {"Move", "Attack", "Alliance"}:
            self.selected_action = ""
        if action == "Help":
            messagebox.showinfo(
                "How to play",
                "Use Move or Attack, then select a map sector. Use Alliance and "
                "select an opponent to propose a five-minute truce. Recruit buys "
                "one troop class using its listed cost. Only the active player "
                "can act. Store purchases use your gold.",
                parent=self.root,
            )
        elif action == "Inventory":
            player = next(
                (
                    item for item in self.multiplayer_players
                    if item.get("id") == self.local_player_id
                ),
                {},
            )
            inventory = player.get("inventory", [])
            messagebox.showinfo(
                "Inventory",
                "\n".join(str(item) for item in inventory) if inventory
                else "Your inventory is empty.",
                parent=self.root,
            )
        elif action == "Store":
            options = "\n".join(
                f"{name} ({cost} gold)"
                for name, (cost, _) in SHOP_ITEMS.items()
            )
            item = simpledialog.askstring(
                "Store",
                f"Enter an item name:\n{options}",
                parent=self.root,
            )
            if item:
                self._send_action(
                    {"action": "shop", "item": item.strip()},
                    f"Purchase requested: {item.strip()}.",
                )
        elif action == "Recruit":
            options = "\n".join(
                f"{troop.name} ({troop.suggested_cost} gold, "
                f"+{troop.hp} troop strength)"
                for troop in TROOP_CLASSES.values()
            )
            troop_class_name = simpledialog.askstring(
                "Recruit Troops",
                f"Enter a troop class:\n{options}",
                parent=self.root,
            )
            if troop_class_name:
                troop_class_name = troop_class_name.strip()
                if troop_class_name not in TROOP_CLASSES:
                    self.show_notice("Choose a troop class from the list.")
                    return
                self._send_action(
                    {"action": "recruit", "troop_class": troop_class_name},
                    f"Recruitment requested: {troop_class_name}.",
                )
        elif action == "Forfeit":
            if messagebox.askyesno(
                "Forfeit match",
                "Are you sure you want to forfeit this match?",
                parent=self.root,
            ):
                self._send_action({"action": "forfeit"}, "Forfeit requested.")
        elif action == "Move":
            self.status_message = "Select an adjacent outlined sector to move to."
            self._draw()
        elif action == "Attack":
            self.status_message = "Select an opponent's position to attack."
            self._draw()
        elif action == "Alliance":
            self.status_message = (
                "Select an active opponent to propose a five-minute truce."
            )
            self._draw()

    def _tick(self) -> None:
        if self._stopped:
            return
        if not self.multiplayer:
            self.seconds_left = max(0, self.seconds_left - 1)
            if self.seconds_left == 0:
                self.turn += 1
                self.seconds_left = 120
                self.status_message = "Turn clock expired. A new turn has begun."
        self._draw()
        self._tick_job = self.root.after(1000, self._tick)

    def _on_resize(self, event: tk.Event) -> None:
        if event.widget is not self.canvas:
            return
        if self._redraw_job is not None:
            self.root.after_cancel(self._redraw_job)
        self._redraw_job = self.root.after(70, self._redraw_after_resize)

    def _redraw_after_resize(self) -> None:
        self._redraw_job = None
        self._draw()


def main() -> None:
    root = tk.Tk()
    TotalConquestGame(root)

    def confirm_close() -> None:
        if messagebox.askyesno(
            "Leave game",
            "Are you sure you want to leave?",
            parent=root,
        ):
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", confirm_close)
    root.mainloop()


if __name__ == "__main__":
    main()
