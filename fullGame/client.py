import socket
import threading
import json
import os
import sys

SERVER_IP = '127.0.0.1'  # Replace with host's LAN IPv4 address for multiplayer
PORT = 5555
MAP_SIZE = 16

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def render_dashboard(state):
    clear_screen()
    you = state.get("you", {})
    players = state.get("players", {})
    active_turn = state.get("active_turn", "?")
    my_id = you.get("id", "?")

    print("=" * 58)
    print(f"   TOTAL CONQUEST  |  YOU: {you.get('name')} ({my_id})  |  TURN: {active_turn}")
    print("=" * 58)

    # Build 16x16 Grid
    grid = [[" . " for _ in range(MAP_SIZE)] for _ in range(MAP_SIZE)]
    for pid, pdata in players.items():
        pos = pdata.get("pos")
        if isinstance(pos, list) and pdata.get("active"):
            r, c = pos
            grid[r][c] = f"[{pid}]" if pid == my_id else f" {pid} "

    # Print Column Headers
    header = "    " + "".join([f"{c:2d} " for c in range(MAP_SIZE)])
    print(header)
    print("   +" + "---" * MAP_SIZE + "+")
    for r in range(MAP_SIZE):
        row_str = "".join(grid[r])
        print(f"{r:2d} |{row_str}|")
    print("   +" + "---" * MAP_SIZE + "+")

    # Player Stats Bar
    print(f"\n[YOUR STATS] Pos: {you.get('pos')} | Troops: {you.get('troops')} | HP: {you.get('health')} | Gold: {you.get('resources')}")
    print(f"[BONUSES]    Equip: x{you.get('equipment_bonus'):.2f} | Items: {', '.join(you.get('inventory', [])) or 'None'}")

    # Radar / Proximity Report
    print("\n[RADAR & ENEMY INTEL]")
    for pid, pdata in players.items():
        if pid == my_id:
            continue
        status = "ACTIVE" if pdata.get("active") else "ELIMINATED"
        print(f"  - {pid}: Pos = {pdata.get('pos')} | Troops = {pdata.get('troops')} | Status = {status}")

    print("-" * 58)
    if active_turn == my_id:
        print(">>> IT IS YOUR TURN! Enter a command below <<<")
    else:
        print(f"Waiting for {active_turn} to finish their turn...")
    print("Commands: move <r> <c> | shop <item> | attack <P#> | truce <P#> | accept | decline | end | forfeit | help")

def print_help():
    print("\n--- IN-GAME HELP ---")
    print("  move <row> <col>   : Move 1 square in any direction (e.g., move 0 1)")
    print("  shop <item>        : Buy 'Common Sword' (100g), 'Rare Armor' (250g), or 'Epic Banner' (400g)")
    print("  attack <P#>        : Attack an adjacent enemy (e.g., attack P2)")
    print("  truce <P#>         : Propose a 5-minute truce to another player")
    print("  accept / decline   : Respond to an incoming truce pop-up")
    print("  end                : End your turn and pass to the next player")
    print("  forfeit            : Surrender and leave the match\n")

def receive_messages(sock):
    buffer = ""
    while True:
        try:
            data = sock.recv(4096).decode('utf-8')
            if not data:
                break
            buffer += data
            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                msg = json.loads(line)
                mtype = msg.get("type")

                if mtype == "STATE_UPDATE":
                    render_dashboard(msg)
                elif mtype == "TURN_START":
                    print(f"\n[TURN] {msg.get('active_player')}'s turn started! ({msg.get('time_limit')}s limit)")
                elif mtype == "TRUCE_PROPOSAL":
                    print(f"\n[POP-UP ALERT] {msg.get('message')} (Type 'accept' or 'decline')")
                elif mtype == "TRUCE_ESTABLISHED":
                    print(f"\n[ALLIANCE] Truce established between {msg.get('players')[0]} and {msg.get('players')[1]}!")
                elif mtype == "TRUCE_BROKEN":
                    print(f"\n[BETRAYAL] {msg.get('breaker')} broke the truce with {msg.get('victim')}!")
                elif mtype == "TIMEOUT_PENALTY":
                    print(f"\n[TIMEOUT] {msg.get('player')} ran out of time and lost {msg.get('troops_lost')} troops!")
                elif mtype == "EVENT":
                    print(f"\n[DISASTER EVENT] {msg.get('message')}")
                elif mtype == "ERROR":
                    print(f"\n[ERROR] {msg.get('message')}")
                elif mtype == "GAME_OVER":
                    print(f"\n==================== GAME OVER ====================")
                    print(f"   VICTORY! Winner: {msg.get('winner')}")
                    print(f"===================================================")
                else:
                    print(f"\n[INFO] {msg}")
        except Exception as e:
            print(f"\n[DISCONNECTED] Lost connection to server: {e}")
            break

def main():
    client = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        client.connect((SERVER_IP, PORT))
    except OSError as error:
        client.close()
        print(f"Could not connect to the game server at {SERVER_IP}:{PORT}: {error}", file=sys.stderr)
        return 1

    try:
        name = input("Enter your commander name: ").strip()
        client.sendall((json.dumps({"name": name}) + "\n").encode("utf-8"))
        print("Connected! Waiting for match to start...")

        threading.Thread(target=receive_messages, args=(client,), daemon=True).start()

        while True:
            try:
                raw = input("\n> ").strip()
                if not raw:
                    continue
                cmd = raw.split()
                action = cmd[0].lower()

                if action == "help":
                    print_help()
                    continue
                elif action == "move" and len(cmd) == 3:
                    payload = {"action": "MOVEMENT", "target_pos": [int(cmd[1]), int(cmd[2])]}
                elif action == "shop" and len(cmd) >= 2:
                    payload = {"action": "SHOP", "item": " ".join(cmd[1:])}
                elif action == "attack" and len(cmd) == 2:
                    payload = {"action": "COMBAT", "target_player": cmd[1].upper()}
                elif action == "truce" and len(cmd) == 2:
                    payload = {"action": "DIPLOMACY", "target_player": cmd[1].upper()}
                elif action in ("accept", "decline"):
                    payload = {"action": "TRUCE_RESPONSE", "accepted": action == "accept"}
                elif action == "end":
                    payload = {"action": "END_TURN"}
                elif action == "forfeit":
                    payload = {"action": "FORFEIT"}
                else:
                    print("Invalid command. Type 'help' to see available commands.")
                    continue

                client.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            except ValueError:
                print("Coordinates must be numbers (e.g., move 0 1).")
            except OSError as error:
                print(f"Connection to the game server was lost: {error}")
                return 1
    except (EOFError, KeyboardInterrupt):
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
