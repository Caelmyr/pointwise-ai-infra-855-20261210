# 手势标定接口

`GET /routes` 枚举业务路由。`GET /healthz` 检查连接。所有业务路由使用 JSON POST，或用 `request` 子命令直达。

- `POST /fit` 接受 `grid,captures`，可选 `chunk,stations,labels`。网格含 `step`、可选 `zero,bits`。每条 capture 指定 `serial,station,label,axes`，以及可选 `mass,active`。串号由整批录制作业分配（整批路径以串号为窗口身份）。`/fit/slots` 接受附加 `assignments`，将标签映射到设备整数槽。
- `/books/save` 接受 `name,grid,slots`，每槽使用 `code,label,cells`；距离有可选轴权重 `weights`。`/books/switch` 按 `name,epoch` 启用，`/books/current` 返回现在的 epoch。
- `/packages/issue` 接受 `device,name,probes` 和可选 `minimum,safety`。probe 指定 `clip,label,axes`，响应 `package` 是设备包及内容摘要。
- `/packages/inspect` 接受 `package` 和可选 `device`，返回包身份、绑定设备、码本 digest、网格/权重与每槽 `code,label,cells,axes`；未知包为 404，设备不符为 400。
- `/recordings/capture` 使用 `package,device,sequence,readings`，每个 reading 使用 `tick,axes`。`/recordings/import` 用 `recording` 加可选包身份，录制对象含 `device,sequence,ticks,codes`。codes 是逐采样槽号字节的十六进制串。`/recordings/read` 使用 `device,sequence` 和可选左闭右开的 `start,stop`；读回始终用录制**绑定包内的码本**解码（响应含 `binding` 包/设备/码本身份与每样本 `axes` 原型坐标），无包的旧录制回退当前激活码本。
- `/captures/coverage` 按标签和要求的工位核对目标有效数量。`/fit/sensitivity` 面向校准人员剔除单工位后测偏移。`/grid/pack` 输出连续位串，按低位优先打包有符号网格坐标，最后一字节高位补零。`/packages/export` 返回 base64 帧：4 字节 WCFG，4 字节大端长度，UTF-8 编码 JSON，随后 32 字节 SHA-256。

## 分片刷新轮次（task 855）

窗口身份为 `(station, serial)`：不同工位复用同一本地串号是不同窗口。轮次状态持久化在 SQLite，服务重启后生效；一个周期只允许一条手势槽写入。

- `POST /refresh/register` 登记同一轮：`cycle`（≤32 字符，缺省 `maintenance`）、`book`（已存在的原码本名）、`grid`（必须与原码本网格相等）、`stations`（预期工位数组）、`device`（接收更新包的腕带）、可选 `minimum`（每工位有效窗口下限，默认 1）、`rule`（`motion-then-manifest` 默认 / `motion-then-code` / `manifest-first`）、以及 `gestures`（有序数组，每项 `{label,stations}`）或 `gesture_stations`（标签→工位映射，按标签排序）。每个手势的工位必须包含于 `stations`，标签必须是原码本已有槽。重复登记同一轮且清单一致时幂等。
- `POST /refresh/ingest` 录入分片：`cycle,chunk`（任意标记，仅回执/日志用）、`captures`（capture 对象数组，也接受 `rows`）。有效行按 `(station,serial)` 归并：新身份计入 `added`；同身份同内容计入 `repeated` 且只参与一次汇总；同身份不同内容置冲突并写入 `refresh_conflicts`，回执 `conflicts` 显式给出 `station/serial/label/problem`，该标签候选被 `window-conflict` 阻塞。未登记工位的行计入 `station_filtered` 且不参与拟合；非法行进入 `rejected`。
- `POST /refresh/evaluate`（别名 `/refresh/plan`）：带 `cycle` 时评估持久化台账，可选 `chunk`（默认 64，仅影响归约分块）；不带 `cycle` 时按文档内 `grid/stations/gestures/book/captures` 做无状态评估。响应含 `windows`（唯一/纳入/冲突/重传/拒绝/过滤计数）、`coverage`（每标签每指定工位 `count,masked,mass,covered`）、`missing`（`{label,station,additional}`）、`conflicts`、`unregistered_labels`、`candidates`（`code,before_cells,raw,cells,motion,motion_l1,used,mass,station_mass,residual_rms,eligible,block_reasons`）、`blocked` 与 `selection`（规则、完整排名 `ranking`、`chosen_label/chosen_code`、`rationale`）。候选合格条件：每个指定工位有效覆盖达标、无冲突、聚合得到整数格点且原码本有对应槽。聚合先对有效向量按质量求和取加权均值，再经原 `Grid.quantize`（Decimal ROUND_HALF_EVEN、同一边界裁剪）。
- `POST /refresh/status`：返回 `{cycle, evaluation, writes}`；`cycle.status` 为 `registered` 或 `flashed`，并带 `chosen_label/chosen_code/new_book/package/selection`。
- `POST /refresh/flash`：请求体含 `cycle` 与签发探针 `probes`、可选 `safety,minimum,choose`。首次刷写按 `selection` 规则（或显式 `choose` 一个合格候选）选定唯一槽；以原码本为底生成名为 `refresh-<cycle>` 的新不可变码本，**仅替换选定槽的 `cells`**（`/books/delta` 必须恰好一条变更，否则拒绝），然后调用既有设备签发流程做探针资格校验。签发成功后在同一事务写入 `refresh_writes`（`cycle` 主键）并把周期置为 `flashed`，响应含 `status:"issued"`、`chosen`、`book/digest`、`inherited`、`package` 与资格报告 `report`。探针不通过返回 `status:"rejected"`，不写台账。已 `flashed` 的周期再次调用（任意探针、任意进程/重启后）返回 `replayed:true` 与同一 `package`/`digest`。
- `POST /refresh/cycles`：可选 `device` 过滤，列出各周期 `id,book,status,device,chosen_label,chosen_code,new_book,package,writes`。

## 录制绑定与错误区分

- `/recordings/import`、`/recordings/capture`、`/recordings/read` 都以 `(device,sequence)` 定位录制；上传时校验包存在且 `package.device == recording.device`，并校验包内码本 digest。
- 同一 `(device,sequence)` 已存在时，码流/时间戳规范化内容必须完全一致、包身份必须一致，否则 400 `recording sequence has changed content or package`；一致重传幂等。
- 未知包 id：服务层 `KeyError`，HTTP 404 `{"error":"unknown device package …"}`；包属于其他设备：`ValueError`，HTTP 400（录制上传文案含 `wrong wristband`，包检查/分类文案含 `different/bound to wristband`）。未知录制/周期/码本同样分别为 404。
- 迟传旧码流时显式带上其原始包 id，读回得到旧原型坐标；新设备使用签发给它的更新包，二者包身份与坐标可经 `/packages/inspect` 对照。

## 验证脚本

`scripts/verify_field_cycle.py` 以子进程启动真实 `motion_codes serve`，执行上述完整现场流程（含中途重启），断言 23 项检查并写出 `verification/field-cycle-report.json`（含 HTTP transcript）与 `verification/field-cycle-report.md`。`tests/test_refresh.py` 提供 14 个单元/集成测试；全量 `python3 -m unittest discover -s tests` 共 65 个测试。

路由别名：`/refresh/plan`、`/refresh/coverage` 与 `/refresh/evaluate` 同入口；`/refresh/apply` 与 `/refresh/flash` 同入口；`/cycles/register|ingest|evaluate|coverage|status|flash|list` 分别是上述 `/refresh/*` 对应操作的短别名。
