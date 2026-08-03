# 极鲸云登录约定

## 触发条件

是否需要登录完全由服务端决定。业务脚本先正常调用接口，仅在同时满足以下条件时启动登录：

- HTTP 状态码为 `401`；
- JSON 响应的 `data.error` 为 `AUTH_REQUIRED`。

`403` 表示账号已登录但缺少权限、服务或额度。遇到 `403` 时说明缺少的权限，不要重新发起登录。

登录要求响应：

```json
{
  "code": 40101,
  "msg": "需要登录后继续",
  "data": {
    "error": "AUTH_REQUIRED",
    "loginUrl": "https://openapi.geekbi.com/agent/auth/login?loginCode=...",
    "deviceCode": "仅供脚本保存，不向用户展示",
    "requiredScopes": ["temu.goods.read"],
    "expiresIn": 600,
    "pollInterval": 3
  }
}
```

## Skill 登录流程

`scripts/geekbi_auth.py` 统一处理登录状态，业务脚本不得自行实现另一套鉴权：

1. 原业务请求返回 `AUTH_REQUIRED` 后，辅助脚本以权限 `0600` 保存短期 `deviceCode`，并只输出可展示的 `loginUrl`。
2. 将地址输出为可点击的 Markdown 链接：`[登录极鲸云并继续查询](<loginUrl>)`。不要向用户展示 JSON、`deviceCode`、浏览器登录回调凭据或 Access Token。
3. 暂停业务查询，等待用户在浏览器中通过极鲸云统一登录完成验证。
4. 用户回复“已登录”“继续”或再次发起原查询时，直接再次运行原业务脚本。脚本会先交换访问令牌，再自动携带 Bearer Token 重试原请求。
5. 脚本返回 `authPending: true` 时，说明用户尚未完成网页登录并继续等待；不要创建新的并行登录事务。
6. 登录链接过期或请求失效时，脚本清除旧事务，重新调用业务接口取得新的登录链接。

商品搜索脚本需要登录时退出码为 `2`，stdout 示例：

```json
{
  "authRequired": true,
  "authPending": false,
  "message": "需要登录后继续",
  "loginUrl": "https://openapi.geekbi.com/agent/auth/login?loginCode=...",
  "expiresIn": 600
}
```

`authPending` 为 `true` 时仍展示同一个 `loginUrl`。该输出只用于指导对话，不是商品查询结果，不执行数据分析，也不追加其他提示。

## 公开接口

### 浏览器登录

```http
GET /agent/auth/login?loginCode=...
```

该页面进入极鲸云统一登录。登录成功后由极鲸云内置回调页显示“登录成功，请返回原对话”，用户无需复制任何内容。

### 交换 Token

该接口只由 `scripts/geekbi_auth.py` 调用：

```http
POST /api/v1/agent/auth/token
Content-Type: application/json

{"deviceCode":"..."}
```

待登录返回 HTTP `202` 和 `AUTHORIZATION_PENDING`；成功返回 `tokenType`、`accessToken`、`expiresIn` 和 `scope`；失效返回 HTTP `400` 或 `410`。

## 凭证约束

- 登录后的业务请求只使用 `token: Bearer <access_token>`。
- 不把 Access Token、`deviceCode` 或浏览器登录回调凭据放入 URL、命令行参数、回答正文、日志或错误信息。
- 不在 Skill 源码、Markdown、示例或 Git 仓库中保存账号、密码、密钥或 Token。
- 默认运行时凭证文件为 `~/.config/geekbi/agent-auth.json`，目录权限 `0700`、文件权限 `0600`；可通过 `GEEKBI_AUTH_FILE` 覆盖位置。
- 所有后续商品、店铺、关键词、类目和评论脚本都复用 `scripts/geekbi_auth.py`。
- `appKey`、`sign`、`timestamp` 属于旧版应用签名，不用于 Agent 用户登录。

## 权限范围

| 权限 | 用途 |
| --- | --- |
| `temu.goods.read` | Temu 商品查询与分析 |
| `temu.shops.read` | Temu 店铺查询与分析 |
| `temu.sites.read` | Temu 站点列表与站点解析 |
| `temu.keywords.read` | Temu 关键词查询与分析 |
| `temu.categories.read` | Temu 类目查询与分析 |
| `temu.reviews.read` | Temu 评论查询与分析 |

新增能力时复用本登录流程，只增加对应权限，不新增登录实现。
