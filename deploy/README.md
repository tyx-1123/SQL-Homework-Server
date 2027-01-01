# 部署与运维

新服务器使用[根目录 Docker 部署](../README.md#docker-服务器部署)。本页的部署命令和配置路径供外部 MySQL 方案使用。

## 本地与生产边界

本机使用现有 MySQL 8，API 与执行器只绑定本地回环地址。开发版执行器使用受限的项目账号，学生库独立，另有 SQL 语法检查。上线前需设置数据库级隔离。业务库账号不能访问沙箱，沙箱所在实例建议与业务实例分离。

生产 Compose 默认设置 `MYSQL_SCOPED_ACCOUNTS=true`。每次执行会创建随机短期账号，权限仅覆盖目标库的 SELECT、INSERT、UPDATE、DELETE、CREATE、INDEX 和 REFERENCES，结束时回收。执行器的管理账号需有创建和删除用户的权限，以及仅限学生与临时库前缀的建库、删库和相应授权权限。请数据库管理员单独配置该账号，勿给业务应用管理员权限。需要 MySQL 8 默认的 `partial_revokes=OFF`。不支持创建长期视图。进程非正常退出时应核查遗留的临时账号和库，勿清理名称包含 `_preview_s_` 的学生库。开发环境可在 `backend/executor/.env` 显式启用相同模式，须先备齐权限。

正式学生库按学号命名，如 `sqlhw_students_20260001`。仅字母、数字和下划线的学号直接显示在库名中，其他字符会安全转换并附短校验后缀。学生表仍使用数据库名前缀和账号权限隔离。旧的 `_preview_s_<hash>` 学生库会在该学生首次登录或访问沙箱时迁移，使用一条跨库表重命名保留现有表、数据和外键。若目标库已含内容或旧库有不支持的对象，系统会停止迁移并保留源数据，不会覆盖。备份脚本会按业务库中的在册学号收集新旧库。

## 生产部署

1. 备份业务库、学生库及参考图。设置专用服务器和解析到该服务器的域名，放行 80 和 443，MySQL、API、执行器保留在内网。只在目标服务器保存密钥。将两个后端环境文件从模板初始化，设置强 JWT 密钥、初始管理员密码、模型地址与密钥、匹配的执行器令牌和上下文签名密钥。
2. 在 `deploy/.env` 中设置 `APP_DOMAIN`（仅域名）、`SQLHW_DATABASE_URL`（容器可访问的 MySQL 业务连接串）和 `SQLHW_EXECUTOR_DB_HOST`。特殊字符需在连接串中 URL 编码。Compose 复用外部 MySQL，容器中的 localhost 不指向宿主。请勿将开发库直接用于生产。
3. 在 deploy 目录执行 `docker compose config --quiet`。检查生产环境使用 HTTPS 模型地址、禁用演示模式、无多余的开发账号。把既有参考图复制到 uploads 卷。首次部署由 API 执行迁移，MySQL 需要 CREATE、ALTER 和 INDEX 等迁移权限。大表扩容须在维护窗口执行。
4. 执行 `docker compose up -d --build`，用 `docker compose ps` 核对状态。Caddy 自动申请证书。API 就绪探针为 `/api/v1/ready`，执行器在内网提供 `/health`。教师可在统计页检查 Worker 心跳与执行器。若 Worker 未启动或队列增长，请检查 `docker compose logs --tail=100 worker`。检查后台任务量后再扩容，模型服务需要足够的并发配额。
5. 上线前用专用测试班验证账号隔离、重复提交、低分复核、导出、图片、模型和隐藏用例，再配置网关登录限流与告警。确认磁盘容量、备份保留期和异常恢复流程。Docker 方案与本地服务不要同时连接同一个业务库。

## 上线配置与验收

- API 与 Worker 共用业务库和同一份配置。首次升级前检查 `ADMIN_ACCOUNT` 匹配原管理员，备份后再执行自动迁移。若学号重复，先按学籍核对修正。不要自动合并账号。
- `GRADING_CONCURRENCY` 默认 3，`PROJECT_CONCURRENCY` 默认 1，可设 1 至 4。每个 Worker 独立计算并发。大作业遇到临时服务异常按退避时间重试，默认总尝试上限 3，预留最后一次人工重试。执行成功的步骤使用已存检查点。
- `MODEL_DAILY_CALLS` 默认 1000，按教学服务器本地日期、跨 Worker 计数，每次请求模型前占用一次。结构化结果重试也计次。达到上限时任务标记异常，额度恢复后人工重试。金额预算 `MODEL_DAILY_BUDGET` 默认 0 表示关闭。启用前填写 `INPUT_PRICE_PER_MILLION`、`OUTPUT_PRICE_PER_MILLION`。费用以返回用量估算，并发中的调用、不同模型定价和缺失用量会造成差异，请另在供应商平台设置费用上限。
- 执行器使用独立 MySQL 实例。生产模式强制临时库级账号。默认 `EXECUTOR_CONCURRENCY=6`，超量请求返回繁忙。每次执行预览行数据最多约 1 MiB，`STUDENT_DB_LIMIT_MB=256` 为基于 MySQL 表统计的写入前软限制，统计可能延迟，单条写入可能超出。数据库主机需另设磁盘限额与告警。Caddy 请求体上限为 18 MB，单份报告限制 15 MiB。
- 生产验证时使用专用测试班。核对有权限的教师能发布、移交、延期、复核和下载。核验学生重交后只按最新发布结果计分。用脱敏样本核算模型真值与费用，演练排队、限额和重试。切换流量前确认监控与恢复责任人。

## 备份与恢复

本机运行 `backend/.venv/Scripts/python.exe backend/backup.py`。要求 Python 3.11 及以上，PATH 中有 mysqldump。脚本从本地两个环境文件读取数据库连接，按库导出业务库及可见的持久学生库，将参考图打包并生成 SHA-256 清单。备份目录默认为 `%LOCALAPPDATA%/SQLHomework/backups`，可用 `SQLHW_BACKUP_DIR` 改到受限的加密存储。备份含学生和教师敏感信息，禁止存入网站目录。脚本不自动删除旧备份，请定期检查空间和保留期。容器部署需另行挂载或备份实际 uploads 卷，并让备份主机的环境文件指向生产库。

Windows 执行 `./deploy/enable-backup.ps1` 注册本地计划任务 `SQLHomework-MySQL-Daily`。每天 02:00 在当前用户已登录时运行，错过时间后在可用时补跑。通过 `Get-ScheduledTaskInfo -TaskName SQLHomework-MySQL-Daily` 检查结果。无人值守服务器应改为专用服务账户。首次部署和重要变更前手动运行一次，检查清单和任务返回码。备份不含密码配置文件，需单独保管密钥。

在 Windows 的项目根目录执行以下命令，可校验最新本机备份并在无网络监听的临时 MySQL 实例中试导入全部库。需要 PATH 中有 MySQL 8 服务端和客户端。仅对可信的自有备份执行。脚本校验上传归档 CRC、所有文件的 SHA-256 及恢复后的表数量。省略 `--drill` 时只验证文件。脚本不会覆盖现有实例。

```powershell
$backup = Get-ChildItem "$env:LOCALAPPDATA/SQLHomework/backups" -Directory | Sort-Object Name -Descending | Select-Object -First 1
.\backend\.venv\Scripts\python.exe .\backend\verify_backup.py $backup.FullName --drill
```

完整业务恢复演练使用独立的空 MySQL 实例。先用 SHA-256 清单校验所有文件，逐个新建与 SQL 文件同名的空库。用 mysql 客户端连接演练实例，确认端口、库名，再用 `SOURCE` 导入对应文件。在临时目录解压 uploads.zip，核对学生库数量、提交总数、已确认成绩与参考图。演练过程中停用外部模型和真实导出，不将备份覆盖到运行中的数据库。

## 安全轮换 MySQL 密码

1. 确认披露的凭据对应哪个 MySQL 账号及允许来源，查清所有使用它的项目。若是管理员账号，单独安排管理员轮换，轮换应用账号不会使管理员旧密码失效。
2. 先备份并验证有独立的管理员恢复途径。在密码管理器中为业务、执行器账号分别生成独立随机密码，至少 24 位。通过可信的本地 MySQL 管理工具更换密码，避免在聊天、命令参数、日志中记录。支持双密码的 MySQL 版本可短暂保留旧密码以滚动切换。
3. 逐一更新 `backend/.env` 的 `DATABASE_URL`、`backend/executor/.env` 的 `MYSQL_PASSWORD` 及生产密钥存储中的 `SQLHW_DATABASE_URL`。同步备份、监控和其他授权客户端，不把密钥写入前端。
4. 依次重启执行器、API、Worker 并验证健康检查、学生独立库、提交和备份。所有消费者切换成功后立即废弃旧密码，清理历史明文副本并检查异常登录。若怀疑已泄露，优先立即撤销旧密码。
