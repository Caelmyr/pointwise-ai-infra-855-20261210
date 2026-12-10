# 手势标定接口

`GET /routes` 枚举业务路由。`GET /healthz` 检查连接。所有业务路由使用 JSON POST，或用 `request` 子命令直达。

- `POST /fit` 接受 `grid,captures`，可选 `chunk,stations,labels`。网格含 `step`、可选 `zero,bits`。每条 capture 指定 `serial,station,label,axes`，以及可选 `mass,active`。串号由整批录制作业分配。`/fit/slots` 接受附加 `assignments`，将标签映射到设备整数槽。
- `/books/save` 接受 `name,grid,slots`，每槽使用 `code,label,cells`；距离有可选轴权重 `weights`。`/books/switch` 按 `name,epoch` 启用，`/books/current` 返回现在的 epoch。
- `/packages/issue` 接受 `device,name,probes` 和可选 `minimum,safety`。probe 指定 `clip,label,axes`，响应 `package` 是设备包及内容摘要。
- `/recordings/capture` 使用 `package,device,sequence,readings`，每个 reading 使用 `tick,axes`。`/recordings/import` 用 `recording` 加可选包身份，录制对象含 `device,sequence,ticks,codes`。codes 是逐采样槽号字节的十六进制串。`/recordings/read` 使用 `device,sequence` 和可选左闭右开的 `start,stop`。

`/captures/coverage` 按标签和要求的工位核对目标有效数量。`/fit/sensitivity` 面向校准人员剔除单工位后测偏移。`/grid/pack` 输出连续位串，按低位优先打包有符号网格坐标，最后一字节高位补零。`/packages/export` 返回 base64 帧：4 字节 WCFG，4 字节大端长度，UTF-8 编码 JSON，随后 32 字节 SHA-256。
