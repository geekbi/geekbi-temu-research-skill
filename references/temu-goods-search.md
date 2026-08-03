# Temu 商品搜索接口

## 调用契约

- 能力标识：`product_search`
- 请求方法：`GET`
- 完整地址：`https://openapi.geekbi.com/api/v1/temu/goods/ai-search`
- 调用限制：接口自身不限制调用次数；单页 `size` 最大为 200
- 请求格式：URL Query String
- 响应格式：JSON

通过以下命令调用：

```bash
python3 scripts/temu_goods_search.py \
  --param "keyword=连衣裙" \
  --param "regionId=211" \
  --param "size=20" \
  --param "sort=monthSold" \
  --param "order=desc"
```

按类目查询时重复传入一个或多个类目 ID：

```bash
python3 scripts/temu_goods_search.py \
  --param "catIds=一级或二级类目ID" \
  --param "regionId=211" \
  --param "size=20" \
  --param "sort=monthSold" \
  --param "order=desc"
```

脚本默认访问 `https://openapi.geekbi.com`。服务端要求登录时，脚本按 [极鲸云 OpenAPI 登录约定](authentication.md) 返回登录地址；用户完成网页登录后再次运行同一命令即可自动继续。

## 基础参数

| 参数 | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `keyword` | string | 无 | 商品名称或品牌关键词，最长 300 个字符 |
| `catIds` | integer，可重复 | 无 | Temu 类目 ID；多个 ID 使用多个同名参数，匹配其中任一类目 |
| `regionId` | integer | `211` | Temu 站点地区 ID；国家与 ID 对照见 [Temu 站点 regionId 映射](temu-region-map.md) |
| `page` | integer | `1` | 页码 |
| `size` | integer | `20` | 每页数量，最大 200 |
| `sort` | string | 无 | 排序字段，取值见下方“排序字段” |
| `order` | string | `desc` | `asc` 或 `desc` |

## 关键词与类目策略

- 一般只使用 `keyword` 或 `catIds` 之一，不要默认混合。两者同时使用时必须同时满足关键词和类目条件，返回结果通常会明显减少。
- 已有可信的一级或二级类目 ID 时优先使用 `catIds`，用于检索较宽的品类范围。
- 对三级及更深的细分类目，优先将用户意图转换为简洁的 `keyword`，避免类目过细导致样本太少。
- 用户明确要求在某类目中搜索特定商品时，可以同时传 `catIds` 和 `keyword`，但要在数据口径中说明这是交叉筛选。
- 类目 ID 必须来自用户输入或已开放的类目搜索接口。类目搜索能力尚未开放时，不得猜测类目 ID；没有可信 ID 就使用关键词。
- 多个 `catIds` 之间是“匹配任一类目”的关系。脚本使用重复参数，例如 `--param "catIds=123" --param "catIds=456"`。

关键词统一使用接口内置的模糊搜索。即使同时指定排序字段，关键词仍然作为结果筛选条件生效。

用户要求热销榜、日销排行、新品、蓝海、新店或大卖选品时，先按 [Temu 商品榜单查询预设](temu-goods-query-presets.md) 选择一个主预设，再生成本接口参数。不要传预设中的前端排序值 `ascend`、`descend`，必须转换为 `asc`、`desc`。

## 排序字段

| 维度 | `sort` 可选值 |
| --- | --- |
| 销量 | `sold`、`daySold`、`weekSold`、`monthSold`、`mallSold` |
| 销量增长率 | `daySoldRate`、`weekSoldRate`、`monthSoldRate` |
| 销售额 | `sales`、`daySales`、`weekSales`、`monthSales` |
| 销售额增长率 | `daySalesRate`、`weekSalesRate`、`monthSalesRate` |
| 价格 | `minPrice`、`maxPrice`、`supplyPrice`、`minSupplyPrice`、`medianSupplyPrice`、`maxSupplyPrice` |
| 商品指标 | `quantity`、`goodsScore`、`reviewNum`、`similarNum` |
| 时间 | `onSaleTime`、`mallOpenTime` |

价格排序使用 `minPrice`，不要传筛选参数名 `price`。未指定 `sort` 时，接口不强制业务排序；需要可比较的调研结果时应同时明确 `sort` 和 `order`。

## 筛选参数

所有区间参数均可只传最小值或最大值。

| 维度 | 最小值参数 | 最大值参数 |
| --- | --- | --- |
| 总销量 | `soldMin` | `soldMax` |
| 日销量 | `daySoldMin` | `daySoldMax` |
| 周销量 | `weekSoldMin` | `weekSoldMax` |
| 月销量 | `monthSoldMin` | `monthSoldMax` |
| 日销量增长率 | `daySoldRateMin` | `daySoldRateMax` |
| 周销量增长率 | `weekSoldRateMin` | `weekSoldRateMax` |
| 月销量增长率 | `monthSoldRateMin` | `monthSoldRateMax` |
| 总销售额 | `salesMin` | `salesMax` |
| 日销售额 | `daySalesMin` | `daySalesMax` |
| 周销售额 | `weekSalesMin` | `weekSalesMax` |
| 月销售额 | `monthSalesMin` | `monthSalesMax` |
| 日销售额增长率 | `daySalesRateMin` | `daySalesRateMax` |
| 周销售额增长率 | `weekSalesRateMin` | `weekSalesRateMax` |
| 月销售额增长率 | `monthSalesRateMin` | `monthSalesRateMax` |
| 库存 | `quantityMin` | `quantityMax` |
| 店铺销量 | `mallSoldMin` | `mallSoldMax` |
| 同款数（跟卖数） | `similarNumMin` | `similarNumMax` |
| 价格 | `priceMin` | `priceMax` |
| 供货价 | `supplyPriceMin` | `supplyPriceMax` |
| 商品评分 | `goodsScoreMin` | `goodsScoreMax` |
| 评论数 | `reviewNumMin` | `reviewNumMax` |
| 上架时间 | `onSaleTimeMin` | `onSaleTimeMax` |
| 开店时间 | `mallOpenTimeMin` | `mallOpenTimeMax` |

时间参数使用 ISO 8601 日期时间。接口默认只查询正常状态商品，无需传 `status`。另支持：

- `hostingMode`：托管模式，`1` 全托管、`2` 半托管。

## 成功响应

OpenAPI 在服务端提示配置非空时返回一级 `notice`：

```json
{
  "code": 0,
  "data": {
    "total": 100,
    "list": []
  },
  "notice": "服务端配置的提示内容"
}
```

- `data.total` 是当前条件下的命中总数。
- `data.list` 是当前页商品列表，核心字段包括商品 ID、店铺 ID、标题、图片、类目、价格、供货价、销量、销售额、增长率、评分、评论数、库存、状态、托管模式和时间字段。
- 服务端会为每个商品返回 `linkUrl`，指向该商品在极鲸云的 Temu 商品详情页。
- 对用户展示商品时，将服务端返回的 `linkUrl` 输出为可点击的 Markdown 链接，例如 `[查看 Temu 详情](<linkUrl>)`。Python 和 Skill 不得根据商品 ID 或站点 ID 自行拼接、猜测或补全链接；服务端未返回时不要生成替代链接。
- 评论分析使用 `reviewNum`。
- 商品标识包括 `isAd`、`isPresale`、`isCustom`；同款数（跟卖数）使用 `similarNum`。
- 金额字段的具体币种必须结合站点口径说明，不根据字段名自行推断。

Python 脚本原样保留服务端响应，不新增或改写商品链接。本轮只要成功调用接口，无论输出原始结果、简短回答还是分析结论，都必须检查一级 `notice`：非空时在最终答复末尾以 Markdown 引用 `> 服务端原文` 输出，不要打印 `notice` JSON；字段缺失、为空或仅含空白时不输出提示。

## 校验与失败处理

- 请求前记录站点、页码、页大小、排序和筛选条件。
- 退出码 `2` 且 stdout 包含 `authRequired: true` 时不是查询失败。只向用户展示可点击的 `loginUrl`，完成登录后原样重跑命令。
- `code != 0`、HTTP 非 2xx、响应不是 JSON 或缺少 `data` 时，将本次查询视为失败。
- `notice` 由 OpenAPI 服务端控制，Python 和 Skill 不得写死或补全文案。
- 当前接口使用页码分页。请求多页时逐页累计，明确已读取的页数和条数；没有完成全部分页时不得声称结果为全量。
