"""AULA F87 Pro (87键 TKL) 完整物理几何布局、矩阵索引与灯效定义。

所有矩阵索引 (matrix_index)、默认键码、FN1 默认功能与休眠档位均依据
原厂键盘布局配置及真机读回校验结果生成。
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Any


@dataclass(frozen=True)
class KeyDef:
    """单个按键的物理几何与硬件矩阵定义（坐标系单位：标准 1U 键帽宽度）。"""
    id: str              # 例如 "K1"
    label: str           # 主刻字，例如 "Esc"
    sub_label: str       # 次刻字或 FN 默认提示
    matrix: int          # 硬件矩阵与 LED 索引 (0..125)
    row: int             # 行号 (0..5)
    x: float             # 左上角 X 坐标（单位：U）
    y: float             # 左上角 Y 坐标（单位：U）
    w: float = 1.0       # 宽度（单位：U）
    h: float = 1.0       # 高度（单位：U）
    hid_default: int = 0 # 默认基础层 HID 用法码（修饰键为 0xE0..0xE7，FN 为 0xFF）
    is_fn: bool = False  # 是否为 FN 键（不可随意覆盖，防止失去切层能力）
    group: str = "alpha" # 视觉分区: esc | fn | nav | mod | alpha | num | space | arrow

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 标准 TKL 87 键（宽 18.25U，高 6.35U，F 区与主键区之间留 0.35U 呼吸间距）
# 严格对照 KB.ini 中的 matrix 索引与真机 Keymap L0 读回结果
F87_KEYS: list[KeyDef] = [
    # ---- Row 0: Function Row (y = 0.0) ----
    KeyDef("K1",  "Esc",   "复位", 0,  0, 0.0,  0.0, 1.0, 1.0, 0x29, group="esc"),
    KeyDef("K2",  "F1",    "亮-",  12, 0, 2.0,  0.0, 1.0, 1.0, 0x3A, group="fn"),
    KeyDef("K3",  "F2",    "亮+",  18, 0, 3.0,  0.0, 1.0, 1.0, 0x3B, group="fn"),
    KeyDef("K4",  "F3",    "切窗", 24, 0, 4.0,  0.0, 1.0, 1.0, 0x3C, group="fn"),
    KeyDef("K5",  "F4",    "桌面", 30, 0, 5.0,  0.0, 1.0, 1.0, 0x3D, group="fn"),
    KeyDef("K6",  "F5",    "灯暗", 36, 0, 6.5,  0.0, 1.0, 1.0, 0x3E, group="fn"),
    KeyDef("K7",  "F6",    "灯亮", 42, 0, 7.5,  0.0, 1.0, 1.0, 0x3F, group="fn"),
    KeyDef("K8",  "F7",    "上曲", 48, 0, 8.5,  0.0, 1.0, 1.0, 0x40, group="fn"),
    KeyDef("K9",  "F8",    "播放", 54, 0, 9.5,  0.0, 1.0, 1.0, 0x41, group="fn"),
    KeyDef("K10", "F9",    "下曲", 60, 0, 11.0, 0.0, 1.0, 1.0, 0x42, group="fn"),
    KeyDef("K11", "F10",   "静音", 66, 0, 12.0, 0.0, 1.0, 1.0, 0x43, group="fn"),
    KeyDef("K12", "F11",   "音-",  72, 0, 13.0, 0.0, 1.0, 1.0, 0x44, group="fn"),
    KeyDef("K13", "F12",   "音+",  78, 0, 14.0, 0.0, 1.0, 1.0, 0x45, group="fn"),
    KeyDef("K28", "PrtSc", "",     84, 0, 15.25, 0.0, 1.0, 1.0, 0x46, group="nav"),
    KeyDef("K29", "ScrLk", "",     90, 0, 16.25, 0.0, 1.0, 1.0, 0x47, group="nav"),
    KeyDef("K30", "Pause", "",     96, 0, 17.25, 0.0, 1.0, 1.0, 0x48, group="nav"),

    # ---- Row 1: Number Row (y = 1.35) ----
    KeyDef("K14", "`",     "2.4G", 1,  1, 0.0,  1.35, 1.0, 1.0, 0x35, group="num"),
    KeyDef("K15", "1",     "BT1",  7,  1, 1.0,  1.35, 1.0, 1.0, 0x1E, group="num"),
    KeyDef("K16", "2",     "BT2",  13, 1, 2.0,  1.35, 1.0, 1.0, 0x1F, group="num"),
    KeyDef("K17", "3",     "BT3",  19, 1, 3.0,  1.35, 1.0, 1.0, 0x20, group="num"),
    KeyDef("K18", "4",     "",     25, 1, 4.0,  1.35, 1.0, 1.0, 0x21, group="num"),
    KeyDef("K19", "5",     "",     31, 1, 5.0,  1.35, 1.0, 1.0, 0x22, group="num"),
    KeyDef("K20", "6",     "",     37, 1, 6.0,  1.35, 1.0, 1.0, 0x23, group="num"),
    KeyDef("K21", "7",     "",     43, 1, 7.0,  1.35, 1.0, 1.0, 0x24, group="num"),
    KeyDef("K22", "8",     "",     49, 1, 8.0,  1.35, 1.0, 1.0, 0x25, group="num"),
    KeyDef("K23", "9",     "",     55, 1, 9.0,  1.35, 1.0, 1.0, 0x26, group="num"),
    KeyDef("K24", "0",     "",     61, 1, 10.0, 1.35, 1.0, 1.0, 0x27, group="num"),
    KeyDef("K25", "-",     "",     67, 1, 11.0, 1.35, 1.0, 1.0, 0x2D, group="num"),
    KeyDef("K26", "=",     "",     73, 1, 12.0, 1.35, 1.0, 1.0, 0x2E, group="num"),
    KeyDef("K27", "Backspace", "", 79, 1, 13.0, 1.35, 2.0, 1.0, 0x2A, group="mod"),
    KeyDef("K46", "Ins",   "灯效", 85, 1, 15.25, 1.35, 1.0, 1.0, 0x49, group="nav"),
    KeyDef("K47", "Home",  "",     91, 1, 16.25, 1.35, 1.0, 1.0, 0x4A, group="nav"),
    KeyDef("K48", "PgUp",  "",     97, 1, 17.25, 1.35, 1.0, 1.0, 0x4B, group="nav"),

    # ---- Row 2: Top Alpha Row (y = 2.35) ----
    KeyDef("K31", "Tab",   "",     2,  2, 0.0,  2.35, 1.5, 1.0, 0x2B, group="mod"),
    KeyDef("K32", "Q",     "AND",  8,  2, 1.5,  2.35, 1.0, 1.0, 0x14, group="alpha"),
    KeyDef("K33", "W",     "WIN",  14, 2, 2.5,  2.35, 1.0, 1.0, 0x1A, group="alpha"),
    KeyDef("K34", "E",     "MAC",  20, 2, 3.5,  2.35, 1.0, 1.0, 0x08, group="alpha"),
    KeyDef("K35", "R",     "IOS",  26, 2, 4.5,  2.35, 1.0, 1.0, 0x15, group="alpha"),
    KeyDef("K36", "T",     "",     32, 2, 5.5,  2.35, 1.0, 1.0, 0x17, group="alpha"),
    KeyDef("K37", "Y",     "",     38, 2, 6.5,  2.35, 1.0, 1.0, 0x1C, group="alpha"),
    KeyDef("K38", "U",     "",     44, 2, 7.5,  2.35, 1.0, 1.0, 0x18, group="alpha"),
    KeyDef("K39", "I",     "",     50, 2, 8.5,  2.35, 1.0, 1.0, 0x0C, group="alpha"),
    KeyDef("K40", "O",     "",     56, 2, 9.5,  2.35, 1.0, 1.0, 0x12, group="alpha"),
    KeyDef("K41", "P",     "",     62, 2, 10.5, 2.35, 1.0, 1.0, 0x13, group="alpha"),
    KeyDef("K42", "[",     "",     68, 2, 11.5, 2.35, 1.0, 1.0, 0x2F, group="alpha"),
    KeyDef("K43", "]",     "",     74, 2, 12.5, 2.35, 1.0, 1.0, 0x30, group="alpha"),
    KeyDef("K44", "\\",    "",     80, 2, 13.5, 2.35, 1.5, 1.0, 0x31, group="alpha"),
    KeyDef("K45", "Del",   "换色", 86, 2, 15.25, 2.35, 1.0, 1.0, 0x4C, group="nav"),
    KeyDef("K62", "End",   "",     92, 2, 16.25, 2.35, 1.0, 1.0, 0x4D, group="nav"),
    KeyDef("K63", "PgDn",  "",     98, 2, 17.25, 2.35, 1.0, 1.0, 0x4E, group="nav"),

    # ---- Row 3: Home Row (y = 3.35) ----
    KeyDef("K49", "Caps",  "",     3,  3, 0.0,  3.35, 1.75, 1.0, 0x39, group="mod"),
    KeyDef("K50", "A",     "",     9,  3, 1.75, 3.35, 1.0, 1.0, 0x04, group="alpha"),
    KeyDef("K51", "S",     "",     15, 3, 2.75, 3.35, 1.0, 1.0, 0x16, group="alpha"),
    KeyDef("K52", "D",     "",     21, 3, 3.75, 3.35, 1.0, 1.0, 0x07, group="alpha"),
    KeyDef("K53", "F",     "",     27, 3, 4.75, 3.35, 1.0, 1.0, 0x09, group="alpha"),
    KeyDef("K54", "G",     "",     33, 3, 5.75, 3.35, 1.0, 1.0, 0x0A, group="alpha"),
    KeyDef("K55", "H",     "",     39, 3, 6.75, 3.35, 1.0, 1.0, 0x0B, group="alpha"),
    KeyDef("K56", "J",     "",     45, 3, 7.75, 3.35, 1.0, 1.0, 0x0D, group="alpha"),
    KeyDef("K57", "K",     "",     51, 3, 8.75, 3.35, 1.0, 1.0, 0x0E, group="alpha"),
    KeyDef("K58", "L",     "",     57, 3, 9.75, 3.35, 1.0, 1.0, 0x0F, group="alpha"),
    KeyDef("K59", ";",     "",     63, 3, 10.75, 3.35, 1.0, 1.0, 0x33, group="alpha"),
    KeyDef("K60", "'",     "",     69, 3, 11.75, 3.35, 1.0, 1.0, 0x34, group="alpha"),
    KeyDef("K61", "Enter", "",     81, 3, 12.75, 3.35, 2.25, 1.0, 0x28, group="mod"),

    # ---- Row 4: Bottom Alpha Row (y = 4.35) ----
    KeyDef("K64", "Shift", "侧灯", 4,  4, 0.0,  4.35, 2.25, 1.0, 0xE1, group="mod"),
    KeyDef("K65", "Z",     "侧色", 10, 4, 2.25, 4.35, 1.0, 1.0, 0x1D, group="alpha"),
    KeyDef("K66", "X",     "",     16, 4, 3.25, 4.35, 1.0, 1.0, 0x1B, group="alpha"),
    KeyDef("K67", "C",     "",     22, 4, 4.25, 4.35, 1.0, 1.0, 0x06, group="alpha"),
    KeyDef("K68", "V",     "",     28, 4, 5.25, 4.35, 1.0, 1.0, 0x19, group="alpha"),
    KeyDef("K69", "B",     "电量", 34, 4, 6.25, 4.35, 1.0, 1.0, 0x05, group="alpha"),
    KeyDef("K70", "N",     "",     40, 4, 7.25, 4.35, 1.0, 1.0, 0x11, group="alpha"),
    KeyDef("K71", "M",     "",     46, 4, 8.25, 4.35, 1.0, 1.0, 0x10, group="alpha"),
    KeyDef("K72", ",",     "",     52, 4, 9.25, 4.35, 1.0, 1.0, 0x36, group="alpha"),
    KeyDef("K73", ".",     "",     58, 4, 10.25, 4.35, 1.0, 1.0, 0x37, group="alpha"),
    KeyDef("K74", "/",     "侧色", 64, 4, 11.25, 4.35, 1.0, 1.0, 0x38, group="alpha"),
    KeyDef("K75", "Shift", "侧灯", 82, 4, 12.25, 4.35, 2.75, 1.0, 0xE5, group="mod"),
    KeyDef("K76", "↑",     "亮+",  94, 4, 16.25, 4.35, 1.0, 1.0, 0x52, group="arrow"),

    # ---- Row 5: Space & Modifier Row (y = 5.35) ----
    KeyDef("K78", "Ctrl",  "侧速", 5,  5, 0.0,  5.35, 1.25, 1.0, 0xE0, group="mod"),
    KeyDef("K79", "Win",   "锁Win",11, 5, 1.25, 5.35, 1.25, 1.0, 0xE3, group="mod"),
    KeyDef("K80", "Alt",   "",     17, 5, 2.5,  5.35, 1.25, 1.0, 0xE2, group="mod"),
    KeyDef("K81", "Space", "",     35, 5, 3.75, 5.35, 6.25, 1.0, 0x2C, group="space"),
    KeyDef("K82", "Alt",   "侧亮", 53, 5, 10.0, 5.35, 1.25, 1.0, 0xE6, group="mod"),
    KeyDef("K83", "Fn",    "",     59, 5, 11.25, 5.35, 1.25, 1.0, 0xFF, is_fn=True, group="mod"),
    KeyDef("K84", "Menu",  "",     65, 5, 12.5, 5.35, 1.25, 1.0, 0x65, group="mod"),
    KeyDef("K77", "Ctrl",  "侧速", 83, 5, 13.75, 5.35, 1.25, 1.0, 0xE4, group="mod"),
    KeyDef("K85", "←",     "速-",  89, 5, 15.25, 5.35, 1.0, 1.0, 0x50, group="arrow"),
    KeyDef("K86", "↓",     "亮-",  95, 5, 16.25, 5.35, 1.0, 1.0, 0x51, group="arrow"),
    KeyDef("K87", "→",     "速+",  101, 5, 17.25, 5.35, 1.0, 1.0, 0x4F, group="arrow"),
]

KEY_BY_MATRIX: dict[int, KeyDef] = {k.matrix: k for k in F87_KEYS}


@dataclass(frozen=True)
class EffectMeta:
    """内置灯效元数据（严格对照 F87 PRO KB.ini LedOpt1..20 与 text.xml）。"""
    hw: int              # 固件硬件灯效 ID
    slot: int            # LED_BLOCK 中 0x3A + 2*slot 对应槽位索引
    id: str              # 前端英文标识
    name: str            # 中文名称
    has_speed: bool      # 是否支持速度调节
    has_brightness: bool # 是否支持亮度调节
    has_color: bool      # 是否支持选色 / 调色板
    has_rainbow: bool    # 是否支持多彩模式 (color=7)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# F87 PRO 全部灯效（slot 顺序对应 LED_BLOCK[0x3a + slot*2]）
F87_EFFECTS: list[EffectMeta] = [
    EffectMeta(1,  0,  "static",       "常亮模式",   False, True,  True,  True),
    EffectMeta(2,  1,  "breathing",    "呼吸模式",   True,  True,  True,  True),
    EffectMeta(3,  2,  "rainbow",      "梦幻彩虹",   True,  True,  False, False),
    EffectMeta(4,  3,  "flash_away",   "一触即发",   True,  True,  True,  True),
    EffectMeta(5,  4,  "raindrops",    "雨中漫步",   True,  True,  True,  True),
    EffectMeta(6,  5,  "wheel",        "彩虹轮盘",   True,  True,  True,  True),
    EffectMeta(7,  6,  "ripples",      "涟漪扩散",   True,  True,  True,  True),
    EffectMeta(8,  7,  "twinkle",      "繁星点点",   True,  True,  True,  True),
    EffectMeta(9,  8,  "shadow",       "踏雪无痕",   True,  True,  True,  True),
    EffectMeta(10, 9,  "snake",        "川流不息",   True,  True,  True,  True),
    EffectMeta(11, 10, "stream",       "随波逐流",   True,  True,  True,  True),
    EffectMeta(12, 11, "reaction",     "如影随形",   True,  True,  True,  True),
    EffectMeta(13, 12, "sine_wave",    "正弦光波",   True,  True,  True,  True),
    EffectMeta(14, 13, "scanner",      "左右扫描",   True,  True,  True,  True),
    EffectMeta(15, 14, "windmill",     "旋转风车",   True,  True,  False, False),
    EffectMeta(16, 15, "waterfall",    "七彩瀑布",   True,  True,  False, False),
    EffectMeta(17, 16, "blossoming",   "花开富贵",   True,  True,  False, False),
    EffectMeta(18, 17, "storm",        "旋转风暴",   True,  True,  True,  True),
    EffectMeta(21, 18, "custom",       "逐键自定义", False, True,  False, False),
    EffectMeta(0,  19, "off",          "关闭背光",   False, False, False, False),
]

EFFECT_BY_HW: dict[int, EffectMeta] = {e.hw: e for e in F87_EFFECTS}

# 休眠档位（严格对照 KB.ini SleepUI / SleepHW，0 = 永不休眠）
SLEEP_OPTIONS: list[dict[str, Any]] = [
    {"seconds": 0,    "hw": 0,  "label": "永不休眠"},
    {"seconds": 60,   "hw": 2,  "label": "1 分钟"},
    {"seconds": 90,   "hw": 3,  "label": "1.5 分钟"},
    {"seconds": 120,  "hw": 4,  "label": "2 分钟"},
    {"seconds": 180,  "hw": 6,  "label": "3 分钟"},
    {"seconds": 240,  "hw": 8,  "label": "4 分钟"},
    {"seconds": 300,  "hw": 10, "label": "5 分钟"},
    {"seconds": 600,  "hw": 20, "label": "10 分钟"},
    {"seconds": 900,  "hw": 30, "label": "15 分钟"},
    {"seconds": 1200, "hw": 40, "label": "20 分钟"},
]

AMBIENT_SPEED_MAX = 2

OS_MODES: list[dict[str, Any]] = [
    {"value": 0, "label": "Windows"},
    {"value": 1, "label": "Android"},
    {"value": 2, "label": "macOS"},
]

# F87 PRO 亮度/速度均支持 0..4（共 5 档，对照 KB.ini LightHW=0,1,2,3,4）
BRIGHTNESS_MAX = 4
SPEED_MAX = 4
