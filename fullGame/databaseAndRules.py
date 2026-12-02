"""Shared game data and rule helpers for Total Conquest."""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


# ---------------------------------------------------------------------------
# Troops
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TroopClass:
    name: str
    category: str
    hp: int
    attack: int
    defense_percent: int
    suggested_cost: int
    role: str
    notes: Tuple[str, ...]


TROOP_CLASSES: Dict[str, TroopClass] = {
    "Riflemen": TroopClass(
        name="Riflemen",
        category="Standard Infantry",
        hp=100,
        attack=22,
        defense_percent=15,
        suggested_cost=100,
        role="All-purpose combat unit.",
        notes=(
            "Balanced health, attack, and defense.",
            "Relatively inexpensive to recruit.",
            "Effective in most combat situations.",
            "The backbone of every army.",
        ),
    ),
    "Assault Squad": TroopClass(
        name="Assault Squad",
        category="Offensive Infantry",
        hp=85,
        attack=35,
        defense_percent=8,
        suggested_cost=150,
        role="High-damage attacking unit.",
        notes=(
            "High attack power.",
            "Designed for aggressive attacks.",
            "Lower defense than standard infantry.",
            "Best used to overwhelm enemy positions.",
        ),
    ),
    "Heavy Armor": TroopClass(
        name="Heavy Armor",
        category="Main Battle Tanks",
        hp=180,
        attack=30,
        defense_percent=35,
        suggested_cost=350,
        role="Heavy frontline unit.",
        notes=(
            "Extremely high HP and defense.",
            "Strong attack power.",
            "Expensive to recruit.",
            "Excellent for breaking through enemy defenses.",
        ),
    ),
    "Sniper Team": TroopClass(
        name="Sniper Team",
        category="Long-Range Specialists",
        hp=65,
        attack=40,
        defense_percent=5,
        suggested_cost=200,
        role="Precision damage unit.",
        notes=(
            "Very high attack.",
            "Low HP and defense.",
            "Best suited for eliminating weak enemy units.",
            "Could receive bonuses when positioned in certain terrain.",
        ),
    ),
    "Mechanized Infantry": TroopClass(
        name="Mechanized Infantry",
        category="Armored Transport Units",
        hp=130,
        attack=27,
        defense_percent=22,
        suggested_cost=275,
        role="Defensive and mobile support.",
        notes=(
            "Good overall health and defense.",
            "Moderate attack power.",
            "Useful for holding captured territory.",
            "Could receive movement bonuses on open terrain.",
        ),
    ),
}


# ---------------------------------------------------------------------------
# Equipment
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EquipmentItem:
    name: str
    category: str
    effect: str
    price: int


EQUIPMENT_ITEMS: Dict[str, EquipmentItem] = {
    "Combat Helmet": EquipmentItem(
        name="Combat Helmet",
        category="Armor",
        effect="+10 HP",
        price=100,
    ),
    "Reinforced Vest": EquipmentItem(
        name="Reinforced Vest",
        category="Armor",
        effect="+15 Defense",
        price=150,
    ),
    "Assault Rifle": EquipmentItem(
        name="Assault Rifle",
        category="Weapon",
        effect="+10 Attack",
        price=200,
    ),
    "Heavy Machine Gun": EquipmentItem(
        name="Heavy Machine Gun",
        category="Weapon",
        effect="+20 Attack, -1 Movement",
        price=300,
    ),
    "Combat Boots": EquipmentItem(
        name="Combat Boots",
        category="Utility",
        effect="+1 Movement",
        price=150,
    ),
    "Tactical Shield": EquipmentItem(
        name="Tactical Shield",
        category="Defense",
        effect="+20 Defense",
        price=250,
    ),
    "Medical Kit": EquipmentItem(
        name="Medical Kit",
        category="Medical",
        effect="Restores 25% troop HP",
        price=100,
    ),
    "Advanced Medkit": EquipmentItem(
        name="Advanced Medkit",
        category="Medical",
        effect="Restores 50% troop HP",
        price=200,
    ),
    "Explosive Grenade": EquipmentItem(
        name="Explosive Grenade",
        category="Weapon",
        effect="+25 damage to enemy troops",
        price=175,
    ),
    "Sniper Rifle": EquipmentItem(
        name="Sniper Rifle",
        category="Weapon",
        effect="+20 Attack against distant enemies",
        price=275,
    ),
    "Radio Transmitter": EquipmentItem(
        name="Radio Transmitter",
        category="Utility",
        effect="+10% alliance team defense",
        price=200,
    ),
    "Reinforced Plating": EquipmentItem(
        name="Reinforced Plating",
        category="Armor",
        effect="+25 Defense",
        price=350,
    ),
    "Adrenaline Shot": EquipmentItem(
        name="Adrenaline Shot",
        category="Consumable",
        effect="+15 Attack for one battle",
        price=125,
    ),
    "Tactical Drone": EquipmentItem(
        name="Tactical Drone",
        category="Utility",
        effect="Improves enemy troop estimates",
        price=300,
    ),
    "War Banner": EquipmentItem(
        name="War Banner",
        category="Special",
        effect="+10% Attack and Defense for nearby allied troops",
        price=400,
    ),
}


# ---------------------------------------------------------------------------
# Equipment rarities
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class EquipmentRarity:
    name: str
    color: str
    stat_multiplier: float


EQUIPMENT_RARITIES: Dict[str, EquipmentRarity] = {
    "Common": EquipmentRarity(
        name="Common",
        color="Gray",
        stat_multiplier=1.0,
    ),
    "Rare": EquipmentRarity(
        name="Rare",
        color="Blue",
        stat_multiplier=1.25,
    ),
    "Epic": EquipmentRarity(
        name="Epic",
        color="Purple",
        stat_multiplier=1.5,
    ),
    "Legendary": EquipmentRarity(
        name="Legendary",
        color="Gold",
        stat_multiplier=2.0,
    ),
}


# ---------------------------------------------------------------------------
# Inventory
# ---------------------------------------------------------------------------
DEFAULT_INVENTORY_CAPACITY = 50
INVENTORY_RULES: Dict[str, str] = {
    "starting_capacity": "50 slots",
    "equipment_limit": "50 items",
    "item_space": "Each equipment item or consumable occupies 1 inventory slot.",
    "duplicate_items": "Each duplicate item takes 1 slot.",
    "full_inventory": "Cannot collect additional items.",
    "selling_items": "Selling items frees up inventory space.",
    "equipment_upgrades": "Replace existing equipment.",
}


# ---------------------------------------------------------------------------
# Leaderboard
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LeaderboardEntry:
    player: str
    score: int


LEADERBOARD_DISPLAY_LIMIT = 5
LEADERBOARD_DISPLAY_POSITION = "top-right"
LEADERBOARD_DISPLAY_FIELDS: Tuple[str, ...] = ("rank", "player", "score")
LEADERBOARD_RULES: Dict[str, str] = {
    "ordering": "Highest score first.",
    "display_limit": "Show the top 5 players.",
    "rank": "Rank is determined by position in the score ordering.",
}


# ---------------------------------------------------------------------------
# Match rules
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class GameRule:
    number: int
    category: str
    text: str


MOVEMENT_RULES: Dict[int, str] = {
    1: "Players can move troops to any adjacent square.",
    2: "Players cannot move to squares that are not directly adjacent.",
    3: "Players can only move during their turn.",
}

COMBAT_RULES: Dict[int, str] = {
    4: "Players can attack enemy players occupying adjacent squares.",
    5: "Players cannot attack enemies that are too far away.",
    6: "Combat results are determined by troop strength, stats, and attack multipliers.",
}

SHOP_AND_INVENTORY_RULES: Dict[int, str] = {
    7: "Players can purchase items from the shop.",
    8: "Purchased items are stored in the player's inventory.",
    9: "Players can equip items to give their troops additional buffs.",
    10: "Items can only be equipped through the inventory.",
}

RECRUITMENT_RULES: Dict[int, str] = {
    28: "Players can recruit one troop class by paying its suggested cost.",
    29: "A recruited troop adds its HP to the player's troop strength.",
}

ALLIANCE_AND_TRUCE_RULES: Dict[int, str] = {
    11: "Players can propose a five-minute truce to another player.",
    12: "A truce only becomes active if the other player accepts.",
    13: "While a truce is active, the two players cannot attack each other.",
    14: "All players are notified when a truce is accepted or broken.",
    15: "Players receive a notification when someone proposes a truce to them.",
}

FORFEIT_RULES: Dict[int, str] = {
    16: "Players can forfeit at any point during the match.",
    17: "Forfeiting removes the player from the current match.",
    18: "Once a player forfeits, they can no longer participate in that match.",
}

TURN_SYSTEM_AND_TIME_LIMIT_RULES: Dict[int, str] = {
    19: "Players take turns in the order they joined the match.",
    20: "Only the current player can perform actions during their turn.",
    21: "Players must finish their turn before the timer runs out.",
    22: "If a player runs out of time, they randomly lose one troop.",
    23: "The next player takes their turn once the previous player finishes or times out.",
}

MAP_VISIBILITY_AND_NOTIFICATION_RULES: Dict[int, str] = {
    24: "Players can see nearby enemy movements and actions.",
    25: "Players cannot see actions happening too far away.",
    26: "Truce requests appear as pop-up notifications.",
    27: "All players receive a notification when a truce is established or broken.",
}


RULE_SECTIONS: Dict[str, Dict[int, str]] = {
    "Movement": MOVEMENT_RULES,
    "Combat": COMBAT_RULES,
    "Shop and Inventory": SHOP_AND_INVENTORY_RULES,
    "Alliances and Truces": ALLIANCE_AND_TRUCE_RULES,
    "Forfeiting": FORFEIT_RULES,
    "Turn System and Time Limits": TURN_SYSTEM_AND_TIME_LIMIT_RULES,
    "Map Visibility and Notifications": MAP_VISIBILITY_AND_NOTIFICATION_RULES,
    "Recruitment": RECRUITMENT_RULES,
}


GAME_RULES: Tuple[GameRule, ...] = tuple(
    GameRule(number, category, text)
    for category, rules in RULE_SECTIONS.items()
    for number, text in rules.items()
)
RULES_BY_NUMBER: Dict[int, GameRule] = {
    rule.number: rule
    for rule in GAME_RULES
}


# ---------------------------------------------------------------------------
# Rule lookups and board helpers
# ---------------------------------------------------------------------------
def get_game_rule(number: int) -> GameRule:
    """Return a numbered rule, or raise ValueError for an unknown rule."""
    try:
        return RULES_BY_NUMBER[number]
    except KeyError:
        raise ValueError("Unknown game rule: {}".format(number)) from None


def is_adjacent(
    from_square: Tuple[int, int],
    to_square: Tuple[int, int],
) -> bool:
    """Return whether distinct board squares touch by edge or corner."""
    from_row, from_column = from_square
    to_row, to_column = to_square
    return from_square != to_square and max(
        abs(from_row - to_row),
        abs(from_column - to_column),
    ) == 1


def can_move_troop(
    from_square: Tuple[int, int],
    to_square: Tuple[int, int],
    is_current_turn: bool,
) -> bool:
    """Apply the movement rules for one troop move."""
    return bool(is_current_turn and is_adjacent(from_square, to_square))


def can_attack(
    attacker_square: Tuple[int, int],
    defender_square: Tuple[int, int],
) -> bool:
    """Apply the adjacent-square combat range rule."""
    return is_adjacent(attacker_square, defender_square)


# ---------------------------------------------------------------------------
# Multiplayer match rules
# ---------------------------------------------------------------------------
BOARD_SIZE = 16
MAX_MATCH_PLAYERS = 4
STARTING_TROOPS = 100
STARTING_RESOURCES = 500
TURN_RESOURCE_INCOME = 50
TIMEOUT_TROOP_LOSS = 10
TURN_DURATION_SECONDS = 120
SHOP_ITEMS: Dict[str, Tuple[int, float]] = {
    "Common Sword": (100, 0.1),
    "Rare Armor": (250, 0.25),
    "Epic Banner": (400, 0.5),
}


@dataclass(frozen=True)
class CombatResult:
    attacker_loss: int
    defender_loss: int
    attacker_remaining: int
    defender_remaining: int
    winner_id: Optional[int]


def create_match_player(
    player_id: int,
    name: str,
    position: Tuple[int, int],
) -> dict:
    """Create the authoritative initial game state for one multiplayer player."""
    row, column = position
    if not (0 <= row < BOARD_SIZE and 0 <= column < BOARD_SIZE):
        raise ValueError("Player starting position is outside the board.")
    return {
        "id": player_id,
        "name": name,
        "pos": [row, column],
        "troops": STARTING_TROOPS,
        "resources": STARTING_RESOURCES,
        "equipment_bonus": 1.0,
        "inventory": [],
        "active": True,
        "has_moved": False,
        "has_attacked": False,
    }


def is_adjacent_square(
    first: Tuple[int, int],
    second: Tuple[int, int],
) -> bool:
    """Return whether two distinct squares touch by edge or corner."""
    return is_adjacent(first, second)


def validate_move(
    position: object,
    current_position: Tuple[int, int],
    occupied_positions: set[Tuple[int, int]],
    has_moved: bool,
) -> Optional[str]:
    """Return an error message for an invalid move, or None when it is valid."""
    if (
        not isinstance(position, list)
        or len(position) != 2
        or any(type(value) is not int for value in position)
    ):
        return "Choose a valid map square."
    row, column = position
    if not (0 <= row < BOARD_SIZE and 0 <= column < BOARD_SIZE):
        return "That square is outside the map."
    if has_moved:
        return "You have already moved this turn."
    if not is_adjacent_square(current_position, (row, column)):
        return "Move to one adjacent square."
    if (row, column) in occupied_positions:
        return "That square is occupied."
    return None


def resolve_combat(
    attacker_id: int,
    attacker_troops: int,
    attacker_bonus: float,
    defender_troops: int,
    defender_bonus: float,
) -> CombatResult:
    """Calculate troop losses using the match's deterministic combat formula."""
    if attacker_troops < 0 or defender_troops < 0:
        raise ValueError("Troop counts cannot be negative.")
    if attacker_bonus <= 0 or defender_bonus <= 0:
        raise ValueError("Combat bonuses must be positive.")
    defender_loss = min(
        defender_troops,
        max(1, int(attacker_troops * attacker_bonus * 0.4)),
    )
    attacker_loss = min(
        attacker_troops,
        max(1, int(defender_troops * defender_bonus * 0.2)),
    )
    attacker_remaining = attacker_troops - attacker_loss
    defender_remaining = defender_troops - defender_loss
    winner_id = (
        attacker_id if defender_remaining == 0 and attacker_remaining > 0 else None
    )
    return CombatResult(
        attacker_loss=attacker_loss,
        defender_loss=defender_loss,
        attacker_remaining=attacker_remaining,
        defender_remaining=defender_remaining,
        winner_id=winner_id,
    )


def purchase_shop_item(player: dict, item_name: object) -> Optional[str]:
    """Apply a shop purchase to player state, or return a user-facing error."""
    if not isinstance(item_name, str) or item_name not in SHOP_ITEMS:
        return "That item is not available."
    if len(player["inventory"]) >= DEFAULT_INVENTORY_CAPACITY:
        return "Your inventory is full."
    cost, bonus = SHOP_ITEMS[item_name]
    if player["resources"] < cost:
        return "You cannot afford that item."
    player["resources"] -= cost
    player["equipment_bonus"] += bonus
    player["inventory"].append(item_name)
    return None


def recruit_troop(player: dict, troop_class_name: object) -> Optional[str]:
    """Recruit one troop class, charging its cost and adding its HP to troop strength."""
    if not isinstance(troop_class_name, str) or troop_class_name not in TROOP_CLASSES:
        return "That troop class is not available."
    troop_class = TROOP_CLASSES[troop_class_name]
    if player["resources"] < troop_class.suggested_cost:
        return "You cannot afford that troop class."
    player["resources"] -= troop_class.suggested_cost
    player["troops"] += troop_class.hp
    return None


def recruit_troops(player: dict, troop_class_name: object) -> Optional[str]:
    """Compatibility alias for recruiting one troop class."""
    return recruit_troop(player, troop_class_name)


def apply_turn_end(player: dict, timed_out: bool = False) -> None:
    """Apply income or timeout loss, then reset per-turn action flags."""
    if timed_out:
        player["troops"] = max(0, player["troops"] - TIMEOUT_TROOP_LOSS)
        if player["troops"] == 0:
            player["active"] = False
    elif player["active"]:
        player["resources"] += TURN_RESOURCE_INCOME
    player["has_moved"] = False
    player["has_attacked"] = False


def forfeit_player(player: dict) -> None:
    """Remove a player from the active match."""
    player["active"] = False


def determine_winner(active_player_ids: list[int]) -> Optional[int]:
    """Return the sole active player, or None if the match has no sole winner."""
    return active_player_ids[0] if len(active_player_ids) == 1 else None
