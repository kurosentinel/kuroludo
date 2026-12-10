"""Shop catalog (themes + dice skins)."""
CATALOG = {
    "theme:classic": dict(kind="theme", name="Classic", price=0, icon="🎲"),
    "theme:neon": dict(kind="theme", name="Neon Night", price=600, icon="🌃"),
    "theme:midnight": dict(kind="theme", name="Midnight", price=800, icon="🌌"),
    "theme:wood": dict(kind="theme", name="Royal Wood", price=800, icon="🪵"),
    "theme:candy": dict(kind="theme", name="Candy Pop", price=1000, icon="🍭"),
    "theme:royal": dict(kind="theme", name="Royal Gold", price=0, icon="👑", premium=True),
    "dice:classic": dict(kind="dice", name="Classic Dice", price=0, icon="🎲"),
    "dice:gold": dict(kind="dice", name="Golden Dice", price=500, icon="🟡"),
    "dice:neon": dict(kind="dice", name="Neon Dice", price=500, icon="🟢"),
    "dice:ruby": dict(kind="dice", name="Ruby Dice", price=700, icon="🔴"),
    "dice:diamond": dict(kind="dice", name="Diamond Dice", price=0, icon="💎", premium=True),
}
