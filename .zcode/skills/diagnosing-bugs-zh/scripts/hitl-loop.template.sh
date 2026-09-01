#!/usr/bin/env bash
# 人机协作（HITL）复现回路。
# 复制本文件，编辑下面的步骤，然后运行。
# 脚本由 agent 运行；用户在自己的终端里按提示操作。
#
# 用法：
#   bash hitl-loop.template.sh
#
# 两个辅助函数：
#   step "<指令>"          → 显示指令，等待回车
#   capture 变量名 "<问题>" → 显示问题，把回答读入变量
#
# 结束时，捕获的值以 KEY=VALUE 形式打印，供 agent 解析。
#
# `capture` 会把值回显到终端（agent 从那里读取），
# 所以把观察交给 capture，把「登录」这类操作留给用户作为 step。

set -euo pipefail

step() {
  printf '\n>>> %s\n' "$1"
  read -r -p "    [完成后按回车] " _
}

capture() {
  local var="$1" question="$2" answer
  printf '\n>>> %s\n' "$question"
  read -r -p "    > " answer
  printf -v "$var" '%s' "$answer"
}

# --- 在下方编辑 ---------------------------------------------------------

step "打开 http://localhost:3000 的应用并登录。"

capture ERRORED "点击 'Export' 按钮。是否报错？(y/n)"

capture ERROR_MSG "粘贴报错信息（没有则填 'none'）："

# --- 在上方编辑 ---------------------------------------------------------

printf '\n--- 捕获结果 ---\n'
printf 'ERRORED=%s\n' "$ERRORED"
printf 'ERROR_MSG=%s\n' "$ERROR_MSG"
