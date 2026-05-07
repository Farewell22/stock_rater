
# 需求
## 前提:
@/workspace/B1_Stock_rate/learn/StockTradebyZ 你可以参考其获取K线-保存 这个功能，可以以该工程为基准--其实就是让你改进一下输入接口
claude code 的/stock batch 技能可以读取csv格式的 股票数据文件，形成评分排行列表输出

- 现在主要的问题就是 当获取K线时，需要从文件读取要获取的股票列表，而StockTradebyZ 的输入与我从通达信导出的表格 格式不太一致，所以需要你进行整改
# 整体流程- 说明
- 仅对我的选股流程做出概括，该工程的目的是优化整个流程，最好可以将3-4合并
1. 使用通达信先进行初筛
2. 通达信导出数据（列表）
3. 输入python程序直接获取日线数据，存放到目录中
4. 运行claude code 执行 stock-batch



# 导入数据（stock_list）-- 需求
- 这个主要是从文件获取 股票代码列表，放入tushare 或 腾讯财经api进行获取
1. 支持输入xls/xlxs 的数据：你可以参考 @~/temp/临时条件股20260409.xls 中的格式
2. 支持输入txt文件：你可以参考：@/home/wang/temp/example.txt   中的格式

# 数据获取：
可以配置tushare（StockTradebyZ）或者 腾讯财经 （Holding_teller），增加类似YAML的配置文件




