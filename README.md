# PacketLedger

[在线回放](https://weizechen020420-sketch.github.io/packetledger/) · [下载源码](https://github.com/weizechen020420-sketch/packetledger/archive/refs/heads/main.zip)

**设备掉线后，云端缺了 10 条采样。补传结束时，接收数反而多了 2 条。采样到底齐不齐？**

PacketLedger 按网关接收次序重放遥测数据，分别记录每次到达和每个采样点。把时间轴拖到任意一条记录，就能看到当时的缺口、后续补传填上了哪些序号，以及设备重启后有没有误判重复。

![第 16、31、47 次接收后，缺口从 10 降到 5，最后归零](coverage.svg)

*Offline telemetry replay and fault injection with SQLite. Reconcile out-of-order deliveries, inspect conflicting payloads, and revisit each gap as it closes. Python 3.9+, no external dependencies.*

## 运行示例

下载源码并解压，在包含 `packetledger.py` 的目录中执行以下命令。也可以把 [离线回放页](index.html) 下载到本地，用浏览器打开。GitHub 文件页只显示 HTML 源码。

```sh
python3 -B packetledger.py demo --out build
python3 -B -m unittest discover -v
```

Open `build/index.html` and press Play. The slider follows receipt order, not wall-clock time. Re-run the demo to check idempotency. Use a fresh output directory for a different seed or a new experiment.

打开 `build/index.html`，默认停在 ESS-01 / A 的第 16 次接收。点播放，或者拖动滑块到以下位置。

| 接收次序 | 当时知道什么 | 缺口 |
| --- | --- | ---: |
| 11 | 序号从 10 跳到 21，11–20 暂缺 | 10 |
| 26 | 最新序号已到 36，离线队列尚未送达 | 10 |
| 31 | 20、19、18、17、16 已逆序补传 | 5 |
| 36 | 11–20 全部补齐 | 0 |
| 47 | 已收齐 45 个采样点，最后两包重复 | 0 |

## 五个数据流的对照实验

[260 条合成接收记录](samples.jsonl)来自固定故障时间表。随机种子只改变读数和基础传输抖动。下面是默认数据集的实测结果。

| 设备 / 启动批次 | 故障 | 接收 | 唯一采样 | 乱序 | 迟到 | 最终缺失 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| ESS-01 / A | 断连后逆序补传，重复投递 2 次 | 47 | 45 | 10 | 10 | 0 |
| ESS-01 / B | 重启后序号重置，序号 27 出现两份电压值 | 51 | 50 | 0 | 0 | 0 |
| ESS-02 / A | 序号 7、39 未送达 | 52 | 52 | 0 | 0 | 2 |
| ESS-03 / A | 每隔 8 条增加 2.5 秒延迟 | 54 | 54 | 6 | 0 | 0 |
| ESS-04 / A | 序号 24 延迟约 18 秒 | 56 | 56 | 1 | 1 | 0 |
| **合计** | **2 条重复，1 条冲突** | **260** | **257** | **17** | **11** | **2** |

乱序与迟到是两个独立标签，可以同时出现。例子中有 6 条记录比更大序号晚到，但耗时仍低于 15 秒。

## 中断后重试，结果还一样吗？

[重放核验工具](audit_replay.py)先把完整日志一次写入内存数据库，再将相同日志分批写入临时 SQLite 文件。每批提交后关闭连接，重新打开并重发上一批，最后重新导入整份日志。工具将分批重试后的报告和整份重试后的报告分别与一次写入的报告对照，包括每条收据的顺序、首条记录引用、告警和各批次的缺口。临时数据库会自动清理，已有报告和原数据库保持不变。

先用上面的 `demo` 命令生成 `build/report.json`，再运行以下命令。

```sh
python3 -B audit_replay.py samples.jsonl --batch-size 17 --report build/report.json
python3 -B -m unittest test_audit_replay -v
```

默认样例有 260 条接收记录、5 个数据流。按每批 17 条拆成 16 批，重发新增 0 条，完整报告一致。改成 `--batch-size 1` 可核对每条收据单独提交的情况。核对已有报告时，输入要覆盖生成它的完整历史，不能只给最后一批。省略 `--report` 可仅比较两种写入方式。

| 检查对象 | 预期结果 |
| --- | --- |
| 在 ESS-03 / A 的第 12 个采样上分别注入四种故障 | 丢弃后缺失 3 条，延迟后迟到 12 条，重复后重复 3 条，冲突后冲突 2 条 |
| 同一毫秒内，A 批次重发与 B 批次新采样交错 | 两批序号都从 1 开始，各自保留首条收据 |
| 仅修改已导出报告的首条收据引用 | 即使总数没变，也会定位到 `$.events[0].canonical` |

核验退出码 **0** 表示重放结果一致，**1** 表示发现差异，**2** 表示参数、输入或存储错误。默认示例可以复现，同时仍有两处缺口和一条冲突，所以 `replay --check` 仍会返回 1。测试模拟了提交成功后连接中断再重试，未模拟提交途中断电或磁盘损坏。

## 给一条采样注入故障

下面人为丢弃 ESS-03 的第 12 条采样，验证最终缺口从 2 增至 3。新文件要求路径尚不存在。另选一个输出目录，避免和原实验的收据混在一起。

```sh
python3 -B packetledger.py inject samples.jsonl build/drop.jsonl drop \
  --device ESS-03 --boot A --seq 12
python3 -B packetledger.py replay build/drop.jsonl --out build/drop
```

将 `drop` 换为 `delay`、`duplicate` 或 `conflict` 可分别延迟原包、增加同内容重传、增加电压最低位不同的重传。可用 `--delay-ms 2500` 设置附加延迟，默认 15000 毫秒。目标序号必须恰好命中一条接收记录，避免改错已重传的包。

## 接入自己的采样记录

每行一个 JSON 对象，UTF-8 编码。按网关时间 `recv_ms` 非递减排列，同毫秒按文件顺序判定先后。设备采样时间可以乱序。

```json
{"receipt":"rx-0001","device":"rack-7","boot":"b12","seq":1,"sent_ms":1790812801000,"recv_ms":1790812801050,"mv":24100,"ma":3400,"temp_dc":280}
```

| 字段 | 约定 |
| --- | --- |
| `receipt` | 每次接收的唯一编号，重放同一次接收时保留原值 |
| `device`, `boot` | 设备编号、启动批次。每次重启或计数器回绕都要换批次 |
| `seq` | 批次内从 1 开始的采样序号，最大 1,000,000 |
| `sent_ms`, `recv_ms` | 采样和接收的 Unix 毫秒时间，假设两端时钟已同步 |
| `mv`, `ma`, `temp_dc` | 整数毫伏、整数毫安、十分之一摄氏度。280 代表 28.0 °C |

三个编号均为 1–64 位 ASCII 字母、数字或 `._:-`。多余字段、重复 JSON 键、浮点数、布尔值和负传输时间会导致整批拒收。

```sh
python3 -B packetledger.py replay samples.jsonl --out build/audit --check
```

- 退出码 **0** 表示处理成功且通过所选检查。
- 退出码 **1** 表示开启了 `--check`，且最终仍有缺口或内容冲突。上面的示例故意触发此分支，报告照常导出。
- 退出码 **2** 表示参数、输入或存储错误。输入校验失败时本批数据整体回滚。报告导出在数据库提交后执行，若导出失败，修复路径后可重跑。

## 核对规则

SQLite 只存一张接收流水表 `receipts`。局部唯一索引约束每个 `(device, boot, seq)` 只能有一条 `sample`，视图 `samples` 取出这批首条记录。写入使用 `BEGIN IMMEDIATE` 事务。

1. **同一接收再次导入**。相同 `receipt` 且所有字段一致就跳过，任何字段不同都回滚。次日可以导入增量文件，也可重放包含旧收据的完整文件。
2. **相同采样再次送达**。不同收据下，比较采样时间和三项读数。完全一致记为 `duplicate`，不同记为 `conflict`。两者都保留，并用 `canonical` 指向首次接收。先到值用于统计，冲突仍需人工核查。
3. **追踪缺口**。每个批次当前缺失数等于已见最大序号减去唯一采样数。只对首次出现且低于此前最大序号的样本标记乱序。每次接收延迟达到 15 秒即标记迟到。
4. **统计告警**。只对首次接收计数。合成实验以电流绝对值达到 8000 mA、温度达到 60 °C 为两条独立规则。同一采样可能触发两项。阈值仅用于测试计数逻辑。

`ledger.db` 可直接查询，`report.json` 保留每条收据的判定及各流缺口闭区间，`index.html` 嵌入完整报告，无需服务端。下面的 SQL 将冲突值与首次采样并排展示。

```sql
SELECT r.device, r.boot, r.seq, s.receipt AS first_id, r.receipt AS retry_id,
       s.mv AS first_mv, r.mv AS retry_mv
FROM receipts AS r JOIN samples AS s ON s.receipt = r.canonical
WHERE r.kind = 'conflict';
```

## 源码导航

| 文件 | 用途 |
| --- | --- |
| [packetledger.py](packetledger.py) | 命令行入口、检查退出码与报告写入 |
| [faults.py](faults.py) | 生成回放记录并注入故障 |
| [ledger.py](ledger.py) | 验证输入、写入 SQLite、核对缺口与冲突 |
| [audit_replay.py](audit_replay.py)、[test_audit_replay.py](test_audit_replay.py) | 重启后重试、逐项比较导出报告与故障对照 |
| [dashboard.py](dashboard.py) | 将回放数据封装为离线交互页面 |
| [test_ledger.py](test_ledger.py)、[test_cli.py](test_cli.py) | 数据一致性、故障注入、命令行与导出测试 |

## 边界与验证

最后一条之后是否还有采样，单靠序号无法判断。完全没有到达的设备不会出现在报告中。若只有截取的中间一段日志，序号 1 到首个已见序号之间会被计入缺口。回放使用接收顺序，无法自动修复网关时钟回拨。

导出报告需要在内存中保留所有接收记录。每个流只保存已见序号，最终排序合并为缺口区间，不为每个缺失序号分配对象。建议按实验分目录，避免多个进程同时向同一目录导出报告。

测试覆盖分批重放、跨连接持久化、收据碰撞回滚、重启隔离、阈值边界、故障注入、随机缺口对照和 CLI 退出码。运行默认示例后，可用 `python3 -B coverage_figure.py` 从 JSON 报告重绘页首图。
