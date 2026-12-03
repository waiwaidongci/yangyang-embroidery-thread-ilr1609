# 手绣挂幅色线覆面复绣配包

南湾手绣坊的四位挂幅复绣师与一名配线员的纯后端工作流。师傅用点阵照片记同一纹样四种线色覆盖点。不同尺寸不能直接比点数，对着总占比改一个颜色会连带影响其余分量，往年逐条纠补时也容易用错色线包。交接纹样冷暖与组内色平衡坐标、对应色组短缺和按工作台色线格位生成的复绣配包单。

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18322/healthz
curl --fail http://127.0.0.1:18322/api/workflow
```

直接访问 API 使用端口 19322，通过网关使用 18322，PostgreSQL 映射至 17822。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `nanwan-embroidery-motif-board-22.json` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-embroidery-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/embroidery-color-cover-counts` 定位 `nanwan-embroidery-motif-board-22.json`。自有批次通过 `POST /api/embroidery-color-cover-counts` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 顺序二分等距对数比编码（ILR） 指标 `holdout_reference_rmse`。门槛为 ≤ 0.15，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18322/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-embroidery-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/embroidery-rework-trays?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

每幅挂幅按四种色线计覆盖点。先按总点数闭合，有零点的颜色用半个覆盖点的等价份额替代，同时等比压缩其余颜色。ILR 的三条正交轴为暖组几何均值与冷组几何均值之比、暖组朱红与赭色之比、冷组靛青与玉绿之比。每种纹样按非留出参考框均值定锚，留一整框核验距离均方根。坐标逆变换把目标转回合法的四份比例，以颜色目标减实际估计备料方向。和每种颜色相对同一几何均值的 CLR 不同，本批三轴各有独立解释，去掉了线性依赖。

15:00 配线员比对纹样留出参考框，15:30 复绣师领取色线托盘。每个名额代表一个待复绣框的补线托盘。整框只取异常最明显的测次，优先覆盖尚少的颜色。托盘上附受影响的比值轴和缺色百分点，复绣师据此展开对应色区。

## 同框复绣配包执行

审批发布后，同一复绣框可拆给几位复绣师并行，规则落在 `backend/src/domain/rework.py`（纯函数，可离线单测）：

- 每包写明 `cover_color`（盖掉哪色底线）、`add_color`（补哪色）、`points`（点数），并在 `basis` 里回读参考中心、目标/实占比、各色缺口与发出前色差。
- 一组配包发出前做全排列校验（`validate_dispatch`）：任意领取顺序下都须逐包缩小与获批参考的 ILR 色差，且任何盖色都不透支当前底线，否则整组拒绝发出。先沿盖→补方向求出严格单调下降的最大安全点数，再按工位数等分，余数并入末包。
- 晚到的复点用 `POST /api/rework-groups/{id}/recount` 更正原照片并按纹样重算参考中心；已开缝的包方案冻结，仍照原包点数收实缝回执。
- 已开缝用 `.../receipt` 按原包点数登记实缝；未开缝整组等回执齐后，由审核员调用 `.../revalidate` 按实缝点数整组重算色差。通过置 `verified`，过不了置 `stopped` 停缝；`.../return` 退盘腾出格位。
- 复点与开缝并发时，每个事件在同一行锁内取组内单调 `seq`，按确认先后串行裁决，可在 `GET /api/rework-groups/{id}` 回读完整事件流与每包配色依据。

| 接口 | 角色 | 含义 |
|---|---|---|
| `POST /api/runs/{id}/rework-groups` | analyst | 为某 motif/frame 生成并校验发出一组配包 |
| `GET /api/runs/{id}/rework-groups` | 已登录 | 列出该发布下的配包组 |
| `GET /api/rework-groups/{id}` | 已登录 | 配包组状态、分包依据与确认事件流 |
| `POST /api/rework-groups/{id}/open` | 已登录 | 开缝领取某包（冻结方案） |
| `POST /api/rework-groups/{id}/receipt` | 已登录 | 按原包点数提交实缝回执 |
| `POST /api/rework-groups/{id}/return` | 已登录 | 退盘腾格，整组停缝 |
| `POST /api/rework-groups/{id}/revalidate` | reviewer | 回执齐后按实缝点数整组重验 |
| `POST /api/rework-groups/{id}/recount` | analyst | 晚到复点更正原照片并重算参考 |

模拟六种纹样及不同大小拍摄框，共 180 张覆盖单。等比放大非零覆盖次数应保持坐标和还原构成，零覆盖按半点处理。少于四十点或同一纹样少于三个不同参考框时拒绝计算。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `motif` | 类别字符串 |
| `frame` | 类别字符串 |
| `role_name` | 类别字符串 |
| `scarlet_count` | 0–2000 |
| `ochre_count` | 0–2000 |
| `indigo_count` | 0–2000 |
| `jade_count` | 0–2000 |

调优字段为 `balance_limit`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
