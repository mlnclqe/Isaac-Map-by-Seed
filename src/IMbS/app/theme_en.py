"""English display text. Floor, mode and player identifiers are shared with theme.py."""

from . import theme

FLOOR_GROUPS = tuple(zip(
    ("Chapter 1", "Chapter 2", "Chapter 3", "Chapter 4", "Chapter 4.5", "Chapter 5",
     "Chapter 6", "Final Floors", "Ascent", "Greed"),
    (floors for _, floors in theme.FLOOR_GROUPS),
))
OPTIONAL_FLOORS = {"Blue Womb": "Special entrance to Hush. The door opens if you defeat Mom's Heart within 30 minutes."}
MODE_CHOICES = ((theme.MODE_AUTO, "Auto"), (theme.MODE_MANUAL, "Manual"))
GREED_FLOOR_UNSUPPORTED = "This floor is unavailable in Greed mode."
NOT_IN_GREED = "The Shop and Ultra Greed are exclusive to Greed and Greedier."
CATALOG_TITLE = "Sprite Catalog"
CATALOG_NOTE = "Sprite catalog: the artwork used by the app."
VISITED_HELP_TITLE = "Visited Rooms"
VISITED_HELP = (
    "These visits affect the Planetarium chance on later floors.",
    "Skipping a Treasure Room raises the chance. Visiting one lowers it. The chance stops rising after a Planetarium visit.",
)
SETUP_HINT = "Enter what the character had when entering this floor."
SETUP_HINT_FIRST = "First floor: no keys or coins and full health. Choose the character."
SETUP_VISITED = "Rooms you visited on {floor}"
SETUP_HINT_GREED = ("Greed: keys, coins, health and Treasure Room visits do not affect the map. "
                    "Tainted Keeper, Black Candle and R Key affect the result.")
ITEM_CRYSTAL_BALL = "Crystal Ball — +15 to Planetarium chance. Skipping a Treasure Room guarantees a Planetarium"
ITEM_MAGIC_8_BALL = "Magic 8 Ball — +15% Planetarium chance"
ITEM_TELESCOPE_LENS_CYCLE = ("Telescope Lens — +9% Planetarium chance. Keeps the chance after the first Planetarium visit")
ITEM_KNIFE_PIECE = "Knife Piece 1 — Changes generation on Mines II / Ashpit II"
ITEM_DAMOCLES = "Damocles — Double items"
ITEM_BLACK_CANDLE = "Black Candle — No curses"
ITEM_LUNA = "Luna — A second Super Secret Room"
ITEM_R_KEY = "R Key — The run has restarted"
TRINKET_CHOICES = (
    (110, "Silver Dollar — Shops appear on Womb I and II (Utero, Scarred Womb)"),
    (111, "Bloody Crown — Treasure Rooms appear on Womb I and II (Utero, Scarred Womb)"),
    (161, "Wicked Crown — A Shop and Treasure Room appear in Sheol"),
    (155, "Holy Crown — A Shop and Treasure Room appear in Cathedral"),
    (82, "Golden Horse Shoe — 15.9% chance of two Treasure Room items, or 30.7% if golden or with Mom's Box"),
    (112, "Pay to Win — A Restock Machine appears in the Treasure Room"),
    (61, "The Left Hand — All chests on the floor become Red Chests"),
    (159, "Gilded Key — All chests become Locked Chests. The Left Hand takes priority"),
    (151, "Flat File — Spiked Chests become Mimic Chests. The Left Hand takes priority"),
    (102, "Fragmented Card — An additional Secret Room"),
    (146, "Devil's Crown — The Treasure Room offers Devil Room items for hearts"),
    (187, "Broken Glasses — 50% chance of an extra blind item in the Treasure Room"),
    (91, "Meconium — All poops on the floor become black"),
    (7, "Rosary Bead — The Bible chance is +45% in the Library and +13% in the Shop"),
)
DICE_FACE_TITLE = "Dice Room: {pips}"
DICE_FACE_EFFECTS = {
    1: "Rerolls all of Isaac's active and passive items.",
    2: "Rerolls all pickups in this room, like the D20.",
    3: "Rerolls pickups and trinkets on the floor, excluding Devil and Angel Rooms, Black Markets and crawl spaces.",
    4: "Rerolls pedestal items across the floor, like The D6, with the same exclusions.",
    5: "Rerolls and restarts the floor, like Forget Me Now.",
    6: "Combines the effects of pips 1, 3 and 4.",
}
REROLLED = "Floor rebuilt ({count} times)"
REROLLED_NOTE = "Rebuilt ×{count}"
REROLL_UNDONE = "Restored the floor to its previous layout"
ITEMS_PEDESTAL = "Pedestal item"
ITEMS_BOSS = "Boss reward"
ITEMS_SHOP = "For sale"
ITEMS_CRANE = "Crane Game prize"
SHOP_SALE_NOTE = "Prices include the Shop's sale slot and any Steam Sale discount held by the character."
SHOP_GREED_NOTE = ("From this floor on, roughly one in six Shops contains Greed or Super Greed instead of a shopkeeper. "
                   "The room seed alone cannot predict this.")
MORE_OPTIONS_TITLE = "With More Options"
MORE_OPTIONS_NOTE = ("Entering this room for the first time with More Options replaces it with the two-item layout "
                     "and the items shown here.")
POCKET_TITLE = "Cards and Pills"
HORSE_PILL_NOTE = "Horse Pill"
ITEMS_APPROXIMATE = "Estimate: the saved item pools are unavailable. Items picked up earlier can change the result."
AUTO_MID_RUN = "The run started on a later floor. Earlier floors are unknown, so the map may differ from the game."
AUTO_NOT_DESCENDED = ("You have not reached the next floor. The current floor was rebuilt from the save.\n"
                      "Go down a floor and click Next Floor again. If this floor was rebuilt, select Floor Rebuilt.")
AUTO_GREED = "Greed mode is not supported for this save."
RUN_IMPORT_NONE = ("No run save was found. The game saves when you enter a floor or choose Save & Quit. "
                   "If your saves are elsewhere, select their folder in Settings.")
RUN_IMPORT_UNKNOWN_FLOOR = "This floor from the save is not supported."
RUN_IMPORT_USED = "Player from the save: {coins} coins, {keys} keys"
SAVES_CHANGED = "Save folder updated. The app will read your progress and run from this folder."
PLAYER_HELP = (
    "Enter what the character had when entering the floor. These settings affect special rooms.",
    "KEYS 2+", "• Affects Dice Rooms and Vaults.", "• Vaults require at least two keys.", "",
    "COINS 5+", "• Affects Arcades. Cain with Birthright is an exception.",
    "• Arcades and Vaults appear on even floors (II), or odd floors (I) on the alternate path.", "",
    "HP", "• {full}{full}{full} — at least as many hearts as red containers.",
    "• {full}{empty}{empty} — fewer hearts than containers.",
    "• {half} — half a red heart or less, with no Soul Hearts.",
    "• Soul Hearts {soul} count toward full health.",
    "• Characters without red heart containers always count as {full}{full}{full}.",
    "• Full health affects Challenge Rooms, Sacrifice Rooms and Dice Rooms.",
    "• Low health affects Isaac's Room and Barren Rooms.",
)
CHARACTER_HELP_TITLE = "Character"
CHARACTER_HELP = (
    "Only these characters affect the map.",
    "• Cain with Birthright always gets a special Arcade instead of a Vault, regardless of coins.",
    "• Both forms of Lazarus affect Sacrifice Rooms at any health.",
    "• Tainted Keeper has his own Shops.",
    "• Characters with no red heart containers count as having full health.",
)
ROOM_TYPE_TITLES = dict(enumerate((
    "", "Normal Room", "Shop", "Error Room", "Treasure Room", "Boss Room", "Miniboss Room", "Secret Room",
    "Super Secret Room", "Arcade", "Curse Room", "Challenge Room", "Library", "Sacrifice Room", "Devil Room",
    "Angel Room", "Crawl Space", "Boss Rush", "Isaac's Room", "Barren Room", "Vault", "Dice Room", "Black Market",
    "Greed Exit", "Planetarium", "Teleporter", "Teleporter Exit", "Secret Exit", "Blue Room", "Ultra Secret Room",
    "Deathmatch",
)))
GAME_FOUND_HOW = {"auto": "automatically", "picked": "from the selected file"}
GAME_FOUND = ("Game found {how}:", "{folder}", "Room data, boss pools and icons are ready in the cache.")
GAME_FOUND_NO_ICONS = "Room icons could not be loaded. The map will use text labels."
GAME_NEWER = "Your game ({game}) is newer than the version this map was built for ({reference}). Maps may be inaccurate."
GAME_OLDER = "Your game ({game}) is older than the version this map was built for ({reference}). Maps may be inaccurate."
GAME_NOT_FOUND = ("Could not find The Binding of Isaac: Repentance+ automatically.",
                  "Select isaac-ng.exe in the game folder. The app will remember the location.")
GAME_WRONG_FOLDER = ("The selected folder does not contain resources\\packed\\afterbirthp.a.",
                     "Select isaac-ng.exe from the game folder.")
GAME_READ_FAILED = ("Could not read game files from:", "{folder}", "{error}")
SAVES_NOT_FOUND = ("No game saves were found in Documents\\My Games\\Binding of Isaac Repentance+.",
                   "Select a different folder in Settings if your saves are stored elsewhere.")
SAVES_EMPTY = ("No game saves were found in the selected folder.", "Use this folder anyway?")

WEB_TEXT = {
    "app_name": theme.TITLE, "app_by": "by Suri", "seed": "Seed", "settings": "Settings",
    "show_version_warning": "Show the game version mismatch warning",
    "image_sources": "Some icons are from The Binding of Isaac: Rebirth Wiki on wiki.gg and Fandom.",
    "interface_language": "Interface language",
    "start": "Start", "next": "Next Floor", "new_run": "New Run", "generate": "Generate",
    "next_floor": "Next Floor", "floor": "Floor", "run_floors": "RUN FLOORS", "now": "current",
    "floor_pick": "Choose Floor", "floor_pick_hint": "Choose the floor to generate.",
    "pills": "RUN PILLS", "pills_note": "Each color gets one effect per run. PHD and False PHD can change it on use.",
    "from_save": "From the game save", "bombs": "Bombs. Do not affect generation.",
    "planetarium_chance": "Planetarium chance on the next floor.",
    "auto_hint": "Start a run or enter the next floor in the game, then click Start. The app reads the game save.",
    "auto_placeholder": "Start a run in the game and click Start",
    "manual_placeholder": "Enter a seed, choose a floor and click Generate",
    "map_hint": "click a room to see its items", "rooms": "rooms",
    "zoom_in": "Zoom in", "zoom_out": "Zoom out", "fit": "Fit map",
    "close": "Close", "items": "ITEMS", "no_layout": "This room has no layout.", "room": "Room {n}",
    "setup_items": "ITEMS", "setup_trinkets": "TRINKETS", "setup_character": "CHARACTER", "help": "Help",
    "cancel": "Cancel", "back": "Back", "ok": "OK", "keys": "Keys", "coins": "Coins", "hp": "HP", "from_game": "from the game",
    "export": "Export", "game_folder": "Game Folder", "saves_folder": "Save Folder", "pick": "Choose…",
    "auto": "Auto", "not_found": "not found", "found_auto": "Found automatically", "picked": "Selected manually",
    "game_auto_failed": "The game was not found automatically. The selected folder is still in use.",
    "pick_game": "Select isaac-ng.exe", "pick_saves": "Game save folder", "all_files": "All files",
    "pick_again": "Choose Again", "pick_folder": "Choose Folder", "later": "Later", "use": "Use",
    "choose_exe": "Select isaac-ng.exe", "preparing": "Reading game files…", "generating": "Generating…",
    "generated": "Done", "exported": "Saved to {path}", "invalid_seed": "Invalid Isaac seed",
    "floor_unsupported": "This floor is not supported.", "last_floor": "This is the last floor in the list.",
    "labyrinth": "{floor} has Curse of the Labyrinth (XL) and includes {skipped}. Choose {floor}.",
    "game_missing": "Game files were not found. Select isaac-ng.exe in Settings.",
    "generation_failed": "Could not generate the floor: {error}", "error": "Error",
    "pic_hint": "Hover over an icon to see what it affects.", "floor_optional": "special entrance",
    "reroll_button": "Used it. Rebuild Floor", "reroll_undo": "Undo",
    "reroll_hint": "Click after stepping on the die to rebuild the floor.", "rerolled": "rebuilt ×{count}",
    "rebuild_button": "Floor Rebuilt", "rebuild_hint": "Click if the floor was generated again.",
    "no_floors": "Floors you generate will appear here.", "saves_title": "Game Saves",
    "game_title": "Game Files", "copied": "Copied: {text}",
    "backup_broken": "The save for this floor could not be read.",
    "trinket_title": "TRINKET", "trinket_next_note": "The game gives this trinket if you reach the room before obtaining another one.",
    "trinket_unknown": "Random trinket. Its identity is known on the first floor or from a run save in Auto mode.",
    "copy_run": "Copy seed, difficulty and floor", "open_output_folder": "Open export folder",
    "start_mark": "START", "health_low_label": "½ heart or less, with no Soul Hearts",
}


def coins(price: int) -> str:
    return "" if price <= 0 else f"{price} coin" if price == 1 else f"{price} coins"
