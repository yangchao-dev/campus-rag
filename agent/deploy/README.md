# 上线部署

本目录只放「把 campus-agent 放到一台服务器上」需要的三样东西：Nginx 反代、systemd 托管、这份步骤说明。

先说结论：**只有一个服务进程**。不需要再起 CampusRAG（8000）或 Vue 前端（5173），
检索层是 `unified_app.py` 直接 import 的。

---

## 一、服务器准备

```bash
# Ubuntu 22.04 为例
sudo apt update && sudo apt install -y python3.10-venv nginx
sudo useradd -m -s /bin/bash campus

sudo mkdir -p /opt/campus-agent && sudo chown campus:campus /opt/campus-agent
```

把这两个目录拷上去（`data/` 里是成绩库与向量库，必需）：

```
campus-agent/
campus-rag/          # 只用到它的 app/ 检索代码与 data/ 向量库
```

`campus-agent` 通过 `sys.path.insert` 引 `../campus-rag/app`，所以两者必须保持同级。

```bash
sudo -u campus python3 -m venv /opt/campus-agent/.venv
sudo -u campus /opt/campus-agent/.venv/bin/pip install -r /opt/campus-agent/requirements.txt
```

> 没有 `requirements.txt` 就用原来那套 `~/.venv-campus-rag` 的依赖清单：
> fastapi / uvicorn / openai / python-dotenv / python-multipart /
> sentence-transformers / torch / rank-bm25 / jieba / pypdf / python-docx。

---

## 二、配置 `.env`

必改的几项：

| 键 | 生产值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 你的 key | 不要提交进 Git |
| `CAMPUS_SECRET` | 随机 32 字节 | **多机部署时必须一致**，否则 A 机签的令牌 B 机验不过 |
| `AGENT_HOST` | `127.0.0.1` | 只监听本机，公网入口交给 Nginx |
| `LOG_LEVEL` | `info` | 本机开发用 `warning` |
| `COOKIE_SECURE` | `auto` | 走 HTTPS 会自动加 Secure；不要在本机 http 下写 `true` |
| `TRUSTED_PROXIES` | `127.0.0.1` | 信任的代理 IP，多级代理用逗号分隔 |
| `CAMPUS_ADMIN_PASSWORD` | 强密码 | **首次启动才会用来建 admin**，之后改它不再生效，要改请用页面「修改密码」 |

生成密钥：

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

`.env` 权限收紧，里面是明文 key：

```bash
sudo chown campus:campus /opt/campus-agent/.env
sudo chmod 600 /opt/campus-agent/.env
```

---

## 三、托管服务

```bash
sudo cp deploy/campus-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now campus-agent
sudo systemctl status campus-agent
journalctl -u campus-agent -f        # 首次会看到加载 bge-m3，约 20~60 秒
```

健康的标志：

```bash
curl -s http://127.0.0.1:8030/api/health
# {"ok":true,"kb_ready":true,...}
```

---

## 四、Nginx + HTTPS

```bash
sudo cp deploy/nginx.conf /etc/nginx/conf.d/campus-agent.conf
sudo vim /etc/nginx/conf.d/campus-agent.conf     # 改域名
sudo certbot --nginx -d campus.example.edu.cn    # 自动签证书并改配置
sudo nginx -t && sudo systemctl reload nginx
```

两个容易漏的点，`nginx.conf` 里已写好注释：

1. `/api/ask_stream` 必须 `proxy_buffering off`，否则流式变成「转圈很久，然后一次性蹦出全文」；
2. `X-Forwarded-Proto $scheme` 必须传，后端靠它判断该不该给 Cookie 打 `Secure`。传错的表现是「登录成功，下一个请求又未登录」。

---

## 五、并发与进程数

会话历史已迁到 SQLite（`chat_turns` 表），多进程不会串号，理论上可以
`uvicorn --workers 4`。但**不建议**：

- 每个 worker 都会各加载一份 bge-m3（约 2GB 内存）和 reranker，4 个 worker 就是 8GB；
- 检索本身是 CPU 密集的，多进程只对「LLM 等待」这一段有用，收益远小于内存代价。

单 worker + `asyncio` 足够支撑几十人同时提问。真要扩，先加机器，再把
`session_store` 换成 Redis 做共享。

---

## 六、备份

真正不能丢的只有两样：

```bash
# 成绩/课表/账号/会话
sqlite3 data/campus.db ".backup 'backup-$(date +%F).db'"

# 向量库与原始文档
tar czf backup-kb-$(date +%F).tar.gz ../campus-rag/data
```

`data/.secret_key` 也要备份——丢了它，所有已登录用户（包括你自己）都得重新登录，
其余数据不受影响。
