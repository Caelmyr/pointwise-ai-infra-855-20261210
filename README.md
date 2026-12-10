# 腕带手势标定台

## 本机运行

安装 Python 3.11 后，直接在目录内运行：

```sh
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 -m motion_codes --db :memory: demo
PYTHONPATH=src python3 -m motion_codes bench --count 1024 --trials 5
PYTHONPATH=src python3 -m motion_codes fuzz --count 511 --chunk 23
```

演示拟合 tap 和 rotate，生成设备包，通过录制入口实际得到码流并读回时间线。`fit-csv sample_data/grid.json sample_data/training.csv --chunk 3` 接收现有工位导出。

## 工作区和接口

`--db` 在命令名之前指定数据库。`request /routes` 列出在本机调用或 HTTP `serve` 下可用的接口。`docs/SPEC.md` 有采集、包、录制的字段和流程。`docs/DESIGN.md` 说明各子系统怎样访问数据。

## 现场维护周期：分片量化与单槽刷新（task 855）

工位独立导出微批并复用各自本地串号时，窗口身份由 **工位 + 本地串号** 共同限定
（`(station, serial)`）；同一身份同内容重传只纳入一次，同身份不同内容是显式冲突，
会阻塞对应标签的刷新候选。一轮维护只允许把 **一条** 手势槽刷写到实际设备包，
选择规则、覆盖核对、签发与重启幂等都落在 SQLite 台账里。

### 新路由（CLI `request` 与 HTTP `serve` 共用）

- `POST /refresh/register`：同一轮登记原码本 `book`、拟合网格 `grid`（必须与原码本网格一致）、
  预期工位 `stations`、有序手势清单 `gestures=[{"label","stations"}]`（也接受
  `gesture_stations` 映射）、目标设备 `device`、覆盖下限 `minimum`、规则 `rule`。
  每个手势的工位必须是 `stations` 的子集，标签必须存在于原码本。
- `POST /refresh/ingest`：录入一个微批分片 `{cycle, chunk, captures}`。逐行校验，
  按 `(station, serial)` 合并；返回 `added/repeated/station_filtered/conflicts/rejected/windows`。
  只统计登记工位中 `active=true 且 mass>0` 的窗口。
- `POST /refresh/evaluate`：带 `cycle` 时评估已合并台账（`chunk` 仅控制归约分块，
  不改变结果）；不带 `cycle` 时用内联 `captures` 做无状态评估（别名 `/refresh/plan`）。
  返回每标签每指定工位的 `coverage/missing`、冲突、聚合 `raw/cells`、位移和排序后的
  `selection`。量化沿用原网格的 Decimal 半偶舍入（`Grid.quantize`），且**先汇总
  有效向量与权重再量化**（复用 `reducer.moments.reduce_rows`）。
- `POST /refresh/status`：轮次记录 + 评估视图 + `writes` 计数，操作者据此看出本轮采用的槽。
- `POST /refresh/flash`：按规则选一条合格候选，构造 `refresh-<cycle>` 新码本
  （只改选定槽的 `cells`，继承其他槽、整数槽号、网格、轴权重与分类规则），
  经现有 `Installer.issue` 跑固定探针资格并签发 WCFG 包；`refresh_writes` 以
  cycle 为主键保证一轮一条写入。已 `flashed` 的周期再次请求（含重启后）只回放同一包。
  探针不通过时返回 `status:"rejected"` 且不消耗写入。
- `POST /refresh/cycles`：列出轮次状态、选定槽与写入数。
- `POST /packages/inspect`：返回包身份、绑定设备、码本 digest 与每个槽的整数坐标/物理坐标；
  带 `device` 可核对绑定。未知包抛 `KeyError`（HTTP 404），错设备抛 `ValueError`（HTTP 400）。
- `/recordings/read` 已改为**从录制绑定的包内码本**恢复手势与原型坐标
  （响应新增 `binding`、`decoded_digest`、`active_book/epoch` 上下文）；没有包的旧录制
  仍回退当前激活码本，保留既有整批路径与测试。`/recordings/import` 与
  `/recordings/capture` 持续核实设备、包、`(device,sequence)` 绑定：同一录制不可改绑包或换码，
  一致重传返回同一结果。

### 本轮选定的刷写规则

默认规则 `motion-then-manifest`（另提供 `motion-then-code`、`manifest-first`）：

1. 只在候选合格时选择：该标签的**每个**指定工位都有不少于 `minimum`（默认 1）个
   去重后的活动正权窗口、无该标签的窗口冲突、且聚合出非空整数格点；
2. 按候选槽相对原码本坐标的网格 L1 位移 `Σ|new_cell − old_cell|` 从大到小排序；
3. 平局依次按轮次手势清单顺序、最小整数槽号、标签字典序确定。

工作样例中两个候选都通过 A+B 覆盖且位移同为 3：

| 标签 | 原槽号 | 原坐标 | 聚合 raw | 新整数槽 | L1 位移 | 清单顺序 | 结果 |
|---|---|---|---|---|---|---|---|
| tap | 20 | `(0,0)` | `(3,0)` | `(3,0)` | 3 | 0 | **本轮刷写** |
| rotate | 10 | `(8,0)` | `(5,0)` | `(5,0)` | 3 | 1 | 继承不变 |

因此本轮只把 **tap 槽 20 的原型坐标从 `(0,0)` 刷新为 `(3,0)`**，rotate 槽 10 保持 `(8,0)`。

### 一键实测（真实 HTTP 服务 + 中途重启）

```sh
python3 scripts/verify_field_cycle.py            # 默认 verification/field-cycle.sqlite3，自动选端口
python3 scripts/verify_field_cycle.py --port 18591 --db /tmp/field-cycle.sqlite3
```

脚本自启 `python -m motion_codes serve`，全部步骤走 HTTP 入口，中途杀掉并重启服务进程，
写出 `verification/field-cycle-report.json`（含完整请求 transcript）与
`verification/field-cycle-report.md`（检查表与关键证据），服务日志在
`verification/server-phase1.log`、`server-phase2.log`。最近一次运行 **23/23 检查通过**，
全新数据库重跑包身份稳定不变。实际验证步骤与结果：

1. **工作样例**：读取 `sample_data/training.csv` 的 A/B 四行（tap `(2,0)/(4,0)`，
   rotate `(4,0)/(6,0)`，质量均 1），两工位分别用本地串号 `take-7`（tap）与
   `spin-4`（rotate）——跨工位复用同一串号；按 `(station,serial)` 得到 4 个窗口，
   加权聚合得 tap `(3,0)`、rotate `(5,0)`。
2. **登记原码本与旧包**：保存 `field-original-855`（tap=槽20 `(0,0)`，rotate=槽10 `(8,0)`，
   网格 `step=[1,1], bits=8`）并激活（epoch 1）；向 `wrist-field-855` 签发旧包
   `501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f`，
   固定安全探针 `(0,0)`→tap/20、`(8,0)`→rotate/10 全部维持。
3. **分片/乱序/尾块/填充/重投不变性**：按 B 尾块、A 微批、B 微批、空填充块、
   固定宽度重复填充、全量一致重投六片录入；最终 4 个唯一窗口，全量重投 4 条全部
   `repeated`；`chunk=1/2/64` 与逆序无状态 `/refresh/plan` 的整数槽完全一致
   （tap `[3,0]`、rotate `[5,0]`）。
4. **覆盖核对入口**：`/refresh/evaluate` 显示 tap/rotate 在 A、B 各 `count=1,mass=1`，
   `missing=[]`；`/refresh/status` 可直接核对覆盖与缺失。
5. **mirror 回放**：另开 `mirror-check-855` 轮次，向量和权重不变，仅把 B 的 rotate 行
   换成未登记标签 `mirror`（仍为 `(6,0)`）：`missing=[{rotate,B,1}]`、
   `unregistered_labels=["mirror"]`，rotate 候选被 `missing-station-coverage` 阻塞，
   只有 tap 合格，确认无法完成 rotate 覆盖。
6. **冲突显式阻止**：`conflict-check-855` 中同一 `(A,take-7)` 先送 `(2,0)` 再送 `(9,0)`，
   回执记录冲突，tap 候选带 `window-conflict`（且因冲突窗口不计入而缺 A 覆盖），
   `/refresh/flash` 返回 HTTP 400 `no eligible refresh candidate`，写入数为 0。
7. **兑现单槽刷新**：主周期 `/refresh/flash` 按规则选中 tap/20，生成新码本
   `refresh-field-cycle-855` 与新包
   `a44e55bfc9454248ddda0ec4e7e6f183a99bd2a5ba9d96a5142a98bed601c387`；
   `/books/delta` 证明仅 `code=20: (0,0) → (3,0)` 一处变化，槽 10 仍 `(8,0)`，
   网格/权重/槽号继承；安全探针复验分类不变（accepted=true）。
8. **重试与重启幂等**：进程内重试 flash 返回 `replayed=true` 且同一包；重启服务进程后
   再次重试仍回放同一新包，`refresh_writes` 始终为 1，三个周期中仅主周期 `flashed`。
9. **现场边缘手势变化**：用 `/packages/test` 对独立边缘探针 `(4,0)`、`(3,0)` 对比——
   旧包：`(4,0)` 与 tap `(0,0)`/rotate `(8,0)` 等距，按 `(distance,code)` 平局规则
   由小槽号 rotate/10 胜出，`(3,0)`→tap/20，码序 `[10,20]`；新包（tap 原型 `(3,0)`）：
   两点均判 tap/20，码序 `[20,20]`，`(4,0)` 边缘手势由 rotate 改为 tap。
10. **新包录制核对**：用新包经 `/recordings/capture` 录制 `(4,0)`、`(3,0)`
    （sequence 9001，tick 100/101），码流为 `1414`；`/recordings/read` 回读
    codes `[20,20]`、原型坐标 `[[3,0],[3,0]]`、`decoded_book=refresh-field-cycle-855`；
    重启后同一路由结果逐样本一致。
11. **旧码流迟传与时间线身份**：重启后用**旧包**补传 sequence 777001、codes `1414`
    （含被改动的槽 20），上传/重试绑定核实通过；打开时间线，录制绑定旧包
    `501e…`，code 20 按**旧坐标**恢复为 `(0,0)`（区间半开读取单样本亦为 `[0,0]`）。
    `/packages/inspect` 对照：旧包槽 20=`[0,0]`、digest `82bca0ef…`；
    新包槽 20=`[3,0]`、槽 10=`[8,0]`、digest `2a47d734…`；包 id 与 digest 均不同，
    设备同为 `wrist-field-855`。
12. **绑定异常区分**：未知包上传 → HTTP 404 `unknown device package …`；旧包配
    `wrist-intruder` 录制 → HTTP 400 `wrong wristband …`；把 777001 改绑新包或改码
    → HTTP 400 `recording sequence has changed content or package`；读取不存在录制 → 404。
13. **回归**：`PYTHONPATH=src python3 -m unittest discover -s tests` 共 **65 个测试全部通过**
    （原有 51 个 + `tests/test_refresh.py` 新增 14 个，覆盖复合身份、分片不变性、
    mirror 覆盖、冲突阻塞、单槽守卫、规则平局与覆盖选择、operator 覆盖回放、安全探针、
    重启台账与绑定读回）。

## 可选容器部署

执行 `docker compose up -d --build`，监听本机 18581。`wristband-state` 卷保存发行和录制。结束用 `docker compose down`。
