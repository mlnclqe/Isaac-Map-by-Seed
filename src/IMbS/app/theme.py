"""Fixed texts and option lists of the app (its colours and fonts are in app/web/app.css)."""

from __future__ import annotations

from pathlib import Path

from ..paths import DATA_DIR as PROJECT_DIR
OUTPUT_DIR = PROJECT_DIR / "output"

TITLE = "Isaac Map by Seed"  # app name: window title bar and the header in the window
# Shown under the title only when the installed game differs from the build the rules were checked on.
# {game} is the installed version, {reference} the checked one.
GAME_NEWER = "Ваша версия игры ({game}) новее поддерживаемой ({reference}). Карта может быть неточной."
GAME_OLDER = "Ваша версия игры ({game}) старее поддерживаемой ({reference}). Карта может быть неточной."

# Floors in the dropdown; ones the generator does not support show a message instead.
FLOOR_CHOICES = (
    "Basement I", "Basement II", "Caves I", "Caves II", "Depths I", "Depths II", "Womb I", "Womb II",
    "Blue Womb", "Sheol", "Cathedral", "Dark Room", "The Chest", "The Void",
    "Ascent Mausoleum II / Ascent Gehenna II", "Ascent Depths II", "Ascent Depths I", "Ascent Caves II", "Ascent Caves I", "Ascent Basement II",
    "Ascent Basement I", "Home",
    "Downpour I / Dross I", "Downpour II / Dross II", "Mines I / Ashpit I", "Mines II / Ashpit II",
    "Mausoleum I / Gehenna I", "Mausoleum II / Gehenna II", "Corpse I", "Corpse II",
    "The Shop", "Ultra Greed",
)
# The floor picker in manual mode: one card per chapter, in the order a run meets them. Every floor of FLOOR_CHOICES
# is here exactly once -- the picker is the whole list, not a shortcut to part of it (tests/test_app.py checks that).
# The second name of a card's row is the alternative path of that chapter (Downpour under Basement, and so on).
FLOOR_GROUPS = (
    ("Глава 1", ("Basement I", "Basement II", "Downpour I / Dross I", "Downpour II / Dross II")),
    ("Глава 2", ("Caves I", "Caves II", "Mines I / Ashpit I", "Mines II / Ashpit II")),
    ("Глава 3", ("Depths I", "Depths II", "Mausoleum I / Gehenna I", "Mausoleum II / Gehenna II")),
    ("Глава 4", ("Womb I", "Womb II", "Corpse I", "Corpse II")),
    ("Глава 4.5", ("Blue Womb",)),
    ("Глава 5", ("Sheol", "Cathedral")),
    ("Глава 6", ("Dark Room", "The Chest")),
    ("Финальные", ("The Void", "Home")),
    ("Восхождение", ("Ascent Mausoleum II / Ascent Gehenna II", "Ascent Depths II", "Ascent Depths I",
                     "Ascent Caves II", "Ascent Caves I", "Ascent Basement II", "Ascent Basement I")),
    ("Greed", ("The Shop", "Ultra Greed")),
)
# Floors whose button is drawn as the chapter's other path (the blue route), so a card shows both ways down.
ALT_PATH_FLOORS = frozenset({"Downpour I / Dross I", "Downpour II / Dross II", "Mines I / Ashpit I",
                             "Mines II / Ashpit II", "Mausoleum I / Gehenna I", "Mausoleum II / Gehenna II",
                             "Corpse I", "Corpse II"})
# "Next Floor" where the list order is not the way down (None: the run ends there).
FLOOR_AFTER = {"Sheol": "Dark Room", "Cathedral": "The Chest", "Dark Room": None, "The Chest": None, "The Void": None,
               "Corpse II": None, "Home": None}
# Floors with a door of their own: not on the way down unless the run opens them. Auto mode leaves them out of the
# floors-ahead list entirely (it follows the game, so the floor shows up once it is really played); manual mode lists
# them greyed with this note, because "Следующий этаж" does offer them.
OPTIONAL_FLOORS = {
    "Blue Womb": "Особый вход: дверь в Blue Womb (к Hush) открывается, только если победить Маму / Сердце "
                 "до 30 минут забега. Иначе сразу идёт Sheol / Cathedral.",
}
# An alt-path choice names both chapters of a level; the seed decides which one the run really has.
ALT_FLOOR_LABELS = {label: label.split(" / ")[0] for label in FLOOR_CHOICES if " / " in label}
KEYS_CHOICES = ("0–1", "2+")
# Two thresholds read out of the exe sit on this one number: 5 lets an Arcade appear (0x33C035) and 20 lifts
# the Greed-room chance from 1.0 to 1.05 (0x33D1EF, read 2026-10-23).
COINS_CHOICES = ("0–4", "5–19", "20+")
HEALTH_FULL = "Full"
# "Low": less than one red heart and no soul hearts, or no containers at all with at most one soul heart (The Lost
# and friends) -- a bedroom can then appear 1 time in 5 (special_rooms.is_low_health). The text changed on 2026-10-02
# with the rule; the saved settings keep the old string, so the controller treats anything but the first two choices
# as "low" rather than comparing with this one.
HEALTH_LOW = "≤½ ♥, без синих"
HEALTH_CHOICES = (HEALTH_FULL, "Not full", HEALTH_LOW)  # button order; the logic checks the value, not the position
# (value, button text). Greed modes are listed but not generated yet.
DIFFICULTY_CHOICES = (("NORMAL", "Normal"), ("HARD", "Hard"), ("GREED", "Greed"), ("GREEDIER", "Greedier"))
GENERATED_DIFFICULTIES = ("NORMAL", "HARD", "GREED", "GREEDIER")
# The seed that shows the sprite catalogue instead of a floor (core.seeds.CATALOG_SEED_TEXT).
CATALOG_TITLE = "Каталог спрайтов"
CATALOG_NOTE = "Каталог спрайтов: все картинки, которые рисует программа"
GREED_DIFFICULTIES = ("GREED", "GREEDIER")
# Greed has one floor per chapter; "Next Floor" follows this order there.
GREED_FLOOR_ORDER = ("Basement I", "Caves I", "Depths I", "Womb I", "Sheol", "The Shop", "Ultra Greed")
GREED_ONLY_FLOORS = ("The Shop", "Ultra Greed")
GREED_FLOOR_UNSUPPORTED = "В режиме Greed нет этого этажа (Greed: Basement, Caves, Depths, Womb, Sheol, The Shop, Ultra Greed)"
NOT_IN_GREED = "The Shop и Ultra Greed бывают только в режиме Greed / Greedier"
# Character buttons: only these groups change floor generation (found in the game code).
# (value, name shown under the buttons, icon file in render/assets/characters; icons are cut from the game's co-op menu).
CHARACTER_OTHER = "other"
CHARACTER_NO_RED_HEARTS = "no_red_hearts"
# (value, name, the PlayerTypes whose faces the button shows: render/assets/characters/faces, from the co-op menu).
CHARACTER_GROUPS = (
    (CHARACTER_OTHER, "Other characters", (0,)),
    ("cain_birthright", "Cain with Birthright", (2,)),
    ("lazarus", "Lazarus / Lazarus Risen", (8,)),
    ("tainted_keeper", "Tainted Keeper", (33,)),
    (CHARACTER_NO_RED_HEARTS, "No red heart containers", (4, 10, 16, 25, 31, 35, 36)),
)
# The list next to the no-red-hearts faces: its title and the names in the order of the faces above
# (the first three in the left column, the next three in the right one, the last under both).
NO_RED_HEARTS_TITLE = "No red heart containers:"
NO_RED_HEARTS_NAMES = ("???", "The Lost", "The Forgotten", "Tainted ???", "Tainted Lost", "Tainted Forgotten",
                       "Tainted Bethany")
# PlayerType id the generator gets for each group (0 = no special rule).
CHARACTER_TYPES = {"cain_birthright": 2, "lazarus": 8, "tainted_keeper": 33}
# Room types whose visit changes later floors (list order and names shown in "Visited rooms").
# Found in the game code: only entering a Treasure Room or a Planetarium is counted for later floors
# (it sets the Planetarium chance); other visited rooms do not change generation.
VISIT_TRACKED_ROOMS = {4: "Treasure Room", 24: "Planetarium"}

# Help window of the "Visited rooms" list: one string per paragraph.
VISITED_HELP_TITLE = "Посещенные комнаты"
VISITED_HELP = (
    "Влияет на шанс появления планетария на следующих этажах.",
    "Пропущенная сокровищница шанс повышает, посещённая - понижает. После посещённого планетария шанс "
    "больше не растёт.",
)

# The window that opens on Generate / Next floor.
SETUP_TITLE = "{floor}"  # {floor} is the floor being generated
SETUP_HINT = "Что было у персонажа, когда он спускался на этот этаж."
SETUP_HINT_FIRST = "Первый этаж: ключей и монет ещё нет, здоровье полное. Выберите только персонажа."
SETUP_VISITED = "Что вы посетили на этаже {floor}"
# Greed / Greedier: the floor is a fixed map; only these change what the app shows (checked in the generator).
SETUP_HINT_GREED = ("Greed: карта этажа не зависит от ключей, монет, здоровья и сокровищниц. Важны только Tainted "
                    "Keeper (в магазине ключи и бомбы вместо сердец), Black Candle и R Key.")
GREED_CHARACTERS = (CHARACTER_OTHER, "tainted_keeper")
GREED_ITEMS = ("black_candle", "r_key")
# What each item does to the map, in numbers the generator really uses (exe 0x34DBD0 for the Planetarium chance).
# They are shown in the setup card's one-line hint, so each has to fit two lines there.
ITEM_CRYSTAL_BALL = ("Crystal Ball — +15 к шансу планетария. Если сокровищница пропущена, то планетарий гарантирован")
ITEM_MAGIC_8_BALL = "Magic 8 Ball — +15% к шансу планетария"
ITEM_TELESCOPE_LENS_CYCLE = "Telescope Lens — +9% к шансу планетария. Сохраняет шанс планетария после посещения первого"
ITEM_KNIFE_PIECE = "Knife Piece 1 — На Mines II / Ashpit II меняет генерацию"
ITEM_DAMOCLES = "Damocles — Двойные артефакты"
# What stepping on the Dice Room slab does, by its pips (wiki, Repentance).
DICE_FACE_EFFECTS = {
    1: "Перебрасывает все предметы Исаака (активные и пассивные).",
    2: "Перебрасывает все пикапы в этой комнате (как D20).",
    3: "Перебрасывает все пикапы и брелоки на всём этаже (кроме комнат Дьявола/Ангела, Black Market и подвалов).",
    4: "Перебрасывает все предметы на пьедесталах на всём этаже (как D6; те же исключения).",
    5: "Перебрасывает и перезапускает этаж (как Forget Me Now).",
    6: "Всё сразу: предметы Исаака, пикапы/брелоки и пьедесталы этажа (эффекты 1, 3 и 4).",
}
DICE_FACE_TITLE = "Кубик: {pips}"
# The floor made again from its seed stepped once (generation.run.generate ``rerolls``). The Dice Room's five pips do
# it, and so does anything else that rebuilds the floor without leaving it -- Forget Me Now («таблетка») above all.
REROLL_BUTTON = "Использовал — перестроить этаж"
REROLL_UNDO = "Отменить"
REROLL_HINT = "Нажмите, когда встанете на кубик: карта этажа сменится на новую, как в игре."
REROLLED = "Этаж перестроен (раз: {count})"
REROLLED_NOTE = "Перестроен ×{count}"
REROLL_UNDONE = "Этаж вернулся к виду до перестройки"
REBUILD_BUTTON = "Этаж перестроен"
REBUILD_HINT = "Нажмите, если этаж построился заново."
# Predicted items in the room panel.
ITEMS_PEDESTAL = "Предмет"
ITEMS_BOSS = "Награда за босса"
ITEMS_SHOP = "В продаже"
ITEMS_CRANE = "В автомате с краном"
SHOP_SALE_NOTE = "Цены уже включают распродажный слот магазина и скидку Steam Sale, если предмет есть у персонажа."


def coins(price: int) -> str:
    """A price the way the window writes it: 1 монета, 3 монеты, 15 монет."""

    if price <= 0:
        return ""
    tail, hundreds = price % 10, price % 100
    if 11 <= hundreds <= 14 or tail == 0 or tail >= 5:
        return f"{price} монет"
    return f"{price} монета" if tail == 1 else f"{price} монеты"
# Greed instead of the shopkeepers: 8 of 46 dumped shops from level 4 on, none earlier; the room's seeds do not
# decide it, so it is only mentioned.
SHOP_GREED_LEVEL = 4
SHOP_GREED_NOTE = ("С этого этажа примерно в 1 магазине из 6 вместо продавца ждёт Greed (или Super Greed). "
                   "Заранее это не предсказать: решает не сид комнаты.")
# A Treasure Room entered with More Options becomes a two-item layout (contents.room_swap).
MORE_OPTIONS_TITLE = "Если взять More Options"
POCKET_TITLE = "Карты и таблетки"
HORSE_PILL_NOTE = "конская"
MORE_OPTIONS_NOTE = ("Если войти сюда впервые с More Options, игра заменит комнату на двойную, и здесь будут "
                     "эти предметы вместо обычного.")
ITEMS_APPROXIMATE = ("Примерно: состояние пулов на этом этаже неизвестно (нужен сейв забега), "
                     "предметы, взятые раньше, могут сдвинуть результат.")
MODE_AUTO, MODE_MANUAL = "auto", "manual"
MODE_CHOICES = ((MODE_AUTO, "Авто"), (MODE_MANUAL, "Ручной"))
AUTO_HINT = ("Начните забег в игре (или войдите на следующий этаж), затем нажмите «Начать».\n\n"
             "Сид, сложность, этаж, монеты, ключи, здоровье и предметы берутся из сохранения игры.")
AUTO_MID_RUN = ("Программа запущена не с первого этажа: прошлые этажи неизвестны, поэтому карта может "
                "отличаться от игры.")
AUTO_PLACEHOLDER = "Начните забег в игре и нажмите «Начать»"
AUTO_NOT_DESCENDED = ("Вы ещё не перешли на следующий этаж — этаж построен заново по сохранению.\nСпуститесь в игре и "
                      "нажмите «Следующий этаж» снова. Если этаж перестроился на месте (Forget Me Now, Dice «5»), "
                      "нажмите «Этаж перестроен».")
AUTO_GREED = "Режим Greed пока не поддерживается"
RUN_IMPORT_NONE = ("Сохранение забега не найдено (игра пишет его при входе на этаж и при Save & Quit). "
                   "Если сохранения лежат в другой папке, укажите её в «Настройках»")
RUN_IMPORT_UNKNOWN_FLOOR = "Этаж из сохранения пока не поддерживается"
RUN_IMPORT_SUMMARY = "Из игры: {seed}, {floor}\nмонет {coins}, ключей {keys}, сокровищниц {treasures}"
RUN_IMPORT_USED = "Игрок из игры:\nмонет {coins}, ключей {keys}"
ITEM_BLACK_CANDLE = "Black Candle — Проклятий нет"
ITEM_LUNA = "Luna — Вторая суперсекретная комната"
ITEM_R_KEY = "R Key — Забег перезапущен"
# (trinket id, label); the ids match special_rooms.SILVER_DOLLAR / BLOODY_CROWN / WICKED_CROWN / HOLY_CROWN /
# GOLDEN_HORSE_SHOE / PAY_TO_WIN, room_contents' _THE_LEFT_HAND / _GILDED_KEY and special_rooms.FRAGMENTED_CARD.
TRINKET_CHOICES = (
    (110, "Silver Dollar — магазин на Womb I и II (Utero, Scarred Womb)"),
    (111, "Bloody Crown — сокровищница на Womb I и II (Utero, Scarred Womb)"),
    (161, "Wicked Crown — магазин и сокровищница в Sheol"),
    (155, "Holy Crown — магазин и сокровищница в Cathedral"),
    (82, "Golden Horse Shoe — шанс сокровищницы с двумя предметами — 15,9%; золотой или с Mom's Box — 30,7%"),
    (112, "Pay to Win — В сокровищнице появляется Автомат пополнения(Restock)"),
    (61, "The Left Hand — каждый сундук на этаже становится красным"),
    (159, "Gilded Key — каждый сундук становится запертым, кроме случая с The Left Hand: та сильнее"),
    (151, "Flat File — шипастый сундук становится мимиком, кроме случая с The Left Hand: та сильнее"),
    (102, "Fragmented Card — Дополнительная секретная комната"),
    (146, "Devil's Crown — сокровищница становится красной: предметы в ней из пула Дьявола, за сердца"),
    (187, "Broken Glasses — 50% на шанс появления дополнительного неизвестного артефакта в сокровищнице"),
    (91, "Meconium — каждая куча на этаже становится чёрной"),
    (7, "Rosary Bead — Шанс появления Библии +45% в Библиотеке и +13% в Магазине"),
)
SAVES_CHANGED = "Папка сохранений изменена: достижения и забег читаются из неё"

# Help window for Keys / Coins / Health: one string per paragraph.
PLAYER_HELP_TITLE = "Keys / Coins / Health"
PLAYER_HELP = (
    "Укажите, что было у персонажа, когда он спускался на этаж. "
    "Это влияет только на особые комнаты. Генерация будет некорректной если выбрать не такое же количество, как в игре.",
    "КЛЮЧИ 2+",
    "• Влияет на появление Dice room и Vault.",
    "• Vault без 2 ключей не появится вовсе.",
    "",
    "МОНЕТЫ 5+",
    "• Влияет на появление Arcade. Исключение - Cain с Birthright.",
    "• Arcade и Vault только на чётных этажах (II). При альтернативном пути на нечетных этажах (I).",
    "",
    "HP",
    "• {full}{full}{full} - сердец не меньше, чем красных контейнеров.",
    "• {full}{empty}{empty} - сердец меньше, чем контейнеров.",
    "• {half} - не больше половины красного сердца и ни одного синего.",
    "• Синие сердца {soul} считаются наравне с красными. 3 контейнера, 1 красное и 2 синих - это "
    "{full}{full}{full}. 3 контейнера и 5 синих - тоже.",
    "• Персонажи без красных контейнеров всегда {full}{full}{full}.",
    "• {full}{full}{full} / {full}{empty}{empty} влияет на появление Challenge room, Sacrifice room и Dice room.",
    "• {half} влияет на появление Isaac's room и Barren room.",
)
# PLAYER_HELP: the first paragraph is the intro, then sections split by "", each starting with its heading.
# Section backgrounds in that order (None: the window's own colour).
PLAYER_HELP_BACKGROUNDS = ("#474747", "#33291b", "#3b1f22")

# Help behind the "?" of the character tiles, like the one over the visited rooms: one string per paragraph.
CHARACTER_HELP_TITLE = "Персонаж"
CHARACTER_HELP = (
    "На карту влияют только эти персонажи, остальные её не меняют.",
    "• Cain с Birthright - вместо Vault всегда Arcade, своей вёрстки и без условия на монеты.",
    "• Lazarus (обе формы) - влияет на появление Sacrifice room при любом здоровье.",
    "• Tainted Keeper - свои магазины.",
    "• No red heart containers - здоровье всегда Full.",
)

# Room names on the map and in the room panel.
ROOM_TYPE_TITLES = {
    1: "Обычная комната", 2: "Магазин", 3: "Комната ошибки", 4: "Сокровищница", 5: "Комната босса", 6: "Минибосс",
    7: "Секретная комната", 8: "Суперсекретная комната", 9: "Arcade", 10: "Curse Room",
    11: "Challenge Room", 12: "Library", 13: "Sacrifice Room", 14: "Комната дьявола", 15: "Комната ангела",
    16: "Подвал", 17: "Комната Boss Rush", 18: "Спальня Исаака", 19: "Пустая спальня", 20: "Vault",
    21: "Dice room", 22: "Чёрный рынок", 23: "Выход Greed", 24: "Планетарий", 25: "Телепорт",
    26: "Выход телепорта", 27: "Секретный выход", 28: "Синяя комната", 29: "Ультрасекретная комната",
    30: "Deathmatch",
}

# Messages about the game folder (first start and Settings). {folder}: the game folder, {how}: one of GAME_FOUND_HOW,
# {error}: what went wrong.
GAME_FOUND_HOW = {"auto": "автоматически", "picked": "по выбранному файлу"}
GAME_FOUND = (
    "Игра найдена {how}:",
    "{folder}",
    "Файлы комнат, таблицы боссов и значки скопированы в папку cache. Дальше программа работает без игры.",
)
GAME_FOUND_NO_ICONS = "Значки комнат прочитать не удалось, поэтому на карте вместо них будут буквы."
GAME_NOT_FOUND = (
    "Не удалось автоматически найти The Binding of Isaac: Repentance+.",
    "Укажите файл isaac-ng.exe в папке игры. Программа один раз прочитает из неё нужные файлы и запомнит путь.",
)
GAME_WRONG_FOLDER = (
    "В выбранной папке нет файлов игры (resources\\packed\\afterbirthp.a).",
    "Выберите isaac-ng.exe из папки The Binding of Isaac Rebirth.",
)
GAME_READ_FAILED = ("Не удалось прочитать файлы игры из папки:", "{folder}", "{error}")
SAVES_NOT_FOUND = (
    "Не удалось найти сохранения игры (Documents\\My Games\\Binding of Isaac Repentance+).",
    "Без них программа работает, но не знает ваших открытий и не может взять забег из игры. "
    "Если игра хранит сохранения в другом месте, укажите эту папку. Её всегда можно поменять в «Настройках».",
)
SAVES_EMPTY = ("В выбранной папке нет сохранений игры (persistentgamedata1.dat, gamestate1.dat).",
               "Всё равно использовать её?")

# Short texts of the app window (app/web reads them from here).
WEB_TEXT = {
    "app_name": "Isaac Map by Seed", "app_by": "by Suri", "seed": "Сид", "settings": "Настройки",
    "show_version_warning": "Показывать предупреждение о несовпадении версий игры",
    "interface_language": "Язык интерфейса",
    "image_sources": "Некоторые иконки взяты с The Binding of Isaac: Rebirth Wiki на wiki.gg и Fandom.",
    "copy_run": "Копировать сид, сложность и этаж", "open_output_folder": "Открыть папку экспорта",
    "all_files": "Все файлы", "start_mark": "СТАРТ", "health_low_label": HEALTH_LOW,
    "start": "Начать", "next": "Следующий этаж", "new_run": "Новый забег", "generate": "Сгенерировать",
    "next_floor": "Следующий этаж", "floor": "Этаж", "run_floors": "ЭТАЖИ ЗАБЕГА", "now": "сейчас",
    "floor_pick": "Выбор этажа", "floor_pick_hint": "Выберите этаж, который нужно построить.",
    "pills": "ТАБЛЕТКИ ЗАБЕГА",
    "pills_note": ("Цвет → эффект решается один раз на забег. PHD и False PHD подменяют эффект при использовании, "
                   "здесь показано то, что выпало."),
    "from_save": "Из сохранения игры", "bombs": "Бомбы. На генерацию не влияет",
    "planetarium_chance": "Шанс планетария на следующем этаже.",
    "auto_hint": AUTO_HINT, "auto_placeholder": AUTO_PLACEHOLDER, "manual_placeholder": "Введите сид, выберите этаж и нажмите «Сгенерировать»",
    "map_hint": "нажмите на комнату с предметами, чтобы увидеть их", "rooms": "комнат",
    "zoom_in": "Приблизить", "zoom_out": "Отдалить", "fit": "Вписать карту",
    "close": "Закрыть", "items": "ПРЕДМЕТЫ",
    "no_layout": "У этой комнаты нет раскладки.", "room": "Комната {n}",
    "setup_items": "ПРЕДМЕТЫ", "setup_trinkets": "БРЕЛОКИ", "setup_character": "ПЕРСОНАЖ", "help": "Справка",
    "cancel": "Отмена", "back": "Назад", "ok": "OK", "keys": "Ключи", "coins": "Монеты", "hp": "HP", "from_game": "из игры",
    "export": "Экспорт", "game_folder": "Папка игры", "saves_folder": "Папка сохранений", "pick": "Выбрать…",
    "auto": "Авто", "not_found": "не найдена", "found_auto": "Найдена автоматически", "picked": "Выбрана вручную",
    "game_auto_failed": "Автоматически игра не нашлась — оставлена выбранная папка",
    "pick_game": "Выберите isaac-ng.exe", "pick_saves": "Папка с сохранениями игры",
    "pick_again": "Выбрать снова", "pick_folder": "Указать папку", "later": "Позже", "use": "Использовать",
    "choose_exe": "Выбрать isaac-ng.exe", "preparing": "Читаю файлы игры…", "generating": "Генерирую…",
    "generated": "Готово", "exported": "Сохранено: {path}", "invalid_seed": "Неверный сид Isaac",
    "floor_unsupported": "Этот этаж пока не поддерживается", "last_floor": "Это последний этаж в списке",
    "labyrinth": "{floor} на этом сиде — XL (Curse of the Labyrinth): это уже и {skipped}. Выберите {floor}.",
    "game_missing": "Файлы игры не найдены: укажите isaac-ng.exe в «Настройках»",
    "generation_failed": "Не удалось сгенерировать: {error}", "error": "Ошибка",
    "pic_hint": "Наведите на картинку, чтобы узнать, на что она влияет.",
    # The Blue Womb has a door of its own, so in the rail it is marked as a floor you get into, not one you skip.
    "floor_optional": "особый вход",
    "reroll_button": REROLL_BUTTON, "reroll_undo": REROLL_UNDO, "reroll_hint": REROLL_HINT, "rerolled": "перестроен ×{count}",
    "rebuild_button": REBUILD_BUTTON, "rebuild_hint": REBUILD_HINT,
    "no_floors": "Здесь появятся этажи, которые вы сгенерируете.", "saves_title": "Сохранения игры",
    "game_title": "Файлы игры", "copied": "Скопировано: {text}",
    "backup_broken": "Копия сохранения этого этажа не читается: его нельзя открыть снова",
    "trinket_title": "БРЕЛОК",
    "trinket_next_note": ("Это следующий брелок, который выдаст игра. Он будет здесь, если вы зайдёте в эту комнату "
                          "раньше, чем получите на этаже другой брелок (из комнат, сундуков, камней, попрошаек)."),
    "trinket_unknown": ("Случайный брелок: какой именно, видно только на первом этаже забега или в авто-режиме "
                        "(из сохранения игры)."),
}
