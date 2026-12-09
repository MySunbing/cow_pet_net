# -*- coding: utf-8 -*-
"""草地牛的动作元数据（素材生成器与主程序共用，不依赖任何第三方库）。"""

FRAMES = 8  # 每个动作的帧数

ACTIONS = [
    {"key": "idle",  "name": "发呆",   "desc": "安静站着，偶尔眨眨眼",       "speed": 150, "moving": False},
    {"key": "walk",  "name": "散步",   "desc": "慢悠悠地左右溜达",           "speed": 115, "moving": True},
    {"key": "run",   "name": "奔跑",   "desc": "撒欢狂奔，带起小汗滴",       "speed": 78,  "moving": True},
    {"key": "graze", "name": "吃草",   "desc": "低头啃一口新鲜牧草",         "speed": 155, "moving": False},
    {"key": "dance", "name": "跳舞",   "desc": "跟着不存在的音乐摇摆",       "speed": 105, "moving": False},
    {"key": "happy", "name": "开心",   "desc": "蹦蹦跳跳，冒出小爱心",       "speed": 115, "moving": False},
    {"key": "moo",   "name": "哞叫",   "desc": "张嘴来一声「哞~」",          "speed": 140, "moving": False},
    {"key": "wave",  "name": "打招呼", "desc": "抬抬前蹄，用力摇尾巴",       "speed": 125, "moving": False},
    {"key": "jump",  "name": "蹦跳",   "desc": "原地起跳，再稳稳落地",       "speed": 95,  "moving": False},
    {"key": "sleep", "name": "睡觉",   "desc": "闭眼打盹，飘出一串 Zzz",     "speed": 230, "moving": False},
]

ACTION_MAP = {a["key"]: a for a in ACTIONS}
DEFAULT_ACTION = "idle"

# 点击牛时的随机反应
REACTIONS = ["happy", "moo", "wave", "jump", "dance", "graze"]

# 气泡台词
LINES = {
    "idle":  ["今天草地的风很舒服…", "呆呆地望着远方", "……", "草好像又长高了一点"],
    "walk":  ["溜达溜达~", "去那边看看", "散步有助于消化"],
    "run":   ["冲鸭——！", "让一让让一让！", "风一样的速度！"],
    "graze": ["吧唧吧唧，真香", "这撮草不错", "吃饱了才有力气发呆"],
    "dance": ["♪ 蹦擦擦 ♪", "一起来摇摆！", "我没有在抖，我是在跳舞"],
    "happy": ["嘿嘿~ 好开心！", "最喜欢你了！", "今天也是好日子！"],
    "moo":   ["哞~~~~~~", "哞？", "哞！(意思是该摸鱼了)"],
    "wave":  ["嗨！你好呀", "看这里看这里~", "摸摸我嘛"],
    "jump":  ["咻——", "我飞起来啦！", "落地要稳"],
    "sleep": ["Zzz……", "别吵，在做吃草的梦", "呼……呼……"],
    "click": ["别戳啦，痒~", "哞？", "嗨！", "再摸一下嘛", "咯吱咯吱"],
    "feed":  ["哇！是加餐！", "谢谢你~", "吧唧吧唧"],
    "drag":  ["呜哇，飞起来了", "放我下去～", "慢一点慢一点"],
    "care":  ["坐久啦，起来伸个懒腰吧~", "要不要喝点水？", "记得看看远处，让眼睛歇歇",
              "哞~ 我陪你一起摸鱼", "今天的草很绿，你也抬头看看窗外嘛",
              "别太累啦，休息一下也没关系"],
}
