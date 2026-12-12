# CapsLock+ Python（纯标准库精简按键版）

提供光标移动、文本选区、快速删除、LAlt 加速层、短按切换大小写，以及用数字和字母绑定窗口的功能。通过 Python 标准库 `ctypes` 调用 Win32 API，无需安装第三方包。

## 特点
- **零第三方依赖**：只要系统装了 Python 3.10+ 即可直接运行，复制到公司电脑即可用。
- **原生 Win32 底层钩子 + `SendInput`**：
  - 按住 `CapsLock` 期间不会触发系统大小写切换，也不会闪灯。
  - 短按 `CapsLock`（默认 `< 300ms` 且未按组合键）正常切换大小写；超过 `300ms` 或触发组合键后松开不切换。
  - 按住 `CapsLock + 左 Alt` 时自动吞掉 `LAlt`，不会误激活窗口菜单栏。
  - 方向键/Home/End/Delete 自动带 `KEYEVENTF_EXTENDEDKEY` 标志，NumLock 开启时选区依然正常。
- **原生 Win32 系统托盘图标**：支持右键 **暂停/恢复**、**重载配置**、**打开配置文件**、**退出**，双击托盘图标可快速暂停/恢复。
- **单实例保护**：重复启动不会重复挂载钩子。

## 使用方法

### 1. 从命令行后台运行

在仓库根目录打开 PowerShell，运行

```powershell
pythonw .\python\capslock_plus.pyw
Get-Content .\python\capslock_plus.log -Tail 5
```

`pythonw` 启动后会立即返回命令行。最近一次启动成功时，日志中会出现 `CapsLock+ Python started` 和 `tray=True`。在任务栏时钟旁或 **显示隐藏的图标**（向上箭头）中找到 **CapsLock+ Python**，右键可以暂停、重载配置或退出。打开文本编辑器，按住 `CapsLock` 再按 `S`，光标应向左移动一格。

在资源管理器中也可以双击 [start.bat](start.bat)。如果双击 `capslock_plus.pyw` 出现“选择打开方式”，使用上述命令或批处理即可。

### 2. 查看启动错误和快捷键动作

如果已有实例，先从托盘退出，再运行

```powershell
python .\python\capslock_plus.pyw --debug
```

### 3. 设置开机自启（无需管理员权限）
1. 按 `Win + R`，输入 `shell:startup` 回车，打开当前用户的“启动”文件夹。
2. 在该文件夹中新建快捷方式，目标填 `"pythonw.exe 的完整路径" "capslock_plus.pyw 的完整路径"`。使用 `(Get-Command pythonw.exe).Source` 可查到解释器路径。

## 默认快捷键速查（原版 `capslox` 布局）

### 用数字键和字母键绑定窗口

可以使用上排数字 `0–9` 和字母 `A–Z`。在目标窗口按住对应组合键，再敲选定的键。双击和三击的相邻两次按下须间隔小于半秒。

| 按住 | 敲目标键 | 操作 |
| --- | --- | --- |
| CapsLock | 每敲一次 | 立即切到该键的下一个窗口，可一直按住 CapsLock 快速轮换。 |
| CapsLock + Win | 双击 | 把当前窗口加入该键。可以陆续加入不同应用的窗口。 |
| CapsLock + Win | 三击 | 加入当前应用的全部窗口，以后新开的窗口也参与轮换。 |
| CapsLock + Shift | 双击 | 移除当前窗口。已绑定整个应用时，只跳过这个窗口。 |
| CapsLock + Shift | 三击 | 移除该键中属于当前应用的全部绑定。 |

例如，在 Edge 和 Codex 各按住 `CapsLock + Win` 双击 `1`。此后按住 `CapsLock`，反复敲 `1` 就能在这两个窗口间往返。
在任一 VS Code 窗口按住 `CapsLock + Win` 三击 `2`，之后用 `CapsLock + 2` 轮换各个 VS Code 窗口。绑定和解绑时焦点留在当前窗口。

左手可以从 `Q` 开始，默认配置里这个字母空闲。在目标窗口按住 `CapsLock + Win` 双击 `Q`，之后按 `CapsLock + Q` 切换。也可以用已有编辑动作的字母，例如 `S`：有窗口绑定时 `CapsLock + S` 切换窗口，解除最后一个绑定后自动恢复光标左移。左 Alt 加速层仍可照常使用。

应用绑定按可执行文件的完整路径匹配当前桌面的主窗口，包含已最小化的窗口。绑定自动保存在当前用户的 `%LOCALAPPDATA%\CapsLockPlus`，每份 INI 配置单独保存。重启后会恢复应用绑定。单窗口绑定和排除项只恢复能核实为原来那个窗口的条目，已关闭的项目窗口需重新绑定。

右键托盘图标，打开 **绑定一览** 可看每个键对应的窗口、应用及可切换和已排除的窗口数。选 **撤销 … 的上一次绑定变更** 可撤销本次运行中最近的一步绑定或解绑。例如，三击刚把一个窗口扩为整个应用，撤销即可回到双击后的绑定。

`CapsLock + Tab` 切回上一个工作窗口，再敲一次即可往返。通过鼠标、任务栏或 Alt+Tab 切换过的窗口也参与。可在 `[Caps]` 中覆盖快捷键，例如 `1 = do_nothing` 或 `tab = do_nothing`。

### 编辑键位

| 按键 | `CapsLock + 键` | `CapsLock + LAlt + 键` |
| :--- | :--- | :--- |
| `E` / `D` / `S` / `F` | 上 / 下 / 左 / 右 | 上 3 / 下 3 / 左 5 / 右 5 |
| `A` / `G` | 左移一词 / 右移一词 | 左移 3 词 / 右移 3 词 |
| `T` / `B` | 上移 10 行 / 下移 10 行 | 上移 30 行 / 下移 30 行 |
| `P` / `;` | 行首（Home） / 行尾（End） | 页首（Ctrl+Home） / 页尾（Ctrl+End） |
| `I` / `K` / `J` / `L` | 向上/下/左/右选区 | 加速选区（3 行 / 5 字符） |
| `H` / `.` | 向左/右选一词 | 向左/右选 3 词 |
| `Y` / `N` | 向上/下选 10 行 | 向上/下选 30 行 |
| `U` / `O` | 选到行首 / 选到行尾 | 选到页首 / 选到页尾 |
| `,` | 选中当前词 | 选中当前行 |
| `W` / `R` | Backspace / Delete | 向左删词 / 向右删词 |
| `Space` / `Enter` | Enter / 任意位置换行 | — |
| `Backspace` | 删除整行 | 清空全部（Ctrl+A + Delete） |
| `[` / `/` | 删到行首 / 删到行尾 | 删到页首 / 删到页尾 |
| `C` / `V` / `X` / `Z` | Ctrl+C / Ctrl+V / Ctrl+X / Ctrl+Z | — |
| `F5` | 重载 `settings.ini` | — |

## 自定义按键
直接编辑 [settings.ini](settings.ini)，保存后按 `CapsLock + F5` 或右键托盘图标点击 **重载配置** 即可生效。

支持用 `send(...)` 绑定任意组合键或连续按键序列，例如：
```ini
[Caps]
q = send(ctrl+w)
1 = send(home, shift+end, ctrl+c)
```

## 注意事项
- **管理员权限窗口**：受 Windows UIPI 安全机制限制，非管理员权限运行的 `pythonw.exe` 无法向“以管理员身份运行”的窗口（如任务管理器、管理员 PowerShell）发送按键；日常普通权限软件（VS Code、IDEA、浏览器、Office、终端、微信等）均可正常使用。
- **运行单元测试**：
  ```powershell
  python -m unittest discover -s python\tests -v
  ```
