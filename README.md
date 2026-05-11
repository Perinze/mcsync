# 项目结构

mcsync/
├── mcsync.py      # 主程序，纯 Python，支持 Linux/macOS/Windows
└── config.json    # 同步条目配置

核心逻辑验证通过（3 个场景）
场景	结果
两边内容一致	跳过，无需同步
sync_dir 更新	sync → save（恢复）
save_path 更新	save → sync（备份）
内容不同但 mtime 相同	跳过并报警

# 同步配置中的所有条目

python3 mcsync.py -c config.json

# dry-run 预览

python3 mcsync.py -c config.json -n

# 只同步指定条目

python3 mcsync.py -e "生存世界"

# crontab 定时（每30分钟）

```
*/30 * * * * python3 /path/to/mcsync/mcsync.py -c /path/to/config.json >> /var/log/mcsync.log 2>&1
```

跨平台
完全使用 Python 标准库（hashlib、shutil、os），零外部依赖，Windows/Linux/macOS 通用。同步时每文件先用 size+mtime 快速比较，相同时才用 sha256 二次确认，避免对大文件反复哈希。

# 关机前自动运行 mcsync 的方法：

## Linux (systemd)

```
# /etc/systemd/system/mcsync-shutdown.service
[Unit]
Description=Minecraft save sync before shutdown
Before=shutdown.target reboot.target halt.target
DefaultDependencies=no
[Service]
Type=oneshot
RemainAfterExit=true
ExecStart=/bin/true
ExecStop=/usr/bin/python3 /path/to/mcsync/mcsync.py -c /path/to/config.json
TimeoutStopSec=60
[Install]
WantedBy=multi-user.target
```

```
sudo systemctl daemon-reload && sudo systemctl enable mcsync-shutdown
```

原理：ExecStop 在服务被停止时执行，Before=shutdown.target 确保它先于真正的关机流程运行。

## macOS

```
#!/bin/bash
# /usr/local/bin/mcsync-shutdown.sh
/usr/bin/python3 /path/to/mcsync/mcsync.py -c /path/to/config.json
sudo chmod +x /usr/local/bin/mcsync-shutdown.sh
sudo defaults write com.apple.loginwindow LogoutHook /usr/local/bin/mcsync-shutdown.sh
```

注意：LogoutHook 已经标记为 deprecated（macOS 13+），但仍可用。替代方案是用 LaunchDaemon。

## Windows

方法一 — 任务计划程序：

1. Win+R → taskschd.msc
2. 创建任务 → 触发器 → 新建 → "开始任务" 选 事件 → 日志 System → 源 User32 → 事件 ID 1074
3. 操作 → 启动程序 → python.exe → 参数 C:\path\to\mcsync.py -c C:\path\to\config.json

方法二 — 组策略（Pro/Enterprise 版）：

1. Win+R → gpedit.msc
2. 计算机配置 → Windows 设置 → 脚本 → 关机 → 添加 mcsync.bat

```
@echo off
python C:\path\to\mcsync\mcsync.py -c C:\path\to\mcsync\config.json
```

> 注意：操作系统给关机脚本的执行时间有限（通常几秒到几十秒），如果 Minecraft 存档较大导致哈希计算慢，可能来不及完成。建议将 crontab/定时任务（每 10-30 分钟）作为主方案，关机 hook 仅作为额外保障。