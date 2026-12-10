# 手势标定数据路径

`captures` 检查串号并导入整批工位录制，统计有效权重、工位与标签；整批路径以串号为窗口身份。`axes` 拥有单一量化网格、畸变核验和打包格式。`reducer` 用有效样本拟合离散原型并提供工位敏感度。

`codebooks` 保存不可变手势槽。设备包发送前由 `devices` 在独立探针上模拟分类并校验关键安全手势。每个安装包绑定设备、码本身份及内容校验摘要。

`recordings` 接收设备已生成的码流或用指定设备包现场录制。SQLite 按设备和录制序号保存数据；读回器使用**该录制绑定包内的码本**解码整数槽并恢复原型坐标，因此更新码本后迟传的旧码流仍显示旧坐标，重启后同一路由结果不变；无包的旧录制回退当前激活码本。

`refresh` 是现场维护周期的分片刷新层：`refresh_cycles` 登记原码本、网格、预期工位与每个手势的指定工位；`refresh_windows` 以 `(station,serial)` 为复合窗口身份合并分片（同内容重传一次、异内容冲突阻塞候选）；评估时复用 `reducer` 的加权聚合与同一网格舍入，按覆盖门槛产出候选，再由确定性规则 `motion-then-manifest` 选唯一槽；`refresh_writes` 以周期为主键保证一轮只写一条槽，`flashed` 周期的重试与重启回放同一设备包。新码本仍是不可变 `codebooks` 记录，新包仍由 `devices.Installer` 签发并通过探针。

`diagnostics` 提供合成扰动、拟合时间和不同位深下的探针分类剖面。CLI 与 HTTP 共用相同业务入口。HTTP 每请求用独立 SQLite 连接，写操作使用即时事务。`scripts/verify_field_cycle.py` 用真实 HTTP 服务与进程重启跑通 task 855 的完整现场流程，证据落在 `verification/`。
