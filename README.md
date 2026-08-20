# TRAE-computeruse

> Windows 桌面级 GUI 自动化技能：操作系统级鼠标+键盘、控件级 pywinauto、截图+模板匹配找按钮、PaddleOCR 轻量中文 OCR、窗口管理、YAML/JSON 流程编排。暴露为 FastAPI HTTP 服务，可被 Trae Skill 直接调用。

仓库：https://github.com/JohnsonZhao528/TRAE-computeruse

## ✨ 能力矩阵

| 能力 | 底层 | 说明 |
|---|---|---|
| 🖱️ 鼠标 | `pyautogui` | 移动 / 坐标点击 / 文本点击 / 模板图点击 / 拖拽 / 滚轮 |
| ⌨️ 键盘 | `pyautogui` + `pyperclip` | 按键 / 组合键 / ASCII 打字 / 中文粘贴（剪贴板）|
| 🪟 窗口 | `pywinauto`（UIA backend）+ `pygetwindow` | 列表 / 激活 / 移动 / 缩放 / 最小化 / 最大化 |
| 🖼️ 高速截图 + 找图 | `mss` + `OpenCV` (TM_CCOEFF_NORMED+NMS) | 比 PIL.ImageGrab 快 5~10x，屏幕按钮按模板图自动定位点击 |
| 📝 离线 OCR（中文轻量）| `PaddleOCR` v4 轻量模型 | 约 50MB 首次自动下载到 `~/.paddleocr/`。**识别到文字后直接点中心**，不用坐标准 |
| 📋 流程编排 | YAML/JSON + tenacity 重试 | wait_text / wait_image / click_text / click_image / flow 嵌套 |
| 🛡️ 可选依赖降级 | 按 `HAS_*` 开关 | 装不上 PaddleOCR / pywinauto 不崩，对应接口返回 503 |

## 🚀 快速开始（Windows 10/11）

### 1. 安装
```powershell
# 仅首次执行：允许本地脚本
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser

# 一键创建 .venv + 装依赖（默认清华源）
powershell -ExecutionPolicy Bypass -File .\install.ps1
```
安装完成后会输出每个依赖 `[OK]` 或 `[SKIP]` —— 跳过的模块对应 API 会自动降级为 503。

### 2. 启动服务
```powershell
.venv\Scripts\python.exe server.py --host 127.0.0.1 --port 18765
# 浏览器打开 Swagger：http://127.0.0.1:18765/docs
```

### 3. 健康检查 + 能力看板
```powershell
curl.exe -s http://127.0.0.1:18765/health
# 返回包含 HAS_MOUSE / HAS_KEYBOARD / HAS_WINDOW / HAS_FINDER / HAS_OCR 5 个开关
```

## 📡 常用 API 示例

### ① 截全屏
```bash
curl -X POST http://127.0.0.1:18765/screenshot -H "Content-Type: application/json" \
  -d '{}'
```

### ② OCR 全屏 / 指定区域
```bash
# 全屏 OCR
curl -X POST http://127.0.0.1:18765/ocr -d '{"min_confidence":0.6}'
# 指定 [x1,y1,w,h] 区域 OCR
curl -X POST http://127.0.0.1:18765/ocr -d '{"region":[100,100,800,600],"min_confidence":0.5}'
```

### ③ 按文字点击「开始」按钮（自动 OCR → 命中 → 点中心）
```bash
curl -X POST http://127.0.0.1:18765/mouse/click \
  -d '{"mode":"text","text":"开始","timeout_sec":10,"min_confidence":0.55}'
```

### ④ 按模板图点击（先截一张「按钮.png」放到 templates/ 目录）
```bash
curl -X POST http://127.0.0.1:18765/mouse/click \
  -d '{"mode":"image","template_path":"templates/按钮.png","threshold":0.82,"timeout_sec":15}'
```

### ⑤ 激活窗口 + 中文输入 + 回车
```bash
curl -X POST http://127.0.0.1:18765/window/activate -d '{"title_contains":"记事本"}'
curl -X POST http://127.0.0.1:18765/keyboard/type -d '{"text":"你好，世界！","mode":"paste"}'
curl -X POST http://127.0.0.1:18765/keyboard/press -d '{"keys":"enter"}'
```

## 🧱 流程编排（RPA 流程 YAML）
示例 `flows/open_notepad_and_type.yaml`：
```yaml
steps:
  - { type: press, keys: ["win", "r"] }                     # Win+R 打开运行
  - { type: wait, secs: 0.4 }
  - { type: type, text: "notepad.exe", mode: "ascii" }      # 输 notepad
  - { type: press, keys: "enter" }
  - { type: wait_text, text: "无标题", timeout_sec: 8 }     # 等记事本窗口出现（OCR）
  - { type: type, text: "Hello 中国" }                      # 中文走剪贴板粘贴
  - { type: click, mode: text, text: "文件", clicks: 1 }    # 点「文件」菜单
```
调用：
```bash
curl -X POST http://127.0.0.1:18765/flow/run \
  -d '{"path":"flows/open_notepad_and_type.yaml","fail_fast":true}'
```

## 🔒 安全 / 紧急停止
- **鼠标甩到左上角**：pyautogui FAILSAFE 触发直接抛异常 → 服务返回 500，流程立刻停止（fail_fast=true）。
- **服务只监听 127.0.0.1**：默认不对外网暴露，如需跨机调用请自行加 HTTPS + Token 网关。

## 🧩 与 Trae 集成
作为 Trae 自定义 Skill 注册后，对话里直接调用：
```
Skill(name=TRAE-computeruse) → 根据你的任务描述自动编排 flow 执行
```

## 📝 项目结构
```
TRAE-computeruse/
├── server.py              FastAPI 服务入口（7+ 原子 API + /flow/run）
├── install.ps1            一键创建 venv + 装依赖
├── requirements.txt       依赖清单（PaddleOCR 轻量 + pywinauto + opencv ...）
├── core/
│   ├── mouse.py           pyautogui 封装 + HAS_MOUSE 兜底
│   ├── keyboard.py        按键/中文剪贴板输入
│   ├── window.py          pywinauto + pygetwindow 窗口管理
│   ├── finder.py          mss 高速截图 + OpenCV 模板匹配 + NMS
│   ├── ocr_engine.py      PaddleOCR 轻量封装 + 统一 box 结构 + HAS_OCR 兜底
│   └── flow.py            步骤编排 / wait_text / wait_image / 子流程嵌套
├── screenshots/           截图保存目录（.gitkeep）
├── templates/             模板图存放目录（.gitkeep）
└── flows/                 流程 YAML 存放目录
```

## 📄 License
MIT
