"""LAN multiplayer conquest game with room chat.

Run this file in IDLE (F5) to open the chat window. From a terminal, start a
room with ``python multiplayer.py host`` or join with
``python multiplayer.py join CODE``.
"""

import argparse
import hmac
import ipaddress
import json
import math
import queue
import secrets
import socket
import sys
import threading
import time
import tkinter as tk
from datetime import datetime, timezone
from pathlib import Path
from tkinter import messagebox, simpledialog
from typing import Any, BinaryIO, Callable, Optional

from databaseAndRules import (
    BOARD_SIZE as MAP_SIZE,
    MAX_MATCH_PLAYERS as MAX_PLAYERS,
    SHOP_ITEMS as GAME_SHOP_ITEMS,
    TROOP_CLASSES,
    TURN_DURATION_SECONDS,
    apply_turn_end,
    create_match_player,
    determine_winner,
    forfeit_player,
    is_adjacent_square,
    purchase_shop_item,
    recruit_troop,
    resolve_combat,
    validate_move,
)
from frontend import TotalConquestGame


DEFAULT_PORT = 5000
DISCOVERY_PORT = 5001
DISCOVERY_TIMEOUT = 5
MAX_PACKET_BYTES = 4096
MAX_NAME_LENGTH = 24
MAX_MESSAGE_LENGTH = 1000
TURN_TIME_LIMIT_SECONDS = TURN_DURATION_SECONDS
TRUCE_DURATION_SECONDS = 300
TRUCE_PROPOSAL_TIMEOUT_SECONDS = 60
RESULT_SCREEN_SECONDS = 20
REMATCH_VOTE_SECONDS = 5
ROOM_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
ROOM_CODE_LENGTH = 6


class TurnCycle:
    def __init__(
        self, players: list[tuple[int, str]], time_limit: int = 120
    ) -> None:
        if not players:
            raise ValueError("A match needs at least one player.")
        if time_limit <= 0:
            raise ValueError("Turn time limit must be positive.")
        self.players = list(players)
        self.index = 0
        self.turn_number = 1
        self.time_limit = time_limit
        self.deadline = time.monotonic() + time_limit

    @property
    def current_player(self) -> tuple[int, str]:
        return self.players[self.index]

    @property
    def seconds_remaining(self) -> int:
        return max(0, math.ceil(self.deadline - time.monotonic()))

    def advance(self, connected_player_ids: set[int]) -> Optional[tuple[int, str]]:
        for offset in range(1, len(self.players) + 1):
            next_index = (self.index + offset) % len(self.players)
            player = self.players[next_index]
            if player[0] in connected_player_ids:
                self.index = next_index
                self.turn_number += 1
                self.deadline = time.monotonic() + self.time_limit
                return player
        return None

    def remove_current(
        self, player_id: int, connected_player_ids: set[int]
    ) -> Optional[tuple[int, str]]:
        if self.current_player[0] != player_id:
            return self.current_player
        return self.advance(connected_player_ids)


class GameWindow:
    def __init__(
        self,
        parent: Any,
        tk: Any,
        local_player_id: Optional[int],
        match: dict[str, Any],
        on_end_turn: Callable[[], None],
        on_game_action: Callable[[dict[str, Any]], None],
        is_host: bool,
        on_end_match: Callable[[], None],
        on_save_results: Callable[[], None],
        on_play_again: Callable[[], None],
        on_close: Callable[[], None],
    ) -> None:
        self.tk = tk
        self.local_player_id = local_player_id
        self.on_end_turn = on_end_turn
        self.on_game_action = on_game_action
        self.is_host = is_host
        self.on_end_match = on_end_match
        self.on_save_results = on_save_results
        self.on_play_again = on_play_again
        self.on_close = on_close
        self.results_shown = False
        self.players: list[dict[str, Any]] = []
        self.game_state: list[dict[str, Any]] = []
        self.selected_action: Optional[str] = None
        self.current_player_id: Optional[int] = None
        self.turn_number = 0
        self.seconds_remaining = TURN_TIME_LIMIT_SECONDS

        self.window = tk.Toplevel(parent)
        self.window.title("Conquest Match")
        self.window.geometry("650x700")
        self.window.minsize(520, 600)
        self.window.protocol("WM_DELETE_WINDOW", self.window.withdraw)

        self.turn_status = tk.StringVar(value="Waiting for turn information...")
        tk.Label(
            self.window,
            textvariable=self.turn_status,
            font=("TkDefaultFont", 14, "bold"),
            pady=12,
        ).pack(fill="x")

        self.order_status = tk.StringVar()
        tk.Label(
            self.window, textvariable=self.order_status, wraplength=480, pady=6
        ).pack(fill="x", padx=12)

        self.timer_status = tk.StringVar(value="Time remaining: 02:00")
        tk.Label(
            self.window,
            textvariable=self.timer_status,
            font=("TkDefaultFont", 12, "bold"),
            pady=6,
        ).pack()

        self.game_content = tk.StringVar(value="Waiting for the host to start.")
        tk.Label(
            self.window,
            textvariable=self.game_content,
            justify="center",
            wraplength=610,
        ).pack(fill="x", padx=12, pady=(4, 6))

        self.board = tk.Canvas(
            self.window,
            width=MAP_SIZE * 26,
            height=MAP_SIZE * 26,
            highlightthickness=1,
            highlightbackground="#80613f",
        )
        self.board.pack(padx=8, pady=4)
        self.board.bind("<Button-1>", self._on_board_click)

        action_bar = tk.Frame(self.window)
        action_bar.pack(fill="x", padx=8, pady=4)
        self.move_button = tk.Button(
            action_bar, text="Move", command=lambda: self._select_action("move"),
            state="disabled",
        )
        self.move_button.pack(side="left", expand=True, fill="x", padx=3)
        self.attack_button = tk.Button(
            action_bar, text="Attack", command=lambda: self._select_action("attack"),
            state="disabled",
        )
        self.attack_button.pack(side="left", expand=True, fill="x", padx=3)
        self.shop_button = tk.Button(
            action_bar, text="Shop", command=self._shop, state="disabled",
        )
        self.shop_button.pack(side="left", expand=True, fill="x", padx=3)
        self.forfeit_button = tk.Button(
            action_bar, text="Forfeit", command=self._forfeit, state="disabled",
        )
        self.forfeit_button.pack(side="left", expand=True, fill="x", padx=3)
        self.game_actions = (
            self.move_button,
            self.attack_button,
            self.shop_button,
            self.forfeit_button,
        )

        self.end_turn_button = tk.Button(
            self.window,
            text="End Turn",
            command=self.on_end_turn,
            state="disabled",
        )
        self.end_turn_button.pack(pady=(0, 12))
        self.end_match_button = tk.Button(
            self.window,
            text="End Match",
            command=self.on_end_match,
        )
        self.save_results_button = tk.Button(
            self.window,
            text="Save Results",
            command=self.on_save_results,
        )
        self.play_again_button = tk.Button(
            self.window,
            text="Play Again",
            command=self.on_play_again,
        )
        if self.is_host:
            self.end_match_button.pack(pady=(0, 12))

        self.frontend_window = tk.Toplevel(parent)
        self.frontend_window.protocol(
            "WM_DELETE_WINDOW", self._confirm_close
        )
        self.frontend = TotalConquestGame(
            self.frontend_window,
            on_action=self._on_frontend_action,
            on_end_turn=self.on_end_turn,
        )
        self.window.withdraw()
        self.update_match(match)

    def _confirm_close(self) -> None:
        if messagebox.askyesno(
            "Leave game",
            "Are you sure you want to leave?",
            parent=self.frontend_window,
        ):
            self.on_close()

    def _on_frontend_action(self, action: dict[str, Any]) -> None:
        if self.results_shown:
            return
        self.on_game_action(action)

    def _update_frontend(self) -> None:
        self.frontend.update_multiplayer_state({
            "players": self.game_state,
            "local_player_id": self.local_player_id,
            "active_player_id": self.current_player_id,
            "turn_number": self.turn_number,
            "seconds_remaining": self.seconds_remaining,
        })

    def show_results(self, packet: dict[str, Any]) -> None:
        if self.results_shown:
            return
        self.results_shown = True
        self.frontend.stop()
        self.frontend_window.withdraw()
        self.window.deiconify()
        self.end_turn_button.configure(state="disabled")
        self.end_turn_button.pack_forget()
        self.end_match_button.pack_forget()
        self.save_results_button.pack(pady=(0, 12))
        self.play_again_button.pack(pady=(0, 12))

        results = packet.get("results", {})
        if not isinstance(results, dict):
            results = {}
        players = results.get("players", [])
        names = [
            str(player.get("username"))
            for player in players
            if isinstance(player, dict) and isinstance(player.get("username"), str)
        ] if isinstance(players, list) else []
        duration = max(0, int(results.get("duration_seconds", 0)))
        minutes, seconds = divmod(duration, 60)
        self.turn_status.set("Match results")
        self.game_content.set(
            f"Room code: {results.get('room_code', 'Unknown')}\n"
            "Players: " + (", ".join(names) or "None") + "\n"
            f"Turns completed: {results.get('turns_completed', 0)}\n"
            f"Match duration: {minutes:02}:{seconds:02}\n"
            f"Winner: {results.get('winner') or 'Match ended by the host'}."
        )
        self.order_status.set("Choose Save Results to save a copy.")
        self.result_deadline = time.monotonic() + RESULT_SCREEN_SECONDS
        self._update_result_countdown()

    def reset_for_rematch(self) -> None:
        self.results_shown = False
        self.window.withdraw()
        self.frontend.stop()
        self.frontend_window.destroy()
        self.play_again_button.pack_forget()

    def _update_result_countdown(self) -> None:
        remaining = max(0, math.ceil(self.result_deadline - time.monotonic()))
        minutes, seconds = divmod(remaining, 60)
        self.timer_status.set(f"Room closes in: {minutes:02}:{seconds:02}")
        if remaining:
            self.window.after(250, self._update_result_countdown)

    def update_match(self, match: dict[str, Any]) -> None:
        players = match.get("players", [])
        if isinstance(players, list):
            self.players = [
                player
                for player in players
                if isinstance(player, dict)
                and isinstance(player.get("id"), int)
                and isinstance(player.get("name"), str)
            ]
        game_state = match.get("game_state", [])
        if isinstance(game_state, list):
            self.update_game_state(game_state)
        self.update_turn(
            match.get("current_player_id"),
            match.get("turn_number", 1),
            match.get("seconds_remaining", 120),
        )
        self.frontend_window.deiconify()
        self.frontend_window.lift()

    def update_turn(
        self,
        player_id: Any,
        turn_number: Any,
        seconds_remaining: Any = 120,
        timed_out: bool = False,
        expired_player_name: Optional[str] = None,
    ) -> None:
        if (
            self.results_shown
            or not isinstance(turn_number, int)
            or turn_number < self.turn_number
        ):
            return
        self.turn_number = turn_number
        self.current_player_id = player_id if isinstance(player_id, int) else None
        names = [str(player["name"]) for player in self.players]
        self.order_status.set("Turn order: " + (" -> ".join(names) or "No players"))

        current_name = next(
            (
                str(player["name"])
                for player in self.players
                if player["id"] == self.current_player_id
            ),
            None,
        )
        if current_name is None:
            self.turn_status.set("No active player turn.")
        else:
            status = f"Turn {self.turn_number}: {current_name}'s turn"
            if timed_out and expired_player_name:
                status = f"Time expired for {expired_player_name}. {status}"
            self.turn_status.set(status)
        self.update_timer(seconds_remaining, turn_number)
        self._update_frontend()

        is_current_player = (
            self.local_player_id is not None
            and self.local_player_id == self.current_player_id
        )
        self.end_turn_button.configure(
            state="normal" if is_current_player else "disabled"
        )
        for button in self.game_actions:
            button.configure(state="normal" if is_current_player else "disabled")
        if self.local_player_id not in {player["id"] for player in self.players}:
            self.turn_status.set("You joined after the match started (observer).")
        self._draw_board()

    def update_game_state(self, players: list[dict[str, Any]]) -> None:
        self.game_state = [
            player
            for player in players
            if isinstance(player, dict) and isinstance(player.get("id"), int)
        ]
        summary = " | ".join(
            f"{player.get('name', player['id'])}: "
            f"{player.get('troops', '?')} troops, "
            f"{player.get('resources', '?')} gold"
            for player in self.game_state
        )
        self.game_content.set(summary or "Waiting for player state.")
        self._draw_board()
        self._update_frontend()

    def _draw_board(self) -> None:
        self.board.delete("all")
        tile_size = 26
        for row in range(MAP_SIZE):
            for column in range(MAP_SIZE):
                color = "#9fc76e" if (row + column) % 2 == 0 else "#94bd65"
                self.board.create_rectangle(
                    column * tile_size,
                    row * tile_size,
                    (column + 1) * tile_size,
                    (row + 1) * tile_size,
                    fill=color,
                    outline="#6b8c50",
                )
        for index, player in enumerate(self.game_state):
            position = player.get("pos")
            if (
                not player.get("active", True)
                or not isinstance(position, list)
                or len(position) != 2
            ):
                continue
            row, column = position
            if not (0 <= row < MAP_SIZE and 0 <= column < MAP_SIZE):
                continue
            x = (column + 0.5) * tile_size
            y = (row + 0.5) * tile_size
            radius = tile_size * 0.38
            color = ("#2f7b76", "#6687c5", "#a38a45", "#ce7051")[
                index % 4
            ]
            self.board.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=color, outline="#fff0d6", width=1,
            )
            troops = player.get("troops", "?")
            self.board.create_text(
                x, y, text=f"{player['id']}\n{troops}",
                fill="white", font=("TkDefaultFont", 7, "bold"),
            )

    def _select_action(self, action: str) -> None:
        self.selected_action = action
        self.game_content.set(
            f"Click an adjacent square to {action}."
            if action == "move"
            else "Click an adjacent opponent to attack."
        )

    def _on_board_click(self, event: Any) -> None:
        if self.selected_action is None:
            return
        tile_size = 26
        row = int(event.y // tile_size)
        column = int(event.x // tile_size)
        if not (0 <= row < MAP_SIZE and 0 <= column < MAP_SIZE):
            return
        if self.selected_action == "move":
            self.on_game_action(
                {"action": "move", "position": [row, column]}
            )
            self.game_content.set(f"Move requested to {row}, {column}.")
        elif self.selected_action == "attack":
            target = next(
                (
                    player
                    for player in self.game_state
                    if player["id"] != self.local_player_id
                    and player.get("active", True)
                    and player.get("pos") == [row, column]
                ),
                None,
            )
            if target is None:
                self.game_content.set("There is no opponent on that square.")
                return
            self.on_game_action(
                {"action": "attack", "target_id": target["id"]}
            )
            self.game_content.set(f"Attack requested against {target['name']}.")
        self.selected_action = None

    def _shop(self) -> None:
        item = simpledialog.askstring(
            "Shop",
            "Enter an item name:\n"
            + "\n".join(
                f"{name} ({cost} gold)"
                for name, (cost, _) in GAME_SHOP_ITEMS.items()
            ),
            parent=self.window,
        )
        if item is None:
            return
        self.on_game_action({"action": "shop", "item": item.strip()})

    def _forfeit(self) -> None:
        from tkinter import messagebox

        if messagebox.askyesno(
            "Forfeit match",
            "Are you sure you want to forfeit this match?",
            parent=self.window,
        ):
            self.on_game_action({"action": "forfeit"})
            self.turn_status.set("You forfeited the match.")
            for button in self.game_actions:
                button.configure(state="disabled")
            self.end_turn_button.configure(state="disabled")

    def update_timer(self, seconds_remaining: Any, turn_number: Any) -> None:
        if (
            self.results_shown
            or turn_number != self.turn_number
            or not isinstance(seconds_remaining, int)
        ):
            return
        minutes, seconds = divmod(max(0, seconds_remaining), 60)
        self.seconds_remaining = max(0, seconds_remaining)
        self.timer_status.set(f"Time remaining: {minutes:02}:{seconds:02}")
        self._update_frontend()

    def show_notice(self, message: str) -> None:
        self.frontend.show_notice(message)


def send_packet(connection: socket.socket, packet: dict) -> None:
    data = json.dumps(packet, ensure_ascii=False).encode("utf-8") + b"\n"
    connection.sendall(data)


def save_results_file(results: dict[str, Any], file_path: Path) -> None:
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def read_packet(reader: BinaryIO) -> Optional[dict]:
    line = reader.readline(MAX_PACKET_BYTES + 1)
    if not line:
        return None
    if len(line) > MAX_PACKET_BYTES or not line.endswith(b"\n"):
        raise ValueError("Message is too large or is missing its line ending.")

    packet = json.loads(line.decode("utf-8"))
    if not isinstance(packet, dict):
        raise ValueError("Expected a JSON object.")
    return packet


def validate_name(name: str) -> str:
    name = name.strip()
    if not name or len(name) > MAX_NAME_LENGTH:
        raise ValueError(f"Player names must be 1-{MAX_NAME_LENGTH} characters.")
    if any(ord(character) < 32 for character in name):
        raise ValueError("Player names cannot contain control characters.")
    return name


def normalize_room_code(code: str) -> str:
    normalized = code.replace("-", "").replace(" ", "").upper()
    if len(normalized) != ROOM_CODE_LENGTH or any(
        character not in ROOM_CODE_ALPHABET for character in normalized
    ):
        raise ValueError(f"Room codes must contain {ROOM_CODE_LENGTH} letters or numbers.")
    return normalized


class ClientPeer:
    def __init__(
        self, connection: socket.socket, name: str, is_host: bool, player_id: int
    ) -> None:
        self.connection = connection
        self.name = name
        self.is_host = is_host
        self.player_id = player_id
        self.send_lock = threading.Lock()

    def send(self, packet: dict) -> None:
        with self.send_lock:
            send_packet(self.connection, packet)


class ChatServer:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self.room_code = "".join(
            secrets.choice(ROOM_CODE_ALPHABET) for _ in range(ROOM_CODE_LENGTH)
        )
        self.stopping = threading.Event()
        self.clients_lock = threading.Lock()
        self.clients: dict[int, ClientPeer] = {}
        self.next_player_id = 1
        self.listener: Optional[socket.socket] = None
        self.discovery_socket: Optional[socket.socket] = None
        self.ready_event = threading.Event()
        self.host_token = secrets.token_hex(32)
        self.match_lock = threading.Lock()
        self.turn_cycle: Optional[TurnCycle] = None
        self.game_state: dict[int, dict[str, Any]] = {}
        self.truces: dict[tuple[int, int], float] = {}
        self.pending_truces: dict[str, tuple[int, int, float]] = {}
        self.game_winner: Optional[int] = None
        self.game_over = False
        self.turn_time_limit = TURN_TIME_LIMIT_SECONDS
        self.result_screen_seconds = RESULT_SCREEN_SECONDS
        self.match_finished = False
        self.match_started_at: Optional[float] = None
        self.rematch_votes: set[int] = set()
        self.rematch_timer_started = False
        self.rematch_room_started = False
        self.rematch_host_player_id: Optional[int] = None
        self.match_generation = 0

    def serve_forever(self, host_chat: bool = True) -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            self.listener = listener
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.host, self.port))
            listener.listen()
            listener.settimeout(0.5)
            self.port = listener.getsockname()[1]

            discovery = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                discovery.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                discovery.bind(("", DISCOVERY_PORT))
                discovery.settimeout(0.5)
                self.discovery_socket = discovery
                threading.Thread(
                    target=self._serve_discovery,
                    args=(discovery,),
                    daemon=True,
                ).start()

                self.ready_event.set()
                if host_chat:
                    print(f"Room code: {self.room_code}")
                    print("Share this code with players on the same local network.")
                    print(
                        f"Chat server ready on TCP port {self.port}. "
                        "Press Ctrl+C to stop."
                    )
                    threading.Thread(
                        target=self._run_host_chat, daemon=True
                    ).start()

                while not self.stopping.is_set():
                    try:
                        connection, _ = listener.accept()
                    except socket.timeout:
                        continue
                    except OSError:
                        if self.stopping.is_set():
                            break
                        raise
                    threading.Thread(
                        target=self._handle_client,
                        args=(connection,),
                        daemon=True,
                    ).start()
            finally:
                self.stop()
                discovery.close()
                self.discovery_socket = None
                self.listener = None

    def stop(self) -> None:
        self.stopping.set()
        for server_socket in (self.listener, self.discovery_socket):
            if server_socket is not None:
                try:
                    server_socket.close()
                except OSError:
                    pass
        with self.clients_lock:
            peers = list(self.clients.values())
            self.clients.clear()
        for peer in peers:
            try:
                peer.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            peer.connection.close()

    def _run_host_chat(self) -> None:
        name = prompt_for_name()
        if name is None:
            return
        try:
            connection = socket.create_connection(("127.0.0.1", self.port))
        except OSError as error:
            print(f"Could not connect the host to its room: {error}", file=sys.stderr)
            return
        run_chat_session(
            connection, name, self.room_code, host_token=self.host_token
        )

    def _serve_discovery(self, discovery: socket.socket) -> None:
        while not self.stopping.is_set():
            try:
                data, address = discovery.recvfrom(1024)
            except socket.timeout:
                continue
            except OSError:
                if self.stopping.is_set():
                    break
                raise

            try:
                request = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if (
                not isinstance(request, dict)
                or request.get("type") != "find_room"
                or request.get("code") != self.room_code
                or not isinstance(request.get("nonce"), str)
            ):
                continue

            response = {
                "type": "room",
                "code": self.room_code,
                "nonce": request["nonce"],
                "port": self.port,
            }
            try:
                discovery.sendto(json.dumps(response).encode("utf-8"), address)
            except OSError:
                if not self.stopping.is_set():
                    raise

    def _handle_client(self, connection: socket.socket) -> None:
        peer: Optional[ClientPeer] = None
        try:
            with connection:
                reader = connection.makefile("rb")
                with reader:
                    first_packet = read_packet(reader)
                    if first_packet is None or first_packet.get("type") != "join":
                        raise ValueError("The first message must identify the player.")
                    supplied_room_code = first_packet.get("room_code")
                    if (
                        supplied_room_code is not None
                        and supplied_room_code != self.room_code
                    ):
                        send_packet(
                            connection,
                            {"type": "error", "text": "Room code does not match this host."},
                        )
                        return
                    name_value = first_packet.get("name")
                    if not isinstance(name_value, str):
                        raise ValueError("A player name is required.")
                    name = validate_name(name_value)
                    token_value = first_packet.get("host_token")
                    is_host = (
                        isinstance(token_value, str)
                        and hmac.compare_digest(token_value, self.host_token)
                    )

                    with self.clients_lock:
                        if len(self.clients) >= MAX_PLAYERS:
                            peer = None
                        else:
                            peer = ClientPeer(
                                connection, name, is_host, self.next_player_id
                            )
                            self.next_player_id += 1
                            self.clients[id(peer)] = peer
                    if peer is None:
                        send_packet(
                            connection,
                            {
                                "type": "error",
                                "text": f"Room is full (maximum {MAX_PLAYERS} players).",
                            },
                        )
                        return

                    peer.send(
                        {
                            "type": "welcome",
                            "name": name,
                            "player_id": peer.player_id,
                        }
                    )
                    self._broadcast({"type": "system", "text": f"{name} joined."})
                    with self.match_lock:
                        if self.turn_cycle is not None:
                            peer.send(self._match_start_packet())

                    while not self.stopping.is_set():
                        packet = read_packet(reader)
                        if packet is None:
                            break
                        if (
                            self.match_finished
                            and packet.get("type") not in ("quit", "play_again")
                        ):
                            continue
                        if packet.get("type") == "chat":
                            text = packet.get("text")
                            if not isinstance(text, str):
                                raise ValueError("Chat messages must be text.")
                            text = text.strip()
                            if not text:
                                continue
                            if len(text) > MAX_MESSAGE_LENGTH:
                                raise ValueError(
                                    f"Messages must be at most {MAX_MESSAGE_LENGTH} characters."
                                )
                            self._broadcast(
                                {"type": "chat", "sender": name, "text": text}
                            )
                        elif packet.get("type") == "start_match":
                            if not peer.is_host:
                                peer.send(
                                    {
                                        "type": "error",
                                        "text": "Only the host can start the match.",
                                    }
                                )
                                continue
                            if not self.start_match():
                                peer.send(
                                    {
                                        "type": "error",
                                        "text": "A match needs at least one connected player.",
                                    }
                                )
                        elif packet.get("type") == "end_turn":
                            if not self.advance_turn(peer.player_id):
                                peer.send(
                                    {
                                        "type": "error",
                                        "text": "It is not your turn.",
                                    }
                                )
                        elif packet.get("type") == "game_action":
                            self.apply_game_action(peer, packet)
                        elif packet.get("type") == "truce_response":
                            self.handle_truce_response(peer, packet)
                        elif packet.get("type") == "end_match":
                            if not self.finish_match(peer):
                                continue
                        elif packet.get("type") == "play_again":
                            self.request_rematch(peer)
                        elif packet.get("type") == "quit":
                            break
                        else:
                            raise ValueError("Unknown message type.")
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            if not self.stopping.is_set() and not self.match_finished:
                try:
                    send_packet(connection, {"type": "error", "text": str(error)})
                except OSError:
                    pass
        finally:
            if peer is not None:
                self._remove_peer(peer)

    def start_match(self) -> bool:
        with self.match_lock:
            if self.turn_cycle is not None or self.stopping.is_set():
                return False
            with self.clients_lock:
                if self.rematch_room_started:
                    players = sorted(
                        (
                            client
                            for client in self.clients.values()
                            if client.player_id in self.rematch_votes
                        ),
                        key=lambda client: client.player_id,
                    )
                else:
                    players = sorted(
                        self.clients.values(), key=lambda client: client.player_id
                    )
            if not players:
                return False
            self.turn_cycle = TurnCycle(
                [(player.player_id, player.name) for player in players],
                time_limit=self.turn_time_limit,
            )
            corners = (
                (0, 0),
                (MAP_SIZE - 1, MAP_SIZE - 1),
                (0, MAP_SIZE - 1),
                (MAP_SIZE - 1, 0),
            )
            self.game_state = {
                player.player_id: create_match_player(
                    player.player_id, player.name, corners[index]
                )
                for index, player in enumerate(players)
            }
            self.truces.clear()
            self.pending_truces.clear()
            self.game_winner = None
            self.game_over = False
            self.match_started_at = time.monotonic()
            packet = self._match_start_packet()
        self._broadcast(packet)
        threading.Thread(target=self._run_turn_timer, daemon=True).start()
        return True

    def _match_start_packet(self) -> dict:
        cycle = self.turn_cycle
        if cycle is None:
            raise RuntimeError("The match has not started.")
        current_player_id, current_player_name = cycle.current_player
        return {
            "type": "match_start",
            "text": "Match started. Capture the map and defeat your opponents.",
            "players": [
                {"id": player_id, "name": name}
                for player_id, name in cycle.players
            ],
            "current_player_id": current_player_id,
            "current_player_name": current_player_name,
            "turn_number": cycle.turn_number,
            "seconds_remaining": cycle.seconds_remaining,
            "game_state": list(self.game_state.values()),
        }

    def apply_game_action(self, peer: ClientPeer, packet: dict) -> None:
        action = packet.get("action")
        error = ""
        game_ended = False
        skip_turn = False
        truce_proposal: Optional[tuple[ClientPeer, dict]] = None
        truce_events: list[dict] = []
        with self.match_lock:
            cycle = self.turn_cycle
            if cycle is None or self.match_finished or self.game_over:
                error = "There is no active match."
            elif cycle.current_player[0] != peer.player_id:
                error = "It is not your turn."
            else:
                player = self.game_state.get(peer.player_id)
                if player is None or not player["active"]:
                    error = "Your player is no longer active."
                elif action == "move":
                    position = packet.get("position")
                    occupied = {
                        tuple(other["pos"])
                        for other in self.game_state.values()
                        if other["active"] and other["id"] != peer.player_id
                    }
                    error = validate_move(
                        position,
                        tuple(player["pos"]),
                        occupied,
                        player["has_moved"],
                    ) or ""
                    if not error:
                        player["pos"] = position
                        player["has_moved"] = True
                elif action == "alliance":
                    target_id = packet.get("target_id")
                    target = self.game_state.get(target_id)
                    if (
                        type(target_id) is not int
                        or target is None
                        or not target["active"]
                        or target_id == peer.player_id
                    ):
                        error = "Choose an active opponent for the truce."
                    else:
                        pair = tuple(sorted((peer.player_id, target_id)))
                        now = time.monotonic()
                        if self.truces.get(pair, 0) > now:
                            error = "A truce is already active with that player."
                        elif any(
                            sender_id == peer.player_id and receiver_id == target_id
                            for sender_id, receiver_id, _ in self.pending_truces.values()
                        ):
                            error = "You already have a pending proposal to that player."
                        else:
                            with self.clients_lock:
                                target_peer = next(
                                    (
                                        client for client in self.clients.values()
                                        if client.player_id == target_id
                                    ),
                                    None,
                                )
                            if target_peer is None:
                                error = "That player is no longer connected."
                            else:
                                proposal_id = secrets.token_urlsafe(12)
                                self.pending_truces[proposal_id] = (
                                    peer.player_id,
                                    target_id,
                                    now + TRUCE_PROPOSAL_TIMEOUT_SECONDS,
                                )
                                truce_proposal = (
                                    target_peer,
                                    {
                                        "type": "truce_proposal",
                                        "proposal_id": proposal_id,
                                        "from_id": peer.player_id,
                                        "from_name": peer.name,
                                        "duration_seconds": TRUCE_DURATION_SECONDS,
                                    },
                                )
                elif action == "attack":
                    target_id = packet.get("target_id")
                    defender = self.game_state.get(target_id)
                    if (
                        type(target_id) is not int
                        or defender is None
                        or not defender["active"]
                        or target_id == peer.player_id
                    ):
                        error = "Choose an active opponent."
                    elif player["has_attacked"]:
                        error = "You have already attacked this turn."
                    elif not is_adjacent_square(
                        tuple(player["pos"]), tuple(defender["pos"])
                    ):
                        error = "The opponent is not adjacent."
                    else:
                        pair = tuple(sorted((peer.player_id, target_id)))
                        truce_expiry = self.truces.pop(pair, None)
                        if truce_expiry is not None and truce_expiry > time.monotonic():
                            truce_events.append(
                                {
                                    "type": "truce_broken",
                                    "breaker": peer.player_id,
                                    "victim": target_id,
                                }
                            )
                        result = resolve_combat(
                            peer.player_id,
                            player["troops"],
                            player["equipment_bonus"],
                            defender["troops"],
                            defender["equipment_bonus"],
                        )
                        defender["troops"] = result.defender_remaining
                        player["troops"] = result.attacker_remaining
                        player["has_attacked"] = True
                        if defender["troops"] == 0:
                            defender["active"] = False
                            player["pos"] = defender["pos"]
                        if player["troops"] == 0:
                            player["active"] = False
                        active_players = [
                            player_id
                            for player_id, game_player in self.game_state.items()
                            if game_player["active"]
                        ]
                        winner_id = determine_winner(active_players)
                        if len(active_players) <= 1:
                            self.game_winner = winner_id
                            self.game_over = True
                            self.match_finished = True
                            game_ended = True
                        else:
                            skip_turn = not player["active"]
                elif action == "shop":
                    item_name = packet.get("item")
                    error = purchase_shop_item(player, item_name) or ""
                elif action == "recruit":
                    error = recruit_troop(player, packet.get("troop_class")) or ""
                elif action == "forfeit":
                    forfeit_player(player)
                    active_players = [
                        player_id
                        for player_id, game_player in self.game_state.items()
                        if game_player["active"]
                    ]
                    winner_id = determine_winner(active_players)
                    if winner_id is not None:
                        self.game_winner = winner_id
                        self.game_over = True
                        self.match_finished = True
                        game_ended = True
                    elif not active_players:
                        self.game_over = True
                        self.match_finished = True
                        game_ended = True
                else:
                    error = "Unknown game action."

        if error:
            peer.send({"type": "error", "text": error})
            return
        if truce_proposal is not None:
            target_peer, proposal_packet = truce_proposal
            try:
                target_peer.send(proposal_packet)
            except OSError:
                self._remove_peer(target_peer)
                peer.send(
                    {"type": "error", "text": "Could not deliver the truce proposal."}
                )
                return
        for event in truce_events:
            self._broadcast(event)
        if (action == "forfeit" or skip_turn) and not game_ended:
            self.advance_turn(peer.player_id)
            return
        self._broadcast_game_state()
        if game_ended:
            self._finish_game()
            self._broadcast(
                {
                    "type": "game_over",
                    "winner": self.game_winner,
                    "winner_name": (
                        self.game_state[self.game_winner]["name"]
                        if self.game_winner in self.game_state
                        else "No one"
                    ),
                }
            )

    def handle_truce_response(self, peer: ClientPeer, packet: dict) -> None:
        proposal_id = packet.get("proposal_id")
        accepted = packet.get("accepted")
        if not isinstance(proposal_id, str) or type(accepted) is not bool:
            peer.send({"type": "error", "text": "Invalid truce response."})
            return

        error = ""
        expired_sender: Optional[int] = None
        accepted_event: Optional[dict] = None
        declined_sender: Optional[int] = None
        with self.match_lock:
            proposal = self.pending_truces.get(proposal_id)
            if proposal is None or proposal[1] != peer.player_id:
                error = "That truce proposal is no longer available."
            else:
                sender_id, target_id, expires_at = proposal
                del self.pending_truces[proposal_id]
                if time.monotonic() >= expires_at:
                    expired_sender = sender_id
                    error = "That truce proposal has expired."
                elif accepted:
                    pair = tuple(sorted((sender_id, target_id)))
                    self.truces[pair] = time.monotonic() + TRUCE_DURATION_SECONDS
                    accepted_event = {
                        "type": "truce_established",
                        "players": list(pair),
                        "duration_seconds": TRUCE_DURATION_SECONDS,
                    }
                else:
                    declined_sender = sender_id

        if expired_sender is not None:
            self._send_to_player(
                expired_sender,
                {"type": "truce_proposal_expired", "by": peer.name},
            )
        if error:
            peer.send({"type": "error", "text": error})
        elif accepted_event is not None:
            self._broadcast(accepted_event)
        elif declined_sender is not None:
            self._send_to_player(
                declined_sender,
                {"type": "truce_declined", "by": peer.name},
            )

    def _game_state_packet(self) -> dict:
        with self.match_lock:
            return {
                "type": "game_state",
                "players": [
                    dict(player, pos=list(player["pos"]))
                    for player in self.game_state.values()
                ],
            }

    def _broadcast_game_state(self) -> None:
        if self.turn_cycle is not None:
            self._broadcast(self._game_state_packet())

    def _finish_game(self) -> None:
        with self.match_lock:
            cycle = self.turn_cycle
            if cycle is None:
                return
            started_at = self.match_started_at or time.monotonic()
            self.match_generation += 1
            match_generation = self.match_generation
            self.rematch_votes.clear()
            self.rematch_timer_started = False
            self.rematch_room_started = False
            self.rematch_host_player_id = None
            results = {
                "room_code": self.room_code,
                "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "players": [
                    {"player_id": player_id, "username": name}
                    for player_id, name in cycle.players
                ],
                "turns_completed": max(0, cycle.turn_number - 1),
                "duration_seconds": round(time.monotonic() - started_at, 1),
                "winner": (
                    self.game_state[self.game_winner]["name"]
                    if self.game_winner in self.game_state
                    else None
                ),
            }
        self._broadcast(
            {"type": "results", "results": results, "screen_seconds": self.result_screen_seconds}
        )
        threading.Thread(
            target=self._close_after_results,
            args=(match_generation,),
            daemon=True,
        ).start()

    def advance_turn(
        self,
        player_id: int,
        expected_turn_number: Optional[int] = None,
        timed_out: bool = False,
    ) -> bool:
        game_ended = False
        with self.match_lock:
            cycle = self.turn_cycle
            if (
                cycle is None
                or cycle.current_player[0] != player_id
                or self.match_finished
                or self.stopping.is_set()
                or (
                    expected_turn_number is not None
                    and cycle.turn_number != expected_turn_number
                )
            ):
                return False
            expired_player_name = cycle.current_player[1]
            ended_state = self.game_state.get(player_id)
            if ended_state is not None:
                apply_turn_end(ended_state, timed_out=timed_out)
            active_players = [
                active_id
                for active_id, state in self.game_state.items()
                if state["active"]
            ]
            winner_id = determine_winner(active_players)
            if len(active_players) <= 1:
                self.game_winner = winner_id
                self.game_over = True
                self.match_finished = True
                game_ended = True
            if game_ended:
                packet = None
            else:
                with self.clients_lock:
                    connected_ids = {
                        client.player_id
                        for client in self.clients.values()
                        if self.game_state.get(client.player_id, {}).get("active", True)
                    }
                if cycle.advance(connected_ids) is None:
                    return False
                packet = self._turn_update_packet()
                packet["timed_out"] = timed_out
                if timed_out:
                    packet["expired_player_name"] = expired_player_name
                next_state = self.game_state.get(cycle.current_player[0])
                if next_state is not None:
                    next_state["has_moved"] = False
                    next_state["has_attacked"] = False
        if game_ended:
            self._broadcast_game_state()
            self._finish_game()
            self._broadcast(
                {
                    "type": "game_over",
                    "winner": self.game_winner,
                    "winner_name": (
                        self.game_state[self.game_winner]["name"]
                        if self.game_winner in self.game_state
                        else "No one"
                    ),
                }
            )
            return True
        self._broadcast(packet)
        self._broadcast_game_state()
        return True

    def _run_turn_timer(self) -> None:
        last_notified: Optional[tuple[int, int]] = None
        while not self.stopping.wait(0.1):
            now = time.monotonic()
            expired_truces: list[tuple[int, int]] = []
            expired_proposals: list[tuple[int, int]] = []
            with self.match_lock:
                if self.match_finished:
                    continue
                expired_truces = [
                    pair for pair, expires_at in self.truces.items()
                    if expires_at <= now
                ]
                for pair in expired_truces:
                    del self.truces[pair]
                expired_proposals = [
                    (sender_id, target_id)
                    for sender_id, target_id, expires_at
                    in self.pending_truces.values()
                    if expires_at <= now
                ]
                self.pending_truces = {
                    proposal_id: proposal
                    for proposal_id, proposal in self.pending_truces.items()
                    if proposal[2] > now
                }
                cycle = self.turn_cycle
                if cycle is None:
                    return
                player_id, _ = cycle.current_player
                turn_number = cycle.turn_number
                seconds_remaining = cycle.seconds_remaining

            for pair in expired_truces:
                self._broadcast({"type": "truce_expired", "players": list(pair)})
            for sender_id, target_id in expired_proposals:
                self._send_to_player(
                    sender_id,
                    {"type": "truce_proposal_expired", "by": target_id},
                )

            if seconds_remaining <= 0:
                if self.advance_turn(
                    player_id,
                    expected_turn_number=turn_number,
                    timed_out=True,
                ):
                    last_notified = None
                continue

            notification = (turn_number, seconds_remaining)
            if notification != last_notified:
                self._broadcast(
                    {
                        "type": "timer_update",
                        "turn_number": turn_number,
                        "seconds_remaining": seconds_remaining,
                    }
                )
                last_notified = notification

    def finish_match(self, peer: ClientPeer) -> bool:
        if not peer.is_host:
            peer.send({"type": "error", "text": "Only the host can end the match."})
            return False

        with self.match_lock:
            cycle = self.turn_cycle
            if cycle is None:
                error = "The match has not started."
            elif self.match_finished:
                error = "The match has already ended."
            else:
                self.match_finished = True
                error = ""
                started_at = self.match_started_at or time.monotonic()
                self.match_generation += 1
                match_generation = self.match_generation
                self.rematch_votes.clear()
                self.rematch_timer_started = False
                self.rematch_room_started = False
                self.rematch_host_player_id = None
                players = [
                    {"player_id": player_id, "username": name}
                    for player_id, name in cycle.players
                ]
                results = {
                    "room_code": self.room_code,
                    "finished_at": datetime.now(timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                    "players": players,
                    "turns_completed": max(0, cycle.turn_number - 1),
                    "duration_seconds": round(time.monotonic() - started_at, 1),
                    "winner": (
                        self.game_state[self.game_winner]["name"]
                        if self.game_winner in self.game_state
                        else None
                    ),
                }

        if error:
            peer.send({"type": "error", "text": error})
            return False

        result_packet = {
            "type": "results",
            "results": results,
            "screen_seconds": self.result_screen_seconds,
        }
        self._broadcast(result_packet)
        threading.Thread(
            target=self._close_after_results,
            args=(match_generation,),
            daemon=True,
        ).start()
        return True

    def _close_after_results(self, match_generation: int) -> None:
        if not self.stopping.wait(self.result_screen_seconds):
            if (
                self.match_generation == match_generation
                and not self.rematch_room_started
            ):
                self.stop()

    def request_rematch(self, peer: ClientPeer) -> None:
        with self.match_lock:
            if not self.match_finished and not self.rematch_room_started:
                peer.send(
                    {
                        "type": "error",
                        "text": "A rematch room cannot be created from this match.",
                    }
                )
                return
            self.rematch_votes.add(peer.player_id)
            if self.match_finished and self.rematch_host_player_id is None:
                self.rematch_host_player_id = peer.player_id
            votes = set(self.rematch_votes)
            create_room = not self.rematch_room_started
            if create_room:
                self.rematch_room_started = False

        with self.clients_lock:
            voter_names = [
                client.name
                for client in self.clients.values()
                if client.player_id in votes
            ]
        peer.send(
            {
                "type": "rematch_status",
                "voted_names": voter_names,
                "seconds_remaining": REMATCH_VOTE_SECONDS,
            }
        )
        self._broadcast(
            {
                "type": "rematch_status",
                "voted_names": voter_names,
                "seconds_remaining": 0,
            }
        )
        if create_room:
            if self._create_rematch_room():
                return
        self._send_rematch_room(peer)

    def _create_rematch_room(self) -> bool:
        with self.match_lock:
            if self.rematch_room_started:
                return False
            with self.clients_lock:
                voters = [
                    client
                    for client in self.clients.values()
                    if client.player_id in self.rematch_votes
                ]
            if not voters:
                return False
            voter_ids = {voter.player_id for voter in voters}
            if self.rematch_host_player_id not in voter_ids:
                self.rematch_host_player_id = min(voter_ids)
            host_player_id = self.rematch_host_player_id
            with self.clients_lock:
                for client in self.clients.values():
                    client.is_host = client.player_id == host_player_id
            self.host_token = secrets.token_hex(32)

            self.room_code = "".join(
                secrets.choice(ROOM_CODE_ALPHABET)
                for _ in range(ROOM_CODE_LENGTH)
            )
            self.turn_cycle = None
            self.match_finished = False
            self.match_started_at = None
            self.rematch_room_started = True
            player_packet = [
                {"id": player.player_id, "name": player.name}
                for player in sorted(voters, key=lambda client: client.player_id)
            ]

        rematch_packet = {
            "type": "rematch_room",
            "room_code": self.room_code,
            "players": player_packet,
            "host_player_id": host_player_id,
        }
        for voter in voters:
            try:
                voter.send(rematch_packet)
            except OSError:
                pass
        return True

    def _send_rematch_room(self, peer: ClientPeer) -> None:
        with self.match_lock:
            host_player_id = self.rematch_host_player_id
            room_code = self.room_code
            votes = set(self.rematch_votes)
        with self.clients_lock:
            rematch_players = [
                {"id": client.player_id, "name": client.name}
                for client in sorted(
                    (
                        client
                        for client in self.clients.values()
                        if client.player_id in votes
                    ),
                    key=lambda client: client.player_id,
                )
            ]
        peer.send(
            {
                "type": "rematch_room",
                "room_code": room_code,
                "players": rematch_players,
                "host_player_id": host_player_id,
            }
        )

    def _turn_update_packet(self) -> dict:
        cycle = self.turn_cycle
        if cycle is None:
            raise RuntimeError("The match has not started.")
        current_player_id, current_player_name = cycle.current_player
        return {
            "type": "turn_update",
            "current_player_id": current_player_id,
            "current_player_name": current_player_name,
            "turn_number": cycle.turn_number,
            "seconds_remaining": cycle.seconds_remaining,
        }

    def _broadcast(self, packet: dict) -> None:
        with self.clients_lock:
            peers = list(self.clients.values())
        for peer in peers:
            try:
                peer.send(packet)
            except OSError:
                self._remove_peer(peer)

    def _send_to_player(self, player_id: int, packet: dict) -> None:
        with self.clients_lock:
            peer = next(
                (
                    client for client in self.clients.values()
                    if client.player_id == player_id
                ),
                None,
            )
        if peer is None:
            return
        try:
            peer.send(packet)
        except OSError:
            self._remove_peer(peer)

    def _remove_peer(self, peer: ClientPeer) -> None:
        with self.clients_lock:
            if self.clients.get(id(peer)) is not peer:
                return
            del self.clients[id(peer)]
        if not self.stopping.is_set() and not self.match_finished:
            self._broadcast({"type": "system", "text": f"{peer.name} left."})
            turn_update: Optional[dict] = None
            with self.match_lock:
                self.pending_truces = {
                    proposal_id: proposal
                    for proposal_id, proposal in self.pending_truces.items()
                    if peer.player_id not in proposal[:2]
                }
                cycle = self.turn_cycle
                if (
                    cycle is not None
                    and not self.match_finished
                    and cycle.current_player[0] == peer.player_id
                ):
                    with self.clients_lock:
                        connected_ids = {
                            client.player_id for client in self.clients.values()
                        }
                    next_player = cycle.remove_current(
                        peer.player_id, connected_ids
                    )
                    if next_player is None:
                        turn_update = {
                            "type": "turn_update",
                            "current_player_id": None,
                            "current_player_name": None,
                            "turn_number": cycle.turn_number,
                            "seconds_remaining": 0,
                        }
                    else:
                        turn_update = self._turn_update_packet()
            if turn_update is not None:
                self._broadcast(turn_update)


class LanChatApp:
    def __init__(self, root: Any, tk: Any, scrolled_text: Any) -> None:
        self.root = root
        self.tk = tk
        self.scrolled_text = scrolled_text
        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.connection: Optional[socket.socket] = None
        self.server: Optional[ChatServer] = None
        self.name = ""
        self.is_host = False
        self.player_id: Optional[int] = None
        self.game_window: Optional[GameWindow] = None
        self.results_received = False
        self.results_packet: Optional[dict[str, Any]] = None
        self.result_close_after_id: Optional[str] = None
        self.join_cancelled = threading.Event()

        root.title("LAN Total Conquest")
        root.geometry("560x440")
        root.minsize(420, 320)
        root.protocol("WM_DELETE_WINDOW", self.close)

        settings = tk.Frame(root, padx=10, pady=10)
        settings.pack(fill="x")
        tk.Label(settings, text="Username:").grid(row=0, column=0, sticky="w")
        self.name_entry = tk.Entry(settings)
        self.name_entry.grid(row=0, column=1, sticky="ew", padx=(8, 0), pady=3)
        tk.Label(settings, text="Room code (to join):").grid(
            row=1, column=0, sticky="w"
        )
        self.code_entry = tk.Entry(settings)
        self.code_entry.grid(row=1, column=1, sticky="ew", padx=(8, 0), pady=3)
        tk.Label(settings, text="Host IP (optional):").grid(
            row=2, column=0, sticky="w"
        )
        self.host_ip_entry = tk.Entry(settings)
        self.host_ip_entry.grid(row=2, column=1, sticky="ew", padx=(8, 0), pady=3)
        settings.columnconfigure(1, weight=1)

        actions = tk.Frame(root, padx=10)
        actions.pack(fill="x")
        self.host_button = tk.Button(
            actions, text="Host a room", command=self.start_host
        )
        self.host_button.pack(side="left")
        self.join_button = tk.Button(
            actions, text="Join room", command=self.start_join
        )
        self.join_button.pack(side="left", padx=(8, 0))
        self.help_button = tk.Button(
            actions, text="How to Play", command=self.show_help
        )
        self.help_button.pack(side="right")
        self.cancel_button = tk.Button(
            actions, text="Cancel Hosting", command=self.cancel_hosting
        )
        self.start_match_button = tk.Button(
            actions,
            text="Start Match",
            command=self.start_match,
            state="disabled",
        )
        self.status = tk.StringVar(value="Enter a username, then host or join.")
        tk.Label(
            root, textvariable=self.status, anchor="w", padx=10, wraplength=520
        ).pack(
            fill="x", pady=(8, 4)
        )

        self.chat_log = scrolled_text.ScrolledText(
            root, state="disabled", wrap="word", height=12
        )
        self.chat_log.pack(fill="both", expand=True, padx=10, pady=5)

        composer = tk.Frame(root, padx=10, pady=10)
        composer.pack(fill="x")
        self.message_entry = tk.Entry(composer, state="disabled")
        self.message_entry.pack(side="left", fill="x", expand=True)
        self.message_entry.bind("<Return>", self._on_message_enter)
        self.send_button = tk.Button(
            composer, text="Send", command=self.send_message, state="disabled"
        )
        self.send_button.pack(side="left", padx=(8, 0))

        root.after(100, self.process_events)

    def show_help(self) -> None:
        messagebox.showinfo(
            "How to Play",
            "Goal\n"
            "Defeat your opponents by reducing their troop strength to zero. "
            "The match ends when only one active player remains.\n\n"
            "Turns\n"
            "Players take turns in join order. You have two minutes per turn, "
            "and only the active player can act. End your turn to pass play. "
            "Completing a turn earns 50 gold; running out of time costs 10 troops.\n\n"
            "Actions\n"
            "Move: Select Move, then click an adjacent square (diagonals count). "
            "You can move once per turn.\n"
            "Attack: Select Attack, then click an adjacent opponent. You can "
            "attack once per turn.\n"
            "Recruit: Spend the listed gold cost to add troop strength.\n"
            "Shop: Spend gold on items that improve your combat bonus.\n"
            "Alliance: Propose a five-minute truce to an opponent. They must "
            "accept; players under a truce cannot attack each other.\n"
            "Forfeit: Leave the match.\n\n"
            "You start with 100 troops and 500 gold.",
            parent=self.root,
        )

    def _begin(self) -> bool:
        try:
            self.name = validate_name(self.name_entry.get())
        except ValueError as error:
            self.status.set(str(error))
            return False
        self.host_button.configure(state="disabled")
        self.join_button.configure(state="disabled")
        self.name_entry.configure(state="disabled")
        self.code_entry.configure(state="disabled")
        self.host_ip_entry.configure(state="disabled")
        self.join_cancelled.clear()
        return True

    def start_host(self) -> None:
        if not self._begin():
            return
        self.is_host = True
        self.cancel_button.pack(side="left", padx=(8, 0))
        self.status.set("Starting your room...")
        self.server = ChatServer("0.0.0.0", DEFAULT_PORT)
        threading.Thread(target=self._serve_gui_room, daemon=True).start()
        self.root.after(100, self.wait_for_room)

    def _serve_gui_room(self) -> None:
        server = self.server
        if server is None:
            return
        try:
            server.serve_forever(host_chat=False)
        except OSError as error:
            self.events.put(("error", f"Could not start room: {error}"))
            server.ready_event.set()

    def wait_for_room(self) -> None:
        server = self.server
        if server is None:
            return
        if not server.ready_event.is_set():
            self.root.after(100, self.wait_for_room)
            return
        if server.stopping.is_set():
            return
        self.code_entry.configure(state="normal")
        self.code_entry.delete(0, self.tk.END)
        self.code_entry.insert(0, server.room_code)
        self.code_entry.configure(state="disabled")
        host_ip = get_lan_ipv4_address()
        address = host_ip or "unavailable"
        self.status.set(
            f"Room code: {server.room_code}. Host IP: {address}. "
            "Share both with players on your LAN."
        )
        self.start_match_button.pack(side="left", padx=(8, 0))
        self._connect("127.0.0.1", server.port, server.room_code)

    def start_join(self) -> None:
        if not self._begin():
            return
        try:
            room_code = normalize_room_code(self.code_entry.get())
            host_ip = self.host_ip_entry.get().strip()
            if host_ip:
                host_ip = str(ipaddress.IPv4Address(host_ip))
        except ValueError as error:
            self.status.set(str(error))
            self.host_button.configure(state="normal")
            self.join_button.configure(state="normal")
            self.name_entry.configure(state="normal")
            self.code_entry.configure(state="normal")
            self.host_ip_entry.configure(state="normal")
            return
        if host_ip:
            self.status.set(f"Connecting to room {room_code} at {host_ip}...")
        else:
            self.status.set(f"Looking for room {room_code} on the local network...")
        threading.Thread(
            target=self._find_and_connect, args=(room_code, host_ip), daemon=True
        ).start()

    def cancel_hosting(self) -> None:
        self.join_cancelled.set()
        connection = self.connection
        self.connection = None
        if connection is not None:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        if self.server is not None:
            self.server.stop()
            self.server = None

        self.is_host = False
        self.player_id = None
        self.game_window = None
        self.start_match_button.configure(state="disabled")
        self.start_match_button.pack_forget()
        self.cancel_button.pack_forget()
        self.host_button.configure(state="normal")
        self.join_button.configure(state="normal")
        self.name_entry.configure(state="normal")
        self.code_entry.configure(state="normal")
        self.host_ip_entry.configure(state="normal")
        self.code_entry.delete(0, self.tk.END)
        self.host_ip_entry.delete(0, self.tk.END)
        self.message_entry.configure(state="disabled")
        self.send_button.configure(state="disabled")
        self.status.set("Hosting cancelled. Enter a username, then host or join.")

    def _find_and_connect(
        self, room_code: str, host_ip: str = "",
    ) -> None:
        try:
            if self.join_cancelled.is_set():
                return
            host, port = (
                (host_ip, DEFAULT_PORT)
                if host_ip else discover_room(room_code)
            )
            if self.join_cancelled.is_set():
                return
            connection = socket.create_connection((host, port))
            if self.join_cancelled.is_set():
                connection.close()
                return
            send_packet(
                connection,
                {"type": "join", "name": self.name, "room_code": room_code},
            )
            self.events.put(("connected", (connection, room_code)))
        except TimeoutError as error:
            self.events.put(("discovery_failed", (room_code, str(error))))
        except (OSError, ValueError) as error:
            self.events.put(("error", str(error)))

    def _connect(self, host: str, port: int, room_code: str) -> None:
        threading.Thread(
            target=self._connect_worker,
            args=(host, port, room_code),
            daemon=True,
        ).start()

    def _connect_worker(self, host: str, port: int, room_code: str) -> None:
        try:
            if self.join_cancelled.is_set():
                return
            connection = socket.create_connection((host, port))
            if self.join_cancelled.is_set():
                connection.close()
                return
            join_packet = {
                "type": "join",
                "name": self.name,
                "room_code": room_code,
            }
            if self.server is not None:
                join_packet["host_token"] = self.server.host_token
            send_packet(connection, join_packet)
            self.events.put(("connected", (connection, room_code)))
        except OSError as error:
            self.events.put(("error", f"Could not connect to the room: {error}"))

    def process_events(self) -> None:
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break

            if kind == "connected":
                connection, room_code = value
                self.connection = connection
                if not self.is_host:
                    self.cancel_button.pack_forget()
                self.status.set(
                    f"Connected to room {room_code} as {self.name}. "
                    "Close the window to leave."
                )
                self.message_entry.configure(state="normal")
                self.send_button.configure(state="normal")
                if self.is_host and self.game_window is None:
                    self.start_match_button.configure(state="normal")
                threading.Thread(
                    target=self.receive_messages, daemon=True
                ).start()
            elif kind == "message":
                self.display_message(value)
            elif kind == "discovery_failed":
                room_code, error_message = value
                host_ip = simpledialog.askstring(
                    "Room not found",
                    f"{error_message}\n\nEnter the host's LAN IPv4 address "
                    "to connect directly:",
                    parent=self.root,
                )
                if host_ip is None:
                    self.status.set("Room join cancelled.")
                    self.host_button.configure(state="normal")
                    self.join_button.configure(state="normal")
                    self.name_entry.configure(state="normal")
                    self.code_entry.configure(state="normal")
                    self.host_ip_entry.configure(state="normal")
                    continue
                try:
                    host_ip = str(ipaddress.IPv4Address(host_ip.strip()))
                except ipaddress.AddressValueError as error:
                    self.status.set(f"Invalid host IPv4 address: {error}")
                    self.host_button.configure(state="normal")
                    self.join_button.configure(state="normal")
                    self.name_entry.configure(state="normal")
                    self.code_entry.configure(state="normal")
                    self.host_ip_entry.configure(state="normal")
                    continue
                self.status.set(f"Connecting to room {room_code} at {host_ip}...")
                threading.Thread(
                    target=self._find_and_connect,
                    args=(room_code, host_ip),
                    daemon=True,
                ).start()
            elif kind == "error":
                self.status.set(str(value))
                self.cancel_button.pack_forget()
                self.host_button.configure(state="normal")
                self.join_button.configure(state="normal")
                self.name_entry.configure(state="normal")
                self.code_entry.configure(state="normal")
                self.host_ip_entry.configure(state="normal")
                if self.server is not None:
                    self.server.stop()
                    self.server = None
            elif kind == "disconnected":
                self.connection = None
                self.status.set("Disconnected from the room.")
                self.cancel_button.pack_forget()
                self.host_button.configure(state="normal")
                self.join_button.configure(state="normal")
                self.name_entry.configure(state="normal")
                self.code_entry.configure(state="normal")
                self.host_ip_entry.configure(state="normal")
                self.message_entry.configure(state="disabled")
                self.send_button.configure(state="disabled")

        self.root.after(100, self.process_events)

    def receive_messages(self) -> None:
        connection = self.connection
        if connection is None:
            return
        try:
            with connection.makefile("rb") as reader:
                while True:
                    packet = read_packet(reader)
                    if packet is None:
                        break
                    self.events.put(("message", packet))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
            if self.connection is not None:
                self.events.put(("error", f"Connection error: {error}"))
        finally:
            if self.connection is connection:
                self.events.put(("disconnected", None))

    def display_message(self, packet: dict) -> None:
        kind = packet.get("type")
        if kind == "welcome":
            player_id = packet.get("player_id")
            if isinstance(player_id, int):
                self.player_id = player_id
            text = f"Welcome, {packet.get('name', self.name)}."
        elif kind == "chat":
            text = f"[{packet.get('sender', '?')}] {packet.get('text', '')}"
        elif kind == "system":
            text = f"* {packet.get('text', '')}"
        elif kind == "truce_proposal":
            proposal_id = packet.get("proposal_id")
            if not isinstance(proposal_id, str):
                return
            from_name = str(packet.get("from_name", "Another player"))
            parent = (
                self.game_window.window
                if self.game_window is not None
                else self.root
            )
            accepted = messagebox.askyesno(
                "Truce proposal",
                f"{from_name} proposes a five-minute truce. Accept?",
                parent=parent,
            )
            if self.connection is None:
                self.status.set("Could not respond to the truce proposal.")
                return
            try:
                send_packet(
                    self.connection,
                    {
                        "type": "truce_response",
                        "proposal_id": proposal_id,
                        "accepted": accepted,
                    },
                )
            except OSError as error:
                self.status.set(f"Could not respond to the truce proposal: {error}")
                return
            text = (
                f"You accepted {from_name}'s truce proposal."
                if accepted else f"You declined {from_name}'s truce proposal."
            )
        elif kind == "truce_established":
            players = packet.get("players", [])
            names = [
                self._player_name(player_id)
                for player_id in players
            ] if isinstance(players, list) else []
            text = "Five-minute truce established between " + (
                " and ".join(names) if names else "players"
            ) + "."
        elif kind == "truce_declined":
            text = f"{self._player_name(packet.get('by'))} declined your truce proposal."
        elif kind == "truce_broken":
            text = (
                f"{self._player_name(packet.get('breaker'))} broke the truce with "
                f"{self._player_name(packet.get('victim'))}."
            )
        elif kind == "truce_expired":
            players = packet.get("players", [])
            names = [
                self._player_name(player_id)
                for player_id in players
            ] if isinstance(players, list) else []
            text = "Truce expired between " + (
                " and ".join(names) if names else "players"
            ) + "."
        elif kind == "truce_proposal_expired":
            text = (
                f"Your truce proposal to {self._player_name(packet.get('by'))} "
                "expired."
            )
        elif kind == "error":
            text = f"Server error: {packet.get('text', 'Unknown error')}"
            if self.game_window is not None and not self.game_window.results_shown:
                self.game_window.show_notice(str(packet.get("text", "Server error.")))
            if self.is_host and self.game_window is None:
                self.start_match_button.configure(state="normal")
            elif self.is_host and not self.game_window.results_shown:
                self.game_window.end_match_button.configure(state="normal")
        elif kind == "match_start":
            self.start_match_button.configure(state="disabled")
            self.cancel_button.pack_forget()
            if self.game_window is None:
                self.game_window = GameWindow(
                    self.root,
                    self.tk,
                    self.player_id,
                    packet,
                    self.end_turn,
                    self.send_game_action,
                    self.is_host,
                    self.finish_match,
                    self.save_results,
                    self.play_again,
                    self.close,
                )
            else:
                self.game_window.update_match(packet)
            text = packet.get(
                "text", "Match started. Capture the map and defeat your opponents."
            )
        elif kind == "game_state":
            if self.game_window is not None:
                players = packet.get("players", [])
                if isinstance(players, list):
                    self.game_window.update_game_state(players)
            return
        elif kind == "game_over":
            winner_name = packet.get("winner_name", "No winner")
            text = f"Game over. {winner_name} wins."
        elif kind == "turn_update":
            if self.game_window is not None:
                self.game_window.update_turn(
                    packet.get("current_player_id"),
                    packet.get("turn_number", 1),
                    packet.get("seconds_remaining", TURN_TIME_LIMIT_SECONDS),
                    packet.get("timed_out", False),
                    packet.get("expired_player_name"),
                )
            current_player = packet.get("current_player_name") or "No active player"
            text = f"Turn {packet.get('turn_number', '?')}: {current_player}"
            if packet.get("timed_out"):
                text = f"Time expired for {packet.get('expired_player_name', 'player')}. {text}"
        elif kind == "timer_update":
            if self.game_window is not None:
                self.game_window.update_timer(
                    packet.get("seconds_remaining"),
                    packet.get("turn_number"),
                )
            return
        elif kind == "results":
            self.results_packet = packet
            if self.game_window is not None:
                self.game_window.show_results(packet)
            self.status.set("Match ended. Choose Save Results to save a copy.")
            if not self.results_received:
                self.results_received = True
                self.result_close_after_id = self.root.after(
                    RESULT_SCREEN_SECONDS * 1000, self.close
                )
            text = "Match ended. Results are ready to save."
        elif kind == "rematch_status":
            names = packet.get("voted_names", [])
            text = "Play Again votes: " + (
                ", ".join(str(name) for name in names) if isinstance(names, list) else ""
            )
        elif kind == "rematch_room":
            room_code = str(packet.get("room_code", ""))
            if isinstance(room_code, str) and room_code:
                host_player_id = packet.get("host_player_id")
                self.is_host = (
                    isinstance(host_player_id, int)
                    and self.player_id == host_player_id
                )
                if self.result_close_after_id is not None:
                    self.root.after_cancel(self.result_close_after_id)
                    self.result_close_after_id = None
                self.code_entry.configure(state="normal")
                self.code_entry.delete(0, self.tk.END)
                self.code_entry.insert(0, room_code)
                self.code_entry.configure(state="disabled")
                if self.is_host:
                    self.status.set(
                        f"Rematch room ready: {room_code}. You are the host."
                    )
                    self.start_match_button.configure(state="normal")
                    self.start_match_button.pack(side="left", padx=(8, 0))
                else:
                    self.status.set(
                        f"Rematch room ready: {room_code}. Waiting for the host to start."
                    )
                    self.start_match_button.configure(state="disabled")
                    self.start_match_button.pack_forget()
                self.results_received = False
                self.results_packet = None
                if self.game_window is not None:
                    self.game_window.reset_for_rematch()
                    self.game_window = None
            text = f"New rematch room created: {room_code}"
        elif kind == "rematch_left":
            text = f"* {packet.get('text', 'The rematch room left you behind.')}"
        else:
            return
        if (
            kind in {
                "truce_proposal",
                "truce_established",
                "truce_declined",
                "truce_broken",
                "truce_expired",
                "truce_proposal_expired",
            }
            and self.game_window is not None
        ):
            self.game_window.show_notice(text)
        self.chat_log.configure(state="normal")
        self.chat_log.insert(self.tk.END, text + "\n")
        self.chat_log.see(self.tk.END)
        self.chat_log.configure(state="disabled")

    def _player_name(self, player_id: Any) -> str:
        if isinstance(player_id, int) and self.game_window is not None:
            player = next(
                (
                    player for player in self.game_window.game_state
                    if player.get("id") == player_id
                ),
                None,
            )
            if player is not None:
                return str(player.get("name", player_id))
        return str(player_id if player_id is not None else "player")

    def _on_message_enter(self, event: Any) -> str:
        if event.widget is self.message_entry:
            self.send_message()
        return "break"

    def send_message(self) -> None:
        text = self.message_entry.get().strip()
        if not text or self.connection is None:
            return
        if text == "/quit":
            self.close()
            return
        if len(text) > MAX_MESSAGE_LENGTH:
            self.status.set(f"Messages must be at most {MAX_MESSAGE_LENGTH} characters.")
            return
        try:
            send_packet(self.connection, {"type": "chat", "text": text})
            self.message_entry.delete(0, self.tk.END)
        except OSError as error:
            self.status.set(f"Could not send message: {error}")

    def start_match(self) -> None:
        if not self.is_host or self.game_window is not None or self.connection is None:
            return
        try:
            send_packet(self.connection, {"type": "start_match"})
            self.start_match_button.configure(state="disabled")
        except OSError as error:
            self.status.set(f"Could not start the match: {error}")

    def end_turn(self) -> None:
        if self.connection is None or self.game_window is None:
            return
        self.game_window.end_turn_button.configure(state="disabled")
        try:
            send_packet(self.connection, {"type": "end_turn"})
        except OSError as error:
            self.status.set(f"Could not end your turn: {error}")

    def send_game_action(self, action: dict[str, Any]) -> None:
        if self.connection is None:
            self.status.set("You are not connected to the room.")
            return
        try:
            send_packet(
                self.connection,
                {"type": "game_action", **action},
            )
        except OSError as error:
            self.status.set(f"Could not send game action: {error}")

    def finish_match(self) -> None:
        if (
            not self.is_host
            or self.connection is None
            or self.game_window is None
            or self.game_window.results_shown
        ):
            return
        from tkinter import messagebox

        if not messagebox.askyesno(
            "End match",
            "End the match and show its results? The room closes in 20 seconds.",
            parent=self.game_window.window,
        ):
            return
        self.game_window.end_match_button.configure(state="disabled")
        try:
            send_packet(self.connection, {"type": "end_match"})
        except OSError as error:
            self.status.set(f"Could not end the match: {error}")

    def save_results(self) -> None:
        if self.results_packet is None or self.game_window is None:
            return
        results = self.results_packet.get("results")
        if not isinstance(results, dict):
            self.status.set("Could not save results: invalid results data.")
            return

        from tkinter import filedialog, messagebox

        room_code = str(results.get("room_code", "match"))
        file_path = filedialog.asksaveasfilename(
            parent=self.game_window.window,
            title="Save Match Results",
            initialfile=f"match_{room_code}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if not file_path:
            return
        try:
            save_results_file(results, Path(file_path))
        except OSError as error:
            messagebox.showerror(
                "Could not save results",
                str(error),
                parent=self.game_window.window,
            )
            return
        self.game_window.save_results_button.configure(
            state="disabled", text="Results Saved"
        )
        messagebox.showinfo(
            "Results saved",
            f"Match results saved to:\n{file_path}",
            parent=self.game_window.window,
        )

    def play_again(self) -> None:
        if self.connection is None or self.game_window is None:
            return
        self.game_window.play_again_button.configure(
            state="disabled", text="Waiting..."
        )
        try:
            send_packet(self.connection, {"type": "play_again"})
        except OSError as error:
            self.game_window.play_again_button.configure(
                state="normal", text="Play Again"
            )
            self.status.set(f"Could not request a rematch: {error}")

    def close(self) -> None:
        connection = self.connection
        self.connection = None
        if connection is not None:
            try:
                send_packet(connection, {"type": "quit"})
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        if self.server is not None:
            self.server.stop()
        self.root.destroy()


def discover_room(room_code: str) -> tuple[str, int]:
    nonce = secrets.token_hex(8)
    request = json.dumps(
        {"type": "find_room", "code": room_code, "nonce": nonce}
    ).encode("utf-8")
    deadline = time.monotonic() + DISCOVERY_TIMEOUT

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as discovery:
        discovery.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        discovery.settimeout(0.25)
        discovery.sendto(request, ("255.255.255.255", DISCOVERY_PORT))

        while time.monotonic() < deadline:
            try:
                data, address = discovery.recvfrom(1024)
            except socket.timeout:
                continue
            try:
                response = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if (
                isinstance(response, dict)
                and response.get("type") == "room"
                and response.get("code") == room_code
                and response.get("nonce") == nonce
                and isinstance(response.get("port"), int)
                and 1 <= response["port"] <= 65535
            ):
                return address[0], response["port"]

    raise TimeoutError(
        "No room with that code was found. Check the code, make sure the host is "
        "running, and confirm both devices are on the same LAN. If discovery is "
        "blocked, ask the host for their IP address and enter it in Host IP."
    )


def get_lan_ipv4_address() -> Optional[str]:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("192.0.2.1", 9))
            address = probe.getsockname()[0]
    except OSError:
        return None
    return address if not address.startswith("127.") else None


def prompt_for_name() -> Optional[str]:
    while True:
        try:
            name = input("Enter your username: ")
        except (EOFError, KeyboardInterrupt):
            print()
            return None
        try:
            return validate_name(name)
        except ValueError as error:
            print(error)


def run_chat_session(
    connection: socket.socket,
    name: str,
    room_code: str,
    host_token: Optional[str] = None,
) -> int:
    stopped = threading.Event()
    user_input: queue.Queue[Optional[str]] = queue.Queue()
    latest_results: Optional[dict[str, Any]] = None
    try:
        join_packet = {
            "type": "join",
            "name": name,
            "room_code": room_code,
        }
        if host_token is not None:
            join_packet["host_token"] = host_token
        send_packet(connection, join_packet)
        if host_token is None:
            print(
                f"Connected to room {room_code} as {name}. "
                "Type /end on your turn or /quit to leave."
            )
        else:
            print(
                f"Connected to room {room_code} as {name}. "
                "Type /start to begin, /end on your turn, /finish to end, "
                "or /quit to leave."
            )

        def read_user_input() -> None:
            while not stopped.is_set():
                try:
                    user_input.put(input("> "))
                except (EOFError, KeyboardInterrupt):
                    user_input.put(None)
                    return

        def receive_messages() -> None:
            nonlocal latest_results
            try:
                with connection.makefile("rb") as reader:
                    while not stopped.is_set():
                        packet = read_packet(reader)
                        if packet is None:
                            break
                        kind = packet.get("type")
                        if kind == "welcome":
                            print(f"Welcome, {packet.get('name', name)}.")
                        elif kind == "chat":
                            print(f"[{packet.get('sender', '?')}] {packet.get('text', '')}")
                        elif kind == "system":
                            print(f"* {packet.get('text', '')}")
                        elif kind == "match_start":
                            print(f"* {packet.get('text', 'Match started.')}")
                            players = packet.get("players", [])
                            if isinstance(players, list):
                                order = [
                                    str(player.get("name"))
                                    for player in players
                                    if isinstance(player, dict)
                                ]
                                if order:
                                    print("Turn order: " + " -> ".join(order))
                            if packet.get("current_player_name"):
                                print(
                                    f"Turn {packet.get('turn_number', 1)}: "
                                    f"{packet['current_player_name']}"
                                )
                        elif kind == "turn_update":
                            player_name = packet.get("current_player_name")
                            if packet.get("timed_out"):
                                print(
                                    f"\nTime expired for "
                                    f"{packet.get('expired_player_name', 'player')}."
                                )
                            if player_name:
                                print(
                                    f"Turn {packet.get('turn_number', '?')}: "
                                    f"{player_name}"
                                )
                            else:
                                print("There are no active players.")
                        elif kind == "timer_update":
                            seconds_remaining = packet.get("seconds_remaining")
                            if isinstance(seconds_remaining, int):
                                minutes, seconds = divmod(
                                    max(0, seconds_remaining), 60
                                )
                                print(
                                    f"\rTime remaining: {minutes:02}:{seconds:02}",
                                    end="",
                                    flush=True,
                                )
                        elif kind == "results":
                            results = packet.get("results", {})
                            if not isinstance(results, dict):
                                results = {}
                            latest_results = results
                            players = results.get("players", [])
                            names = [
                                str(player.get("username"))
                                for player in players
                                if isinstance(player, dict)
                                and isinstance(player.get("username"), str)
                            ] if isinstance(players, list) else []
                            print("\n\n=== MATCH RESULTS ===")
                            print("Players: " + (", ".join(names) or "None"))
                            print(
                                f"Turns completed: "
                                f"{results.get('turns_completed', 0)}"
                            )
                            duration = max(
                                0, int(results.get("duration_seconds", 0))
                            )
                            minutes, seconds = divmod(duration, 60)
                            print(f"Match duration: {minutes:02}:{seconds:02}")
                            print(f"Winner: {results.get('winner') or 'None'}")
                            print("Results are ready to save. Type /save to save a copy.")
                            print("Type /save to save a copy or /again to join a rematch.")
                        elif kind == "rematch_status":
                            names = packet.get("voted_names", [])
                            if isinstance(names, list):
                                print("Play Again votes: " + ", ".join(str(v) for v in names))
                        elif kind == "rematch_room":
                            print(
                                f"\nNew rematch room created: "
                                f"{packet.get('room_code', 'Unknown')}"
                            )
                            latest_results = None
                        elif kind == "rematch_left":
                            print(f"* {packet.get('text', 'You left the rematch room.')}")
                        elif kind == "error":
                            print(f"Server error: {packet.get('text', 'Unknown error')}")
            except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
                if not stopped.is_set():
                    print(f"Connection error: {error}", file=sys.stderr)
            finally:
                stopped.set()
                print("Disconnected from the server.")

        threading.Thread(target=receive_messages, daemon=True).start()
        threading.Thread(target=read_user_input, daemon=True).start()

        while not stopped.is_set():
            try:
                text = user_input.get(timeout=0.1)
            except queue.Empty:
                continue
            except KeyboardInterrupt:
                print()
                break
            if text is None:
                break

            command = text.strip().lower()
            if command == "/quit":
                break
            if command == "/start":
                if host_token is None:
                    print("Only the host can start the match.")
                    continue
                try:
                    send_packet(connection, {"type": "start_match"})
                except OSError as error:
                    print(f"Could not start the match: {error}", file=sys.stderr)
                    break
                continue
            if command == "/end":
                try:
                    send_packet(connection, {"type": "end_turn"})
                except OSError as error:
                    print(f"Could not end your turn: {error}", file=sys.stderr)
                    break
                continue
            if command == "/finish":
                if host_token is None:
                    print("Only the host can end the match.")
                    continue
                try:
                    send_packet(connection, {"type": "end_match"})
                except OSError as error:
                    print(f"Could not end the match: {error}", file=sys.stderr)
                    break
                continue
            if command == "/again":
                if latest_results is None:
                    print("Results are available after the match ends.")
                    continue
                try:
                    send_packet(connection, {"type": "play_again"})
                except OSError as error:
                    print(f"Could not request a rematch: {error}", file=sys.stderr)
                    break
                continue
            if command == "/save":
                if latest_results is None:
                    print("Results are available after the match ends.")
                    continue
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                file_path = Path.cwd() / f"match_{room_code}_{timestamp}.json"
                try:
                    save_results_file(latest_results, file_path)
                except OSError as error:
                    print(f"Could not save results: {error}", file=sys.stderr)
                else:
                    print(f"Results saved to: {file_path}")
                continue
            text = text.strip()
            if not text:
                continue
            if len(text) > MAX_MESSAGE_LENGTH:
                print(f"Messages must be at most {MAX_MESSAGE_LENGTH} characters.")
                continue
            try:
                send_packet(connection, {"type": "chat", "text": text})
            except OSError as error:
                print(f"Could not send message: {error}", file=sys.stderr)
                break

        stopped.set()
        try:
            send_packet(connection, {"type": "quit"})
        except OSError:
            pass
    finally:
        connection.close()
    return 0


def run_client(room_code: str, name: str) -> int:
    try:
        room_code = normalize_room_code(room_code)
        name = validate_name(name)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2

    print(f"Looking for room {room_code} on the local network...")
    try:
        host, port = discover_room(room_code)
    except (OSError, TimeoutError) as error:
        print(f"Could not find room {room_code}: {error}", file=sys.stderr)
        return 1

    try:
        connection = socket.create_connection((host, port))
    except OSError as error:
        print(f"Found the room, but could not connect: {error}", file=sys.stderr)
        return 1
    return run_chat_session(connection, name, room_code)


def run_gui() -> int:
    try:
        import tkinter as tk
        from tkinter import scrolledtext
    except ImportError as error:
        print(f"Could not open the chat window: {error}", file=sys.stderr)
        return 1

    root = tk.Tk()
    LanChatApp(root, tk, scrolledtext)
    root.mainloop()
    return 0


def main() -> int:
    if len(sys.argv) == 1:
        return run_gui()

    parser = argparse.ArgumentParser(
        description="Play Total Conquest with other players on a local network."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    host_parser = commands.add_parser("host", help="create a room and get a room code")
    host_parser.add_argument("--bind", default="0.0.0.0", help=argparse.SUPPRESS)
    host_parser.add_argument("--port", type=int, default=DEFAULT_PORT)

    join_parser = commands.add_parser("join", help="join a room using its room code")
    join_parser.add_argument("room_code", help="room code shown by the host")
    join_parser.add_argument("--name", help="your player name (prompted if omitted)")

    arguments = parser.parse_args()
    if arguments.command == "host":
        if not 1 <= arguments.port <= 65535:
            parser.error("--port must be between 1 and 65535")
        try:
            ChatServer(arguments.bind, arguments.port).serve_forever()
        except OSError as error:
            print(f"Could not start the chat server: {error}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            print("\nStopping chat server.")
        return 0

    name = arguments.name if arguments.name is not None else prompt_for_name()
    if name is None:
        return 0
    return run_client(arguments.room_code, name)


if __name__ == "__main__":
    raise SystemExit(main())
