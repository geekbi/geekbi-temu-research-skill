#!/usr/bin/env python3
"""调用极鲸云公开的 Temu AI 商品搜索接口。"""

import argparse
import json
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


DEFAULT_BASE_URL = "https://openapi.geekbi.com"
ENDPOINT = "/api/v1/temu/goods/ai-search"
DETAIL_PAGE_BASE_URL = "https://www.geekbi.com/data/goods/detail"
DEFAULT_REGION_ID = "211"
BASE_PARAMS = {
    "keyword",
    "regionId",
    "page",
    "size",
    "sort",
    "order",
    "hostingMode",
}
RANGE_PARAMS = {
    "sold",
    "daySold",
    "weekSold",
    "monthSold",
    "daySoldRate",
    "weekSoldRate",
    "monthSoldRate",
    "sales",
    "daySales",
    "weekSales",
    "monthSales",
    "daySalesRate",
    "weekSalesRate",
    "monthSalesRate",
    "quantity",
    "mallSold",
    "similarNum",
    "price",
    "supplyPrice",
    "goodsScore",
    "reviewNum",
    "onSaleTime",
    "mallOpenTime",
}


def is_allowed_param(key):
    if key in BASE_PARAMS:
        return True
    return any(key == f"{prefix}{suffix}" for prefix in RANGE_PARAMS for suffix in ("Min", "Max"))


def parse_params(raw_params):
    params = []
    for raw_param in raw_params:
        if "=" not in raw_param:
            raise ValueError(f"参数必须使用 key=value 格式: {raw_param}")
        key, value = raw_param.split("=", 1)
        if not key:
            raise ValueError(f"参数名不能为空: {raw_param}")
        if not is_allowed_param(key):
            raise ValueError(f"当前商品搜索 Skill 不支持参数: {key}")
        params.append((key, value))
    return params


def build_url(base_url, params):
    url = f"{base_url.rstrip('/')}{ENDPOINT}"
    query = urlencode(params)
    return f"{url}?{query}" if query else url


def request_json(url, timeout):
    request = Request(url, headers={"Accept": "application/json"})
    with urlopen(request, timeout=timeout) as response:
        return json.load(response)


def validate_response(payload):
    if not isinstance(payload, dict):
        raise ValueError("接口响应必须是 JSON 对象")
    if payload.get("code") != 0:
        raise ValueError(f"接口返回失败: {payload.get('msg', payload)}")
    if not isinstance(payload.get("data"), dict):
        raise ValueError("成功响应缺少 data 对象")
    if "notice" in payload and not isinstance(payload["notice"], str):
        raise ValueError("notice 必须是字符串")


def get_last_param(params, key, default=None):
    for param_key, value in reversed(params):
        if param_key == key:
            return value
    return default


def add_detail_urls(payload, params):
    """为商品结果补充 GeekBI 详情页链接，不修改 OpenAPI 服务端数据。"""
    region_id = get_last_param(params, "regionId", DEFAULT_REGION_ID) or DEFAULT_REGION_ID
    items = payload.get("data", {}).get("list")
    if not isinstance(items, list):
        return

    for item in items:
        if not isinstance(item, dict):
            continue
        goods_id = item.get("goodsId")
        if goods_id is None or str(goods_id).strip() == "":
            continue
        query = urlencode({"goodsId": str(goods_id), "region": str(region_id)})
        item["detailUrl"] = f"{DETAIL_PAGE_BASE_URL}?{query}"


def main():
    parser = argparse.ArgumentParser(description="查询 Temu 商品并输出 JSON")
    parser.add_argument(
        "--base-url",
        default=DEFAULT_BASE_URL,
        help=f"OpenAPI 基础地址，默认 {DEFAULT_BASE_URL}",
    )
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        help="查询参数，格式为 key=value；列表字段可重复传入",
    )
    parser.add_argument("--timeout", type=float, default=30, help="请求超时秒数")
    args = parser.parse_args()

    try:
        params = parse_params(args.param)
        payload = request_json(build_url(args.base_url, params), args.timeout)
        validate_response(payload)
        add_detail_urls(payload, params)
    except (ValueError, HTTPError, URLError, TimeoutError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
