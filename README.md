# cow_pet_net（草地牛桌面宠物 / Grass Cow Pet）

这是一个简单型桌面宠物，可以实现局域网互动。

一个运行在 Windows 桌面的养成类桌宠：10 组动作 × 8 帧逐帧动画、等级系统、7 套可切换外观，以及完整的局域网联机互动。基于 **PySide6 + Pillow + cryptography**，可用 PyInstaller 打成单文件 exe。

当前源码版本：**v2.4.5**。

## 功能

- **桌宠本体**：无边框透明置顶窗口、全屏二维漫游、右键 / 托盘菜单、临时动作、开机自启、音量与提醒设置、气泡对话与动作面板（与宠物共用同一窗口层级）。
- **等级系统**：互动、串门、PK 获得经验，等级徽章与静态经验条。
- **7 套外观**：经典奶牛 / 3D 草地牛 / 橘猫团子 / 熊猫团子 / 垂耳兔 / 柴犬豆豆 / 小恐龙；每套 10 动作 × 8 帧，可在「设置 → 外观」或托盘菜单一键换装，附切片贴图总览图。
- **局域网联机**：UDP 广播发现邻居 + TCP/TLS 1.3 加密通信；房间码（PBKDF2 派生 CA）、ECDSA 证书、DPAPI 保护私钥、TOFU 首次信任。
- **互动玩法**：自动串门（时长可调、可驱赶 / 召回 / 续时）、邀请互动、PK（石头剪子布、摇骰子、15 路标准五子棋，棋盘尺寸可调）、一对一聊天、群聊、文件发送（可自选保存位置并记入聊天记录）。
- **体验细节**：微信风格聊天室、宠物贴图圆形头像、静态经验条、统一应用图标、串门时访客显示对方自己的外观。

## 快速开始

```bash
pip install -r requirements.txt
python main.py
```

其它命令行参数：

```bash
python main.py --info        # 输出版本 / 素材 / 联机状态到 %APPDATA%\GrassCowPet\info.txt
python main.py --selftest     # 离屏自检（素材、皮肤、棋盘、联机模块）
python main.py --tray         # 启动后最小化到托盘
python main.py --reset        # 重置配置
python main.py --autostart=on # 开启 / 关闭开机自启
```

配置、等级与宠物状态保存在 `%APPDATA%\GrassCowPet\`，不写入源码目录。

## 素材说明

`assets/` 已包含运行所需的全部贴图（共 7 套 × 82 张 + 根目录兼容帧、`cow.ico`、`preview.png`、`sheet.png`），**clone 后无需额外素材即可直接运行**。

- 6 套程序化外观由 `assets_gen.py` 绘制，可随时重建：
  ```bash
  python assets_gen.py
  ```
- 第 7 套「3D 草地牛」来自一套外部 3D 渲染切片贴图（10 动作 × 8 帧、1024² RGBA）。仓库内只保留统一缩放后的 240×240 帧（v3 修正版）及其图标 / 总览图。若要重新导入原始源包，把它放到 `_incoming/sprite_sheet_v3.zip` 后运行：
  ```bash
  python import_skin.py
  ```
  源包不存在时脚本会沿用仓库里已有的帧并补齐图标与总览图，因此 `build.py` 在任意机器上都能正常工作。

## 打包 exe

```bash
python build.py
# 产物：dist/草地牛桌面宠物.exe
```

`build.py` 会重新生成 6 套程序化素材、补齐第 7 套外部导入素材，再用 PyInstaller 生成 `--onefile --windowed` 单文件 exe。`GrassCowPet.spec` 由脚本自动生成（含本机绝对路径），**不要提交到仓库**。

## 测试

8 套离屏回归测试，共 344 项：

```bash
python nettest.py    # 联机 / 协议
python uitest.py     # 界面
python v22test.py    # v2.2 设置 / PK / 文件
python v23test.py    # v2.3 访客外观 / 棋盘
python v24test.py    # v2.4 头像 / 图标
python v25test.py    # v2.4.1 窗口层级
python v26test.py    # v2.4.2 棋盘尺寸
python v27test.py    # v2.4.3~2.4.5 外观资源
```

测试使用临时目录作为 `APPDATA`，不会改动本机配置。Windows 上如遇字体方框，可设置 `QT_QPA_FONTDIR=C:\Windows\Fonts`。

## 目录结构

```
GrassCowPet/
├── main.py                  # 主程序：桌宠窗口、设置、托盘、等级
├── net_ui.py / petnet.py     # 联机界面 / 发现、TLS、帧协议、文件传输
├── social.py / cowlevel.py   # PK 玩法与等级系统
├── theme.py / skins.py / actions.py
├── assets_gen.py             # 6 套程序化贴图生成器
├── import_skin.py            # 第 7 套外部切片贴图导入
├── build.py                  # PyInstaller 打包
├── *test.py                  # 8 套离屏回归测试
├── assets/                  # 运行素材（贴图 / 图标 / 总览图）
├── requirements.txt
├── .gitignore
└── README.md
```

## 平台与联机说明

主要面向 **Windows**：窗口 Z 序贴附、开机自启注册表、DPAPI 私钥保护、系统托盘均为 Windows 特性，非 Windows 环境会自动降级跳过。联机两端需在同一局域网、使用相同房间码；首次连接会记录对端证书指纹（TOFU）。五子棋固定 15×15 标准棋盘，两端版本不一致时会明确拒绝而不是错位。

## 授权与素材来源

- 仓库**未附带 LICENSE**，公开到 GitHub 前请自行选择并添加许可证。
- `assets/skins/cow3d/` 的 3D 切片贴图由项目所有者提供，公开发布前请确认其再分发授权。
- 参考用的第三方 demo 源码、原始 1024² 贴图源包、构建产物、内部截图脚本与包含私人中转站分享码的分发工具均未包含在本仓库中。

## 不包含的内容

`.gitignore` 已排除：`dist/`、`build/`、`_build/`、`_pack_assets/`、`_incoming/`、`_backup/`、`_demo_src/`、`shots_*/`、`__pycache__/`、`*.log`、`*.spec`、`*.exe`、`*.zip`。这些是构建产物、私有素材源或本地调试数据，不适合上传。

## 关于本仓库

本仓库即源码根目录，`assets/` 与 `*.py` 都在根下，`clone` 后直接 `pip install -r requirements.txt && python main.py` 即可运行。

仓库体积约 29 MB，主要是 `assets/` 里的逐帧贴图。公开前请自行添加 LICENSE，并确认 `assets/skins/cow3d/` 的 3D 贴图再分发授权。
