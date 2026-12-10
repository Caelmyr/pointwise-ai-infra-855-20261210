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

## 可选容器部署

执行 `docker compose up -d --build`，监听本机 18581。`wristband-state` 卷保存发行和录制。结束用 `docker compose down`。
