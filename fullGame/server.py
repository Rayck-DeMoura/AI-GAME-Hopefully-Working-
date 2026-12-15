import socket
import threading
import json
import sqlite3
import time
import random
from typing import TextIO

# Configuration Constants
HOST = '0.0.0.0'  # Listens on all available LAN interfaces
PORT = 5555
MIN_PLAYERS = 2
MAX_PLAYERS = 4
MAP_SIZE = 16
TURN_DURATION = 120  # 2 Minutes
TRUCE_DURATION = 300 # 5 Minutes

class TotalConquestBackend:
    def __init__(self):
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.clients = {}          # {player_id: conn}
        self.players = {}          # {player_id: player_state_dict}
        self.turn_order = []       # List of player_ids
        self.current_turn_idx = 0
        self.turn_start_time = 0
        self.game_started = False
        self.game_over = False
        
        # 16x16 Grid: None = empty, or player_id who controls the territory
        self.grid = [[None for _ in range(MAP_SIZE)] for _ in range(MAP_SIZE)]
        self.truces = {}           # {(p1, p2): expiry_timestamp}
        self.pending_truces = {}   # {target_id: sender_id}
        self.lock = threading.Lock()
        
        self.init_database()

    # ==========================================
    # DATABASE SETUP & SCORE SAVING
    # ==========================================
    def init_database(self):
        """Initializes SQLite tables for player data and high scores."""
        self.conn_db = sqlite3.connect("total_conquest.db", check_same_thread=False)
        cursor = self.conn_db.cursor()
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS leaderboard (
                player_name TEXT PRIMARY KEY,
                wins INTEGER DEFAULT 0,
                high_score INTEGER DEFAULT 0
            )
        ''')
        self.conn_db.commit()

    def load_player_data(self, player_name):
        cursor = self.conn_db.cursor()
        cursor.execute("SELECT wins, high_score FROM leaderboard WHERE player_name = ?", (player_name,))
        row = cursor.fetchone()
        if not row:
            cursor.execute("INSERT INTO leaderboard (player_name) VALUES (?)", (player_name,))
            self.conn_db.commit()
            return {"wins": 0, "high_score": 0}
        return {"wins": row[0], "high_score": row[1]}

    def save_final_scores(self, winner_id):
        """Flowchart: Save Final Scores -> End Game"""
        cursor = self.conn_db.cursor()
        for pid, pdata in self.players.items():
            score = pdata["resources"] + (pdata["troops"] * 10)
            win_inc = 1 if pid == winner_id else 0
            cursor.execute('''
                UPDATE leaderboard 
                SET wins = wins + ?, high_score = MAX(high_score, ?)
                WHERE player_name = ?
            ''', (win_inc, score, pdata["name"]))
        self.conn_db.commit()

    # ==========================================
    # STARTUP & LOBBY
    # ==========================================
    def start_backend(self):
        """Flowchart: Start Backend -> Start LAN Server -> Wait for Players to Connect"""
        self.server.bind((HOST, PORT))
        self.server.listen(MAX_PLAYERS)
        print(f"[SERVER] LAN Server started on {HOST}:{PORT}. Waiting for 2 to 4 players...")

        while len(self.clients) < MAX_PLAYERS and not self.game_started:
            conn, addr = self.server.accept()
            threading.Thread(target=self.handle_client_connection, args=(conn, addr), daemon=True).start()

    def handle_client_connection(self, conn, addr):
        try:
            with conn.makefile("r", encoding="utf-8") as reader:
                data = self.read_packet(reader)
                if data is None:
                    return
                player_name = data.get("name", f"Player_{len(self.clients)+1}")
                start_game_now = False

                with self.lock:
                    if len(self.clients) >= MAX_PLAYERS or self.game_started:
                        self.send_error(conn, "Lobby is full or game already started.")
                        return

                    player_id = f"P{len(self.clients) + 1}"
                    stats = self.load_player_data(player_name)

                    self.clients[player_id] = conn
                    self.players[player_id] = {
                        "id": player_id,
                        "name": player_name,
                        "pos": (0, 0),
                        "resources": 500,
                        "troops": 100,
                        "health": 100,
                        "equipment_bonus": 1.0,
                        "commander_bonus": 1.1,
                        "formation_bonus": 1.05,
                        "inventory": [],
                        "active": True,
                        "has_moved_this_turn": False,
                        "attack_buff_until": 0,
                        "stats": stats
                    }
                    self.turn_order.append(player_id)
                    print(f"[LOBBY] {player_name} ({player_id}) connected from {addr}.")

                    if len(self.clients) >= MIN_PLAYERS and not self.game_started:
                        if len(self.clients) == MAX_PLAYERS:
                            start_game_now = True
                        else:
                            threading.Timer(5.0, self.initialize_game).start()

                if start_game_now:
                    self.initialize_game()
                self.listen_for_actions(player_id, conn, reader)
        except Exception as e:
            print(f"[ERROR] Connection error: {e}")
        finally:
            conn.close()

    @staticmethod
    def read_packet(reader: TextIO):
        line = reader.readline()
        if not line:
            return None
        packet = json.loads(line)
        if not isinstance(packet, dict):
            raise ValueError("Client packets must be JSON objects.")
        return packet

    def initialize_game(self):
        """Flowchart: Generate 16x16 Map -> Assign Starting Corners -> Set Turn Order -> Start Game"""
        with self.lock:
            if self.game_started or len(self.clients) < MIN_PLAYERS:
                return
            self.game_started = True

            corners = [(0, 0), (15, 15), (0, 15), (15, 0)]
            for idx, pid in enumerate(self.turn_order):
                r, c = corners[idx]
                self.players[pid]["pos"] = (r, c)
                self.grid[r][c] = pid

            print("[GAME] 16x16 Map generated. Starting corners assigned. Turn order set.")
            self.broadcast({"type": "GAME_START", "turn_order": self.turn_order})
            
            self.start_turn_timer()
            threading.Thread(target=self.game_loop_monitor, daemon=True).start()

    # ==========================================
    # MAIN GAME LOOP & TIMERS
    # ==========================================
    def start_turn_timer(self):
        """Flowchart: Start 2 Minute Turn Timer"""
        self.turn_start_time = time.time()
        active_pid = self.turn_order[self.current_turn_idx]
        self.players[active_pid]["has_moved_this_turn"] = False
        self.broadcast({
            "type": "TURN_START",
            "active_player": active_pid,
            "time_limit": TURN_DURATION
        })

    def game_loop_monitor(self):
        """Continuously checks if Turn Time Expired, updates timers, and checks Game Over."""
        while not self.game_over:
            time.sleep(1)
            with self.lock:
                elapsed = time.time() - self.turn_start_time
                if elapsed >= TURN_DURATION:
                    active_pid = self.turn_order[self.current_turn_idx]
                    print(f"[TIMER] {active_pid}'s turn expired!")
                    self.apply_timeout_penalty(active_pid)
                    self.end_turn_sequence()

    def apply_timeout_penalty(self, player_id):
        """Flowchart: Apply Timeout Penalty if Needed (RNG troop loss)"""
        player = self.players[player_id]
        lost_troops = random.randint(5, 15)
        player["troops"] = max(0, player["troops"] - lost_troops)
        self.broadcast({
            "type": "TIMEOUT_PENALTY",
            "player": player_id,
            "troops_lost": lost_troops
        })

    def end_turn_sequence(self):
        """Flowchart: Heal Troops -> Update Disaster/Alliance Timers -> Game Over? -> Move to Next Player"""
        now = time.time()

        for pid, p in self.players.items():
            if p["active"]:
                p["health"] = min(100, p["health"] + 5)

        if random.random() < 0.10:
            victim = random.choice([p for p in self.turn_order if self.players[p]["active"]])
            self.players[victim]["troops"] = max(1, int(self.players[victim]["troops"] * 0.9))
            self.broadcast({"type": "EVENT", "message": f"Natural disaster hit {victim}! Lost 10% troops."})

        expired_truces = [pair for pair, exp in self.truces.items() if now >= exp]
        for pair in expired_truces:
            del self.truces[pair]
            self.broadcast({"type": "TRUCE_EXPIRED", "players": pair})

        active_players = [pid for pid in self.turn_order if self.players[pid]["active"]]
        if len(active_players) <= 1:
            winner = active_players[0] if active_players else None
            self.game_over = True
            self.save_final_scores(winner)
            self.broadcast({"type": "GAME_OVER", "winner": winner})
            print(f"[GAME OVER] Winner is {winner}. Final scores saved.")
            return

        while True:
            self.current_turn_idx = (self.current_turn_idx + 1) % len(self.turn_order)
            next_pid = self.turn_order[self.current_turn_idx]
            if self.players[next_pid]["active"]:
                break
        
        self.start_turn_timer()

    # ==========================================
    # ACTION ROUTING & VALIDATION
    # ==========================================
    def listen_for_actions(self, player_id, conn, reader):
        """Flowchart: Receive Player Action -> Valid Action?"""
        while not self.game_over:
            try:
                action_packet = self.read_packet(reader)
                if action_packet is None:
                    break
                
                with self.lock:
                    self.process_action(player_id, action_packet, conn)
            except Exception as e:
                print(f"[DISCONNECT] {player_id}: {e}")
                break

    def process_action(self, player_id, packet, conn):
        active_pid = self.turn_order[self.current_turn_idx]
        action_type = packet.get("action")

        if action_type == "TRUCE_RESPONSE":
            self.handle_truce_response(player_id, packet.get("accepted", False))
            self.save_and_sync_state()
            return

        if not self.game_started or player_id != active_pid:
            self.send_error(conn, "Invalid Action: Not your turn.")
            return

        if action_type == "MOVEMENT":
            self.handle_movement(player_id, packet.get("target_pos"), conn)
        elif action_type == "SHOP":
            self.handle_shop(player_id, packet.get("item"), conn)
        elif action_type == "COMBAT":
            self.handle_combat(player_id, packet.get("target_player"), conn)
        elif action_type == "DIPLOMACY":
            self.handle_diplomacy(player_id, packet.get("target_player"), conn)
        elif action_type == "FORFEIT":
            self.handle_forfeit(player_id)
        elif action_type == "END_TURN":
            self.end_turn_sequence()
            return
        else:
            self.send_error(conn, "Unknown action type.")
            return

        self.save_and_sync_state()

    def handle_movement(self, player_id, target_pos, conn):
        player = self.players[player_id]
        if player["has_moved_this_turn"]:
            self.send_error(conn, "Move not allowed: Already moved this turn.")
            return

        curr_r, curr_c = player["pos"]
        targ_r, targ_c = target_pos

        is_adjacent = abs(curr_r - targ_r) <= 1 and abs(curr_c - targ_c) <= 1 and (curr_r, curr_c) != (targ_r, targ_c)
        in_bounds = 0 <= targ_r < MAP_SIZE and 0 <= targ_c < MAP_SIZE
        occupant = self.grid[targ_r][targ_c] if in_bounds else "OUT"

        if not (is_adjacent and in_bounds and occupant is None):
            self.send_error(conn, "Move not allowed: Square invalid or occupied.")
            return

        self.grid[curr_r][curr_c] = None
        self.grid[targ_r][targ_c] = player_id
        player["pos"] = (targ_r, targ_c)
        player["has_moved_this_turn"] = True

    def handle_shop(self, player_id, item_name, conn):
        shop_catalog = {
            "Common Sword": {"cost": 100, "bonus": 0.1},
            "Rare Armor": {"cost": 250, "bonus": 0.25},
            "Epic Banner": {"cost": 400, "bonus": 0.5}
        }
        item = shop_catalog.get(item_name)
        player = self.players[player_id]

        if not item or player["resources"] < item["cost"]:
            self.send_error(conn, "Cannot afford item or item does not exist.")
            return

        player["resources"] -= item["cost"]
        player["inventory"].append(item_name)
        player["equipment_bonus"] += item["bonus"]

    def handle_combat(self, attacker_id, defender_id, conn):
        attacker = self.players[attacker_id]
        defender = self.players.get(defender_id)

        if not defender or not defender["active"]:
            self.send_error(conn, "Invalid target for combat.")
            return

        ar, ac = attacker["pos"]
        dr, dc = defender["pos"]
        if abs(ar - dr) > 1 or abs(ac - dc) > 1:
            self.send_error(conn, "Enemy is not in an adjacent square.")
            return

        pair = tuple(sorted((attacker_id, defender_id)))
        if pair in self.truces:
            del self.truces[pair]
            attacker["attack_buff_until"] = time.time() + 30
            self.broadcast({"type": "TRUCE_BROKEN", "breaker": attacker_id, "victim": defender_id})

        betrayal_mult = 1.2 if time.time() < attacker["attack_buff_until"] else 1.0
        atk_bp = (attacker["troops"] * attacker["equipment_bonus"] * attacker["commander_bonus"] * attacker["formation_bonus"] * betrayal_mult)
        def_bp = (defender["troops"] * defender["equipment_bonus"] * defender["commander_bonus"] * defender["formation_bonus"])

        if atk_bp > def_bp:
            defender["troops"] = max(0, defender["troops"] - int(atk_bp * 0.4))
            attacker["troops"] = max(1, attacker["troops"] - int(def_bp * 0.2))
            attacker["resources"] += 150
            if defender["troops"] == 0:
                defender["active"] = False
                self.grid[dr][dc] = attacker_id
                attacker["pos"] = (dr, dc)
                self.grid[ar][ac] = None
        else:
            attacker["troops"] = max(0, attacker["troops"] - int(def_bp * 0.4))
            defender["troops"] = max(1, defender["troops"] - int(atk_bp * 0.2))
            if attacker["troops"] == 0:
                attacker["active"] = False
                self.grid[ar][ac] = None

    def handle_diplomacy(self, sender_id, target_id, conn):
        if target_id not in self.clients or not self.players[target_id]["active"]:
            self.send_error(conn, "Invalid diplomacy target.")
            return

        self.pending_truces[target_id] = sender_id
        self.send_to_player(target_id, {
            "type": "TRUCE_PROPOSAL",
            "from": sender_id,
            "message": f"{sender_id} proposes a 5-minute truce. Accept?"
        })

    def handle_truce_response(self, target_id, accepted):
        sender_id = self.pending_truces.pop(target_id, None)
        if not sender_id:
            return

        if accepted:
            pair = tuple(sorted((sender_id, target_id)))
            self.truces[pair] = time.time() + TRUCE_DURATION
            self.broadcast({"type": "TRUCE_ESTABLISHED", "players": pair, "duration": TRUCE_DURATION})
        else:
            self.send_to_player(sender_id, {"type": "TRUCE_DECLINED", "by": target_id})

    def handle_forfeit(self, player_id):
        self.players[player_id]["active"] = False
        r, c = self.players[player_id]["pos"]
        self.grid[r][c] = None
        self.broadcast({"type": "PLAYER_FORFEITED", "player": player_id})
        self.end_turn_sequence()

    # ==========================================
    # NETWORK MESSAGING & PROXIMITY VISIBILITY
    # ==========================================
    def save_and_sync_state(self):
        for viewer_id, conn in self.clients.items():
            viewer_r, viewer_c = self.players[viewer_id]["pos"]
            visible_players = {}

            for pid, pdata in self.players.items():
                pr, pc = pdata["pos"]
                distance = max(abs(viewer_r - pr), abs(viewer_c - pc))
                
                if pid == viewer_id or distance <= 4:
                    visible_players[pid] = {
                        "pos": pdata["pos"],
                        "troops": pdata["troops"] if pid == viewer_id else f"~{round(pdata['troops'], -1)}",
                        "active": pdata["active"]
                    }
                else:
                    visible_players[pid] = {"pos": "HIDDEN", "troops": "UNKNOWN", "active": pdata["active"]}

            state_payload = {
                "type": "STATE_UPDATE",
                "you": self.players[viewer_id],
                "players": visible_players,
                "active_turn": self.turn_order[self.current_turn_idx]
            }
            self.send_to_player(viewer_id, state_payload)

    def send_error(self, conn, message):
        try:
            conn.sendall((json.dumps({"type": "ERROR", "message": message}) + "\n").encode('utf-8'))
        except:
            pass

    def send_to_player(self, player_id, payload):
        conn = self.clients.get(player_id)
        if conn:
            try:
                conn.sendall((json.dumps(payload) + "\n").encode('utf-8'))
            except:
                pass

    def broadcast(self, payload):
        for pid in self.clients:
            self.send_to_player(pid, payload)

if __name__ == "__main__":
    game_server = TotalConquestBackend()
    game_server.start_backend()
