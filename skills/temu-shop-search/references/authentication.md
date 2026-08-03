# 极鲸云登录约定

## 触发条件

店铺搜索需要登录。首次业务请求返回 HTTP `401`，且响应的 `data.error` 为 `AUTH_REQUIRED` 时，使用 `scripts/geekbi_auth.py` 启动统一登录流程。`403` 表示已登录但缺少权限、服务或额度，不要重复发起登录。

## 登录流程

1. 辅助脚本保存短期登录事务，只输出可以交给用户的登录地址，不展示设备码或访问令牌。
2. 向用户输出 `[登录极鲸云并继续查询](<loginUrl>)`，然后暂停业务查询。
3. 用户完成网页登录并回复“继续”后，原样重跑店铺搜索命令。
4. 脚本先交换访问令牌，再携带令牌自动重试原请求。
5. 脚本返回 `authPending: true` 时继续使用同一个登录地址等待，不创建并行登录事务。
6. 只有店铺业务请求成功后才能声称登录完成。

店铺搜索脚本需要登录时退出码为 `2`，stdout 包含：

```json
{
  "authRequired": true,
  "authPending": false,
  "message": "需要登录后继续",
  "loginUrl": "https://openapi.geekbi.com/agent/auth/login?loginCode=...",
  "expiresIn": 600
}
```

## 凭证约束

- 登录后的业务请求使用 `token: Bearer <access_token>`。
- 不在 URL、命令行、回答、日志或错误信息中展示访问令牌、设备码或登录回调凭据。
- 运行时凭证默认保存在 `~/.config/geekbi/agent-auth.json`，目录权限为 `0700`，文件权限为 `0600`。
- `appKey`、`sign`、`timestamp` 不用于本 Skill 的用户登录。
