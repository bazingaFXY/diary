# Diary

自托管的 **Markdown 日记**，适合个人 / 内网使用。

技术栈：FastAPI + MySQL + 静态 Web 界面。**MySQL 只存索引与元数据**；正文、历史版本与附件都在 `data/` 目录。

> English docs: [README.en.md](README.en.md)

默认地址：`http://<host>:8787`

### 界面预览

> 真实前端截图；日记正文、篇目预览与用户名等隐私信息已模糊处理。

<p align="center">
  <img src="docs/screenshots/desktop-calendar.jpg" alt="浅色主题：日历与编辑器" width="820" />
</p>

<p align="center">
  <img src="docs/screenshots/desktop-editor-dark.jpg" alt="深色主题：日历与编辑器" width="820" />
  &nbsp;
  <img src="docs/screenshots/mobile-day-list.jpg" alt="手机端：当日篇目" width="280" />
</p>

---

## 功能概览

### 写作与浏览
- **日历**：月视图（可快速选月）、年视图（含统计）
- **同日多篇**：一天可以写多篇日志；日历侧栏列出当日篇目
- **主题**：浅色 / 深色 / 跟随系统（保存在浏览器）
- **编辑器**：Markdown 工具栏、快捷键（Ctrl/Cmd+B/I/K/S）
- **视图**：编辑 / 分栏（左右|上下）/ 预览；分栏滚动同步
- **放大**：编辑区全屏专注模式（Esc 退出）
- **自动保存**：防抖保存；切换日期前也会保存
- **星标 / 历史版本 / 回收站**（保留天数可配置）

### 标题、情绪与标签
- 标题可点击修改；时间线无标题只显示日期，日历无标题显示「日志」
- 情绪、标签可多选，支持自定义新增与删除

### 搜索
- 时间线搜索：关键词、情绪、标签、日期范围；搜索一次返回全部匹配（不分页）
- 先查标题/标签/情绪/预览，必要时再打开正文文件，兼顾速度
- 搜索面板可折叠

### 附件
- 图片与文件（单文件 ≤ 300MB）；流式上传；可粘贴图片上传
- 存放路径：`data/users/<username>/files/<日期>/<entry_id>/`

### 备份
- 日记正文与附件在磁盘（如 RAID）上，一般不必再另备一份 Markdown
- 管理员可备份 **MySQL 元数据**到 `data/backups/mysql/`（账户页或 `./scripts/backup_db.sh`）

### 导入 / 导出
- 导出 ZIP（`entries/*.md` + `meta.json` + `files/`）
- 导入 ZIP 或单个 `YYYY-MM-DD.md`

### 账户
- JWT 登录；首位注册用户为管理员
- 可改用户名 / 密码；管理员可管理用户与系统设置

---

## 快速开始

### 方式 A — 应用 + 自带 MySQL

```bash
git clone <your-fork-or-repo-url> diary
cd diary
cp .env.example .env
# 设置足够强的 SECRET_KEY，并配置：
# DATABASE_URL=mysql+pymysql://diary:diarypass@mysql:3306/diary?charset=utf8mb4
docker compose --profile with-db up -d --build
```

打开 `http://127.0.0.1:8787`，注册首位管理员账号。

### 方式 B — 已有 MySQL

```bash
cp .env.example .env
# 编辑 SECRET_KEY 与 DATABASE_URL
mkdir -p data
docker compose up -d --build
```

若要在已有 MySQL 容器里创建库与用户，可用：

```bash
export MYSQL_ROOT_PASSWORD='...'
export MYSQL_CONTAINER=mysql
export MYSQL_HOST=127.0.0.1
export MYSQL_PORT=3306
./scripts/bootstrap_db.sh
docker compose up -d --build
```

### 方式 C — Host 网络（NAS / 内网）

若 MySQL 已在宿主机监听，并希望使用 `network_mode: host`：

```bash
docker compose -f docker-compose.host.yml up -d --build
```

---

## 环境变量

| 变量 | 含义 |
|------|------|
| `APP_NAME` | 站点标题 |
| `SECRET_KEY` | JWT 签名密钥（**必填**，不能继续用占位符） |
| `DATABASE_URL` | SQLAlchemy 连接串 |
| `DATA_DIR` | 容器内数据根目录（默认 `/app/data`） |
| `ALLOW_REGISTER` | 首位用户之后是否开放注册（默认 `false`） |
| `ACCESS_TOKEN_EXPIRE_HOURS` | 登录有效期 |
| `MAX_REVISIONS_PER_ENTRY` | 每篇日志保留的历史版本上限 |
| `TRASH_RETAIN_DAYS` | 回收站保留天数 |

弱密钥 / 占位 `SECRET_KEY` 会在**启动时被拒绝**。

---

## 存储布局

```
data/
  users/<username>/
    entries/YYYY-MM-DD/<entry_id>.md   # 同一天可有多篇
    history/YYYY-MM-DD/<entry_id>/vN.md
    files/YYYY-MM-DD/<entry_id>/<file>
  logs/
    diary.log      # 应用 + HTTP（轮转；迁移不会删除）
    audit.log      # 登录 / CRUD / 导入导出 / 管理操作
```

日志按 **50MB × 10** 个文件轮转。审计日志记录元数据（数量、日期、用户名等），**不记录密码或日记全文**。

> `data/` 下的真实日记内容已 **gitignore**（只保留 `data/.gitkeep`）。

---

## 运维

```bash
docker compose logs -f diary
docker compose restart diary
curl -s http://127.0.0.1:8787/health
```

`./app` 以 bind-mount 方式挂载；改 Python / 前端后重启容器即可。依赖变更后需要重新 build。

---

## API 速览（Bearer Token）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/health` | 健康检查 |
| POST | `/api/auth/register` `/login` | 注册 / 登录（有限流） |
| GET/PUT | `/api/entries/by-date/{date}` | 按日读写 |
| GET | `/api/entries?q=&mood=&tag=&from=&to=` | 列表 / 搜索 |
| GET | `/api/entries/stats` | 年视图统计 |
| GET/POST | `/api/entries/export` `/import` | 备份 / 恢复 |
| POST | `/api/entries/by-date/{date}/files` | 上传附件 |

附件预览可能通过 `?access_token=` 给 `<img>` 使用——请把这类 URL 当敏感信息对待。

---

## 导入 Markdown 文件

```bash
python3 scripts/import_md.py \
  --base http://127.0.0.1:8787 \
  --dir /path/to/md-folder \
  --username yourname \
  --password yourpass
```

文件名需为 `YYYY-MM-DD.md`。

---

## 备份

1. `data/users/` — 正文与附件  
2. MySQL `diary` 库 — 索引 / 元数据  
3. 或在应用内：**账户 → 全部导出**

---

## 安全提示

- 主要面向**可信网络**；若对外暴露，请放在 HTTPS / 反向代理之后
- 不要提交 `.env`、`.secret`、`.dbpass` 或 `data/`
- 创建管理员后建议关闭开放注册
- 详见 [SECURITY.md](SECURITY.md)

---

## 贡献

见 [CONTRIBUTING.md](CONTRIBUTING.md)。

---

## 许可证

[MIT](LICENSE)
