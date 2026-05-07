#!/bin/bash
# Stock_rater 一键工具
#
# 流水线模式:
#   ./run.sh                           # 使用默认配置（下载→评分→入库→清理）
#   ./run.sh --skip-fetch              # 跳过下载，直接评分
#   ./run.sh --run-name "早盘扫描"      # 为本次运行起名
#
# 数据库查询:
#   ./run.sh query                     # 列出所有运行记录
#   ./run.sh query 1                   # 查看第1次运行评分结果
#   ./run.sh query 1 --signal B1       # 筛选B1信号
#   ./run.sh query annotate 1 301587 --success   # 标记成功选股
#   ./run.sh query rename 1 "新名称"   # 重命名
#   ./run.sh query delete 1            # 删除运行记录
#   ./run.sh query successful          # 查看所有成功选股
#
# 股票池监控:
#   ./run.sh monitor pool list                     # 列出池中股票
#   ./run.sh monitor pool add 000423 "东阿阿胶"     # 添加股票
#   ./run.sh monitor pool remove 000423             # 移除股票
#   ./run.sh monitor pool import ./my_stocks.txt    # 导入股票列表
#   ./run.sh monitor run                            # 立即执行一次监控
#   ./run.sh monitor schedule                       # 启动定时调度
#   ./run.sh monitor history runs                   # 查看监控历史
#   ./run.sh monitor history run 1 --signal B1      # 筛选B1信号
#   ./run.sh monitor history stock 000423           # 查看股票历史
#
# 前端管理:
#   ./run.sh web                                 # 启动Streamlit前端管理页面

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# 激活虚拟环境
source ~/python_env/B1_RATE/bin/activate

# 子命令路由
case "${1:-}" in
    query)
        shift
        python -m pipeline.db_query "$@"
        ;;
    monitor)
        shift
        python -m pipeline.monitor "$@"
        ;;
    web)
        shift
        streamlit run web/app.py "$@"
        ;;
    *)
        # 默认：执行流水线
        python -m pipeline.run_all "$@"
        ;;
esac
