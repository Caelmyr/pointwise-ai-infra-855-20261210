# 现场单槽刷新验证记录 (task 855)

- 时间: 2026-12-10T04:12:32+0000
- 数据库: `/workspace/verification/field-cycle.sqlite3`
- 服务: `http://127.0.0.1:18591` (含一次真实进程重启)
- 刷写规则: `motion-then-manifest`
- 本轮采用槽: **tap**
- 总体: **全部通过**

## 检查步骤

| # | 阶段 | 检查 | 结果 | 细节 |
|---|---|---|---|---|
| 1 | sample | training.csv weighted aggregates are tap (3,0) / rotate (5,0) | ✅ | {'rotate': [5.0, 0.0], 'tap': [3.0, 0.0]} |
| 2 | server | GET /routes lists the refresh routes | ✅ | ['/books/boundary', '/books/current', '/books/delta', '/books/inspect', '/books/save', '/books/switch', '/captures/coverage', '/captures/page', '/cycles/coverage', '/cycles/evaluate', '/cycles/flash', '/cycles/ingest', '/cycles/list', '/cyc |
| 3 | round-0 | original codebook activated at epoch 1 | ✅ | {'activated': 'field-original-855', 'epoch': 1} |
| 4 | round-0 | old package passes (0,0)->tap20 and (8,0)->rotate10 safety | ✅ | {'book': 'field-original-855', 'accuracy': 1.0, 'recall': {'rotate': 1.0, 'tap': 1.0}, 'accepted': True, 'margin_mean': 64.0, 'probes': [{'clip': 'safety-tap-(0,0)', 'expected': 'tap', 'actual': 'tap', 'code': 20}, {'clip': 'safety-rotate-( |
| 5 | round-1 | cycle registered with composite identity manifest | ✅ | {'id': 'field-cycle-855', 'book': 'field-original-855', 'status': 'registered', 'spec': {'book': 'field-original-855', 'cycle': 'field-cycle-855', 'device': 'wrist-field-855', 'gestures': [{'before_cells': [0, 0], 'code': 20, 'label': 'tap' |
| 6 | shard | four composite windows merge; resend adds nothing | ✅ | [{'step': 'B-tail-out-of-order', 'received': 1, 'added': 1, 'repeated': 0, 'station_filtered': 0, 'windows': 1}, {'step': 'A-micro-batch', 'received': 2, 'added': 2, 'repeated': 0, 'station_filtered': 0, 'windows': 3}, {'step': 'B-micro-bat |
| 7 | shard | chunk 1/2/64 yields identical integer slots tap(3,0) rotate(5,0) | ✅ | {'1': {'tap': [3, 0], 'rotate': [5, 0]}, '2': {'tap': [3, 0], 'rotate': [5, 0]}, '64': {'tap': [3, 0], 'rotate': [5, 0]}} |
| 8 | coverage | every registered gesture has A+B valid coverage; missing=[] | ✅ | {'missing': [], 'coverage': [{'label': 'tap', 'station': 'A', 'count': 1, 'masked': 0, 'mass': 1.0, 'required': True, 'covered': True}, {'label': 'tap', 'station': 'B', 'count': 1, 'masked': 0, 'mass': 1.0, 'required': True, 'covered': True |
| 9 | select | two candidates pass; rule deterministically selects tap slot 20 | ✅ | {'rule': 'motion-then-manifest', 'chosen_label': 'tap', 'chosen_code': 20, 'chosen_cells': [3, 0], 'before_cells': [0, 0], 'motion': [3, 0], 'motion_l1': 3, 'ranking': [{'label': 'tap', 'code': 20, 'eligible': True, 'motion_l1': 3, 'motion_ |
| 10 | shard | stateless /refresh/plan on reversed rows agrees | ✅ |  |
| 11 | mirror | unregistered mirror replacement blocks rotate B coverage | ✅ | {'missing': [{'label': 'rotate', 'station': 'B', 'additional': 1}], 'unregistered': ['mirror'], 'eligible': {'tap': True, 'rotate': False}, 'chosen': 'tap'} |
| 12 | conflict | same (A,take-7) different content blocks tap and flash is 400 | ✅ | {'receipt': [{'station': 'A', 'serial': 'take-7', 'label': 'tap', 'problem': 'conflicting window A/take-7 for label tap: same station and local serial carries different content'}], 'blocked': [{'label': 'tap', 'code': 20, 'reasons': ['windo |
| 13 | flash | legal package changes only tap slot 20 to (3,0); safety probes hold | ✅ | {'chosen': {'label': 'tap', 'code': 20, 'before_cells': [0, 0], 'cells': [3, 0], 'motion': [3, 0], 'motion_l1': 3}, 'delta': [{'code': 20, 'before': {'code': 20, 'label': 'tap', 'cells': [0, 0]}, 'after': {'code': 20, 'label': 'tap', 'cells |
| 14 | flash | in-process retry replays the same package and keeps write count 1 | ✅ | {'replay': True, 'same_package': True, 'writes': 1} |
| 15 | edge | new package moves the (4,0) tie edge rotate(10)->tap(20); (3,0) stays tap | ✅ | {'old': [('edge-(4,0)', 'rotate', 10), ('edge-(3,0)', 'tap', 20)], 'new': [('edge-(4,0)', 'tap', 20), ('edge-(3,0)', 'tap', 20)]} |
| 16 | record | new-package recording of (4,0),(3,0) is 1414 and reads tap (3,0) | ✅ | {'codes': '1414', 'package': 'a44e55bfc9454248ddda0ec4e7e6f183a99bd2a5ba9d96a5142a98bed601c387', 'decoded_book': 'refresh-field-cycle-855', 'codes_read': [20, 20], 'axes': [[3.0, 0.0], [3.0, 0.0]], 'counts': {'tap': 2}} |
| 17 | restart | server process restarted and healthy | ✅ |  |
| 18 | restart | post-restart flash retry replays same package; writes remain 1 | ✅ | {'package': 'a44e55bfc945', 'writes': 1, 'cycles': [('field-cycle-855', 'flashed', 1), ('mirror-check-855', 'registered', 0), ('conflict-check-855', 'registered', 0)]} |
| 19 | binding | unknown package -> 404 explicit; wrong device -> 400 explicit | ✅ | {'unknown': {'status': 404, 'error': "'unknown device package 0000000000000000000000000000000000000000000000000000000000000000'"}, 'wrong_device': {'status': 400, 'error': 'recording was uploaded from the wrong wristband: package 501ea7978d |
| 20 | late-stream | old-package late tape reads changed slot at OLD coords (0,0) | ✅ | {'captured_book': 'field-original-855', 'retry_identical': True, 'package': '501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f', 'binding_book': 'field-original-855', 'decoded_book': 'field-original-855', 'axes_range': [[0.0, |
| 21 | restart | new recording timeline is identical after restart | ✅ |  |
| 22 | identity | old/new packages have distinct ids/digests and the one-slot coordinate delta | ✅ | {'old': {'id': '501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f', 'device': 'wrist-field-855', 'book': 'field-original-855', 'digest': '82bca0efff214907f8b51f258151474cb9f5a12bae17eeb37022fce5a61ba8bf', 'slots': {'10': [8,  |
| 23 | binding | recording rebind/code-change rejected; unknown read is 404 | ✅ | {'rebind': (400, 'recording sequence has changed content or package'), 'code_change': (400, 'recording sequence has changed content or package'), 'missing': (404, "'recording does not exist: wrist-field-855#999999'")} |

## 关键证据

### csv_aggregates

```json
{
  "rotate": [
    5.0,
    0.0
  ],
  "tap": [
    3.0,
    0.0
  ]
}
```

### cells_by_chunk

```json
{
  "1": {
    "tap": [
      3,
      0
    ],
    "rotate": [
      5,
      0
    ]
  },
  "2": {
    "tap": [
      3,
      0
    ],
    "rotate": [
      5,
      0
    ]
  },
  "64": {
    "tap": [
      3,
      0
    ],
    "rotate": [
      5,
      0
    ]
  }
}
```

### selection

```json
{
  "rule": "motion-then-manifest",
  "chosen_label": "tap",
  "chosen_code": 20,
  "chosen_cells": [
    3,
    0
  ],
  "before_cells": [
    0,
    0
  ],
  "motion": [
    3,
    0
  ],
  "motion_l1": 3,
  "ranking": [
    {
      "label": "tap",
      "code": 20,
      "eligible": true,
      "motion_l1": 3,
      "motion_squared": 9,
      "manifest_order": 0,
      "block_reasons": [],
      "chosen": true
    },
    {
      "label": "rotate",
      "code": 10,
      "eligible": true,
      "motion_l1": 3,
      "motion_squared": 9,
      "manifest_order": 1,
      "block_reasons": [],
      "chosen": false
    }
  ],
  "rationale": "largest grid-cell displacement from the registered slot; ties broken by earliest manifest position, then slot code, then label"
}
```

### edge_classification

```json
{
  "old": [
    [
      "edge-(4,0)",
      "rotate",
      10
    ],
    [
      "edge-(3,0)",
      "tap",
      20
    ]
  ],
  "new": [
    [
      "edge-(4,0)",
      "tap",
      20
    ],
    [
      "edge-(3,0)",
      "tap",
      20
    ]
  ]
}
```

### new_recording

```json
{
  "codes": "1414",
  "package": "a44e55bfc9454248ddda0ec4e7e6f183a99bd2a5ba9d96a5142a98bed601c387",
  "decoded_book": "refresh-field-cycle-855",
  "codes_read": [
    20,
    20
  ],
  "axes": [
    [
      3.0,
      0.0
    ],
    [
      3.0,
      0.0
    ]
  ],
  "counts": {
    "tap": 2
  }
}
```

### late_old_stream

```json
{
  "captured_book": "field-original-855",
  "retry_identical": true,
  "package": "501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f",
  "binding_book": "field-original-855",
  "decoded_book": "field-original-855",
  "axes_range": [
    [
      0.0,
      0.0
    ]
  ],
  "axes_full": [
    [
      0.0,
      0.0
    ],
    [
      0.0,
      0.0
    ]
  ],
  "codes": [
    20,
    20
  ]
}
```

### package_identity

```json
{
  "old": {
    "id": "501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f",
    "device": "wrist-field-855",
    "book": "field-original-855",
    "digest": "82bca0efff214907f8b51f258151474cb9f5a12bae17eeb37022fce5a61ba8bf",
    "slots": {
      "10": [
        8,
        0
      ],
      "20": [
        0,
        0
      ]
    }
  },
  "new": {
    "id": "a44e55bfc9454248ddda0ec4e7e6f183a99bd2a5ba9d96a5142a98bed601c387",
    "device": "wrist-field-855",
    "book": "refresh-field-cycle-855",
    "digest": "2a47d7341f6a5c9c5714b03f3850fe80fd7731779785d7560f2a977b7d83cd5c",
    "slots": {
      "10": [
        8,
        0
      ],
      "20": [
        3,
        0
      ]
    }
  },
  "mismatch_status": 400,
  "mismatch_error": "package a44e55bfc9454248ddda0ec4e7e6f183a99bd2a5ba9d96a5142a98bed601c387 is bound to wristband wrist-field-855, not wrist-intruder"
}
```

### binding_errors

```json
{
  "unknown": {
    "status": 404,
    "error": "'unknown device package 0000000000000000000000000000000000000000000000000000000000000000'"
  },
  "wrong_device": {
    "status": 400,
    "error": "recording was uploaded from the wrong wristband: package 501ea7978d1cd3a4f23da91a6367dbe4d8dac421060cb15ba575607c3027236f is bound to wrist-field-855, but the recording claims wrist-intruder"
  }
}
```

### mirror

```json
{
  "missing": [
    {
      "label": "rotate",
      "station": "B",
      "additional": 1
    }
  ],
  "unregistered": [
    "mirror"
  ],
  "eligible": {
    "tap": true,
    "rotate": false
  },
  "chosen": "tap"
}
```

### conflict

```json
{
  "receipt": [
    {
      "station": "A",
      "serial": "take-7",
      "label": "tap",
      "problem": "conflicting window A/take-7 for label tap: same station and local serial carries different content"
    }
  ],
  "blocked": [
    {
      "label": "tap",
      "code": 20,
      "reasons": [
        "window-conflict",
        "missing-station-coverage"
      ],
      "missing": [
        {
          "label": "tap",
          "station": "A",
          "additional": 1
        }
      ],
      "conflicts": [
        {
          "station": "A",
          "serial": "take-7",
          "problem": "conflicting window A/take-7 for label tap: same station and local serial carries different content"
        }
      ]
    }
  ],
  "flash_status": 400,
  "flash_error": "no eligible refresh candidate; blocked: tap:window-conflict,missing-station-coverage",
  "writes": 0
}
```

### slot_delta

```json
[
  {
    "code": 20,
    "before": {
      "code": 20,
      "label": "tap",
      "cells": [
        0,
        0
      ]
    },
    "after": {
      "code": 20,
      "label": "tap",
      "cells": [
        3,
        0
      ]
    },
    "motion": [
      3.0,
      0.0
    ]
  }
]
```
