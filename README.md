# 微企鹅杯 · S1

群友自办的 Dota 2 暖场赛。每期 4 位话事人和 16 位队员，四轮蛇形选人，两场半决赛加一场决赛。每期由运营确认结算，四期后生成赛季名人堂。规则以 [S1 策划书](docs/proposal.md) 为准。

## 本地试玩

使用 Python 3.12 和 Node.js 22.12+ 或 24。先建立虚拟环境并安装依赖。

```sh
python -m venv .venv
# Windows PowerShell
.venv/Scripts/python.exe -m pip install -r requirements.txt
npm ci --prefix frontend
npm run build --prefix frontend
.venv/Scripts/python.exe scripts/preview.py
```

macOS 和 Linux 将上面的 Python 路径换成 `.venv/bin/python`。Windows 安装好依赖后也可以双击 [preview.cmd](preview.cmd)。

打开 [赛事大厅](http://127.0.0.1:8717/) 或 [运营台](http://127.0.0.1:8717/ops)。试玩服务仅监听本机，使用临时 SQLite，重启后重置。试玩不会连接正式库、外部模型或 OpenDota。下列账号只在这个脚本创建的临时库里有效。

| 身份 | 登录方式 |
|---|---|
| 28 位虚拟选手 | 昵称 `企鹅01` 至 `企鹅28`，密码 `preview`。前 6 人愿意当话事人 |
| 试玩运营 | 口令 `preview-ops-only` |

可在不同浏览器会话中登录多位选手，或在「我的报名」中退出后换人。运营和选手的会话彼此独立。

## 跑一场比赛

1. 选手在 `/signup` 注册，使用本站密码和本人 Steam 好友代码。报名截止前可在 `/me` 修改。至少 20 人报名且至少 4 人愿意当话事人，运营才能关报名。
2. `/scoreboard` 公示 24 小时。运营在 `/ops` 复核异议、举报和申诉，可延长复核或提前锁分。提前锁分后无法再改分。投票前重开报名会重新公示。
3. 运营开投票。选手在 `/vote` 选 0–4 位，提交整张选票。关票时按得票、成立的恩怨数、羁绊数、抽签结果排定名次。第五、六位平时仍可上车。
4. 运营开启当期。正式和候补话事人均可在 `/period` 发车，正式优先，候补按第 5、第 6 名补满 4 席。正式后到会挤掉顺位最低的候补。候补顶班时原车位冻结，关门前被挤出恢复原位，顶班至关门则原车位作废。关门后更换席位须先重开。至少 16 人上车后，话事人分别以 4 票关门、4 票开始选人。开始前可 3 票重新开门，2 票清车。运营无权代点。
5. `/draft` 每手 60 秒，另有 1.5 秒网络宽限。超时交换后续最近的不同队长顺位。剩余手均属于同一人时，超时后按 SP 降序、同分按昵称连续自动归队，不再逐手计时。单次超时不扣分。没有代管、位置限制或预算。
6. `/bracket` 公布三种配对期望和最终对阵。缺人方案在群内协商，由运营登记。存在换人时录入实际开打时间，已经打完的场次保留当时的名单。话事人选人后缺席，放鸽子和阵容变更分开登记。
7. 在运营台录入赛果。可选填对局 ID 从 OpenDota 核对，提交前须人工确认。更正半决赛前先把已录入的决赛恢复为待赛。三场均有胜者后可预览并确认结算，正式结算后锁定。作废场需先重赛。
8. 查看 `/standings`、`/grudges`、`/honors` 和对阵页的单局战报。总榜合计话事人和宝可梦两项积分，可切换明细或按期查看。累计第一获「领头鹅」，同分并列。选人称号立即入账，未结算的对局使用同一计分函数生成暂定榜。战报、当期海报、个人卡均在浏览器本地生成，可长按图片保存。

## 开发与部署

激活虚拟环境后运行 `python -m uvicorn app.main:app --reload --port 8000`，另开终端运行 `npm run dev --prefix frontend`，从 Vite 显示的地址访问。未配置数据库连接时，本地自动初始化 SQLite。普通服务没有预置账号。

部署至 Vercel 时选择仓库根目录。先为目标环境创建 PostgreSQL 数据库，设置 `DATABASE_URL` 并用 `python scripts/init_db.py` 幂等建表，再发布应用。已有 S1 库更新至 22 个称号时也需在发布前重跑建表脚本，补齐新增称号。生产和预览环境应使用各自的库。运行时可用 Neon 的池化连接串。部署后检查 `/api/health`、`/api/season` 和运营登录。初始阶段为报名中，页面直接从数据库读取阶段。

| 服务端环境变量 | 说明 |
|---|---|
| `DATABASE_URL` | PostgreSQL 连接串，Vercel 必填。本地 SQLite 可用 `DB_PATH` 指定文件 |
| `OPS_PASSWORD` | 正式运营口令，至少 16 位。未配置时禁止运营登录。更换后在运营台执行「全部登出」 |
| `INVITE_CODE` | 默认留空。设置后报名需邀请码，群链接可用 `/?invite=邀请码` |
| `DOTA_LEAGUE_ID` | 可选。指定后 OpenDota 核对只接受该联赛的对局。联赛展示链接在运营台设置 |
| `FISH_BASE_URL`、`FISH_MODEL`、`FISH_API_KEY` | 聊天服务地址、模型和密钥仅从服务端环境读取。缺少任一项或用户未登录时使用本地赛规 |
| `FISH_PROVIDER` | 协议为 `chat`（默认）或 `responses`。后者可用成对设置的 `FISH_RESPONSES_BASE_URL` 和 `FISH_RESPONSES_MODEL` 覆盖通用配置 |
| `FISH_DAILY_LIMIT` | 每个选手每天真实聊天请求上限，默认 10，按 UTC 日重置 |
| `VISION_API_KEY`、`VISION_BASE_URL`、`VISION_MODEL` | 分数异议截图初审，可配置支持图片的 Chat Completions 端点。未配置或模型不可用时交人工。模型无法直接改分，举报全程人工 |

### 数据与维护

- [SQLAlchemy 表定义](app/schema.py) 同时用于 SQLite 和 PostgreSQL。S1 使用独立的 `s1_` 表，建表脚本保留旧表。旧原型未验证的身份和会话不会自动迁入，参与者需按 S1 规则重新报名。
- 单赛季的小规模状态、期次、选人及比赛快照集中保存在 `s1_season`。写操作通过 PostgreSQL 行锁或 SQLite 写事务串行化。报名、会话、投票、称号定义、逐笔积分、审核材料和审计记录分表保存。赛规和开局参数见 [计分模块](app/services/scoring.py) 与 [配置](config/tournament.yaml)。
- 到期锁分、超时让位和过期清理由访问触发。Vercel 的每日任务访问 `/api/season`，保证无人访问时也会检查。其他环境可定时请求该地址。截图公示结束 7 天后清理，赛季结束 30 天后自动匿名化，保留匿名赛绩。已下载的旧图无法远程撤回。
- 公开页面不展示 Steam 好友代码和单向关系。OpenDota 仅接收对局 ID，名单在本机比对。配置视觉服务后，分数异议原图会发给该服务。聊天服务接收问题、公开赛规、阶段和人数，调用日志只记录协议、状态和用量。
- 遇到重复登记会拒绝或返回已确认结果。「临阵脱逃」按策划书的每次独立事件计算，重复提交同一事件不会重复扣分。计分时按当期实际身份记入对应积分项，混填奖励在双方都出场后结算一次。

### 公开仓库检查

首次开发运行 `git config --local core.hooksPath .githooks`。本地钩子检查暂存文件、提交信息和待推送提交，GitHub Actions 复查推送与拉取请求。手动运行 `python scripts/check_public_config.py` 检查暂存快照。真实配置只在服务端设置，测试使用虚构地址和模拟响应。

如需额外拦截特定标识，可将关键词逐行写在仅本机可见的 `.git/info/private-terms` 中。检查只输出对象编号和问题类别。不要将这份列表或实际匹配内容提交到仓库。

### 验证

```sh
python -m unittest discover -s tests -v
npm test --prefix frontend
npm run build --prefix frontend
```

后端默认在临时 SQLite 运行。将 `TEST_POSTGRES_URL` 指向允许创建 schema 的独立测试库，可在 PostgreSQL 上运行相同测试。每个测试只清理自己新建的随机 schema。外部服务使用模拟响应。实赛前还需在目标微信客户端验证登录、图片保存及所用模型的读图能力。

## 目录

| 路径 | 内容 |
|---|---|
| [`docs/proposal.md`](docs/proposal.md) | 对外策划书（给会长和群友看） |
| [`docs/requirements.md`](docs/requirements.md) | 需求规格（FR / 业务规则 / 验收用例 TC） |
| [`docs/dev-plan.md`](docs/dev-plan.md) | 开发方案（数据模型、API、前端、算法、测试、部署） |
| [`docs/memo.md`](docs/memo.md) | 内部备忘录（已拍板决策与理由） |
| [`docs/title-sim.md`](docs/title-sim.md) | 称号系统数值模拟报告 |
| [`docs/honors.md`](docs/honors.md) | 荣誉与传播系统提案（评审稿） |
| [`docs/announcement.md`](docs/announcement.md) | 群公告 / 宣传稿草稿 |
| [`sim/`](sim/) | 数值模拟脚本（`titlesim.py`、`hacks.py`、`eventsim.py`）与结果 JSON，复现命令见 `docs/title-sim.md` §8 |

## 联系

- 主办：伟大的会长
- 承办：策划 BinBin　·　技术开发 星球杯
- 群友自己玩的，纯图个乐 · 不收费 · 不发奖
