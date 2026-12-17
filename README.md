# Judicial-Terminal

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/Q0V82CLC7G)
[![Liberapay](https://img.shields.io/badge/Liberapay-Donate-F6C915?logo=liberapay&logoColor=black)](https://liberapay.com/GHOST_AKU/)

Windows 文字界面看守所经营游戏。正式源码入口为 `main.py`，运行需要 Python 3.9 或更新版本：

```powershell
python main.py
```

`release/死刑犯看守所-V3.4-Beta.exe` 是现有的 Windows 单文件构建，无需安装 Python。该构建早于源码中的检察机关审查演出，因此不包含该功能。

运行测试：`python -m unittest discover -s tests -p "test_*.py"`。`warden/` 是冻结的参考实现，不是正式游戏入口。存档和个人游戏数据不包含在仓库中。
