# Temu 站点 `regionId` 映射

本表是当前服务端站点配置快照（2026-08-03）。商品搜索前根据用户指定的国家或地区选择 `regionId`。

- 用户未指定站点时，使用默认值 `211`（美国），并在数据口径中说明。
- 用户已明确国家或地区时，按中文名或英文名精确匹配；不要根据语言或币种猜测。
- 不要使用“全部”占位项；`211` 表示美国。
- 当前配置中 `97` 同时对应冰岛和以色列。使用该值时必须说明源映射存在歧义，不得把查询结果断言为其中某一个单一站点。
- 用户指定的国家或地区不在表中时，不要编造 `regionId`；请用户改选已支持站点。

| `regionId` | 中文站点 | 英文站点 | 币种 |
| ---: | --- | --- | --- |
| `3` | 阿尔巴尼亚 | Albania | `ALL` |
| `4` | 阿尔及利亚 | Algeria | `EUR` |
| `5` | 安道尔 | Andorra | `EUR` |
| `9` | 阿根廷 | Argentina | `ARS` |
| `10` | 亚美尼亚 | Armenia | `AMD` |
| `12` | 澳大利亚 | Australia | `AUD` |
| `13` | 奥地利 | Austria | `EUR` |
| `14` | 阿塞拜疆 | Azerbaijan | `AZN` |
| `15` | 巴哈马 | Bahamas | `BSD` |
| `16` | 巴林 | Bahrain | `BHD` |
| `20` | 比利时 | Belgium | `EUR` |
| `26` | 波斯尼亚和黑塞哥维那 | Bosnia and Herzegovina | `BAM` |
| `29` | 巴西 | Brazil | `BRL` |
| `31` | 文莱达鲁萨兰国 | Brunei | `BND` |
| `32` | 保加利亚 | Bulgaria | `EUR` |
| `35` | 柬埔寨 | Cambodia | `USD` |
| `37` | 加拿大 | Canada | `CAD` |
| `42` | 智利 | Chile | `CLP` |
| `45` | 哥伦比亚 | Colombia | `COP` |
| `49` | 哥斯达黎加 | Costa Rica | `CRC` |
| `50` | 克罗地亚 | Croatia | `EUR` |
| `52` | 塞浦路斯 | Cyprus | `EUR` |
| `53` | 捷克共和国 | Czech Republic | `CZK` |
| `54` | 丹麦 | Denmark | `DKK` |
| `57` | 多米尼加共和国 | Dominican Republic | `DOP` |
| `59` | 厄瓜多尔 | Ecuador | `USD` |
| `60` | 埃及 | Egypt | `EGP` |
| `61` | 萨尔瓦多 | El Salvador | `USD` |
| `64` | 爱沙尼亚 | Estonia | `EUR` |
| `68` | 芬兰 | Finland | `EUR` |
| `69` | 法国 | France | `EUR` |
| `75` | 格鲁吉亚 | Georgia | `GEL` |
| `76` | 德国 | Germany | `EUR` |
| `77` | 加纳 | Ghana | `GHS` |
| `79` | 希腊 | Greece | `EUR` |
| `83` | 关岛 | Guam | `USD` |
| `84` | 危地马拉 | Guatemala | `GTQ` |
| `89` | 洪都拉斯 | Honduras | `HNL` |
| `90` | 匈牙利 | Hungary | `HUF` |
| `96` | 爱尔兰 | Ireland | `EUR` |
| `97` | 冰岛 | Iceland | `ISK` |
| `97` | 以色列 | Israel | `ILS` |
| `98` | 意大利 | Italy | `EUR` |
| `99` | 牙买加 | Jamaica | `JMD` |
| `100` | 日本 | Japan | `JPY` |
| `101` | 约旦 | Jordan | `JOD` |
| `102` | 哈萨克斯坦 | Kazakhstan | `KZT` |
| `103` | 肯尼亚 | Kenya | `KES` |
| `105` | 科威特 | Kuwait | `KWD` |
| `106` | 吉尔吉斯斯坦 | Kyrgyzstan | `KGS` |
| `108` | 拉脱维亚 | Latvia | `EUR` |
| `109` | 黎巴嫩 | Lebanon | `LBP` |
| `112` | 列支敦士登 | Liechtenstein | `CHF` |
| `113` | 立陶宛 | Lithuania | `EUR` |
| `114` | 卢森堡 | Luxembourg | `EUR` |
| `116` | 北马其顿 | North Macedonia | `MKD` |
| `119` | 马来西亚 | Malaysia | `MYR` |
| `120` | 马尔代夫 | Maldives | `USD` |
| `122` | 马耳他 | Malta | `EUR` |
| `126` | 毛里求斯 | Mauritius | `MUR` |
| `128` | 墨西哥 | Mexico | `MXN` |
| `130` | 摩尔多瓦 | Moldova | `MDL` |
| `131` | 摩纳哥 | Monaco | `EUR` |
| `132` | 蒙古 | Mongolia | `MNT` |
| `134` | 黑山 | Montenegro | `EUR` |
| `135` | 摩洛哥 | Morocco | `MAD` |
| `141` | 荷兰 | Netherlands | `EUR` |
| `144` | 新西兰 | New Zealand | `NZD` |
| `147` | 尼日利亚 | Nigeria | `NGN` |
| `151` | 挪威 | Norway | `NOK` |
| `152` | 阿曼 | Oman | `OMR` |
| `153` | 巴基斯坦 | Pakistan | `PKR` |
| `156` | 巴拿马 | Panama | `USD` |
| `158` | 巴拉圭 | Paraguay | `PYG` |
| `159` | 秘鲁 | Peru | `PEN` |
| `160` | 菲律宾 | Philippines | `PHP` |
| `162` | 波兰 | Poland | `PLN` |
| `163` | 葡萄牙 | Portugal | `EUR` |
| `164` | 波多黎各 | Puerto Rico | `USD` |
| `165` | 卡塔尔 | Qatar | `QAR` |
| `167` | 罗马尼亚 | Romania | `RON` |
| `174` | 沙特阿拉伯 | Saudi Arabia | `SAR` |
| `175` | 塞尔维亚 | Serbia | `RSD` |
| `179` | 新加坡 | Singapore | `SGD` |
| `180` | 斯洛伐克 | Slovakia | `EUR` |
| `181` | 斯洛文尼亚 | Slovenia | `EUR` |
| `184` | 南非 | South Africa | `ZAR` |
| `185` | 韩国 | South Korea | `KRW` |
| `186` | 西班牙 | Spain | `EUR` |
| `187` | 斯里兰卡 | Sri Lanka | `LKR` |
| `191` | 瑞典 | Sweden | `SEK` |
| `192` | 瑞士 | Switzerland | `CHF` |
| `194` | 中国台湾 | Taiwan | `TWD` |
| `197` | 泰国 | Thailand | `THB` |
| `201` | 特立尼达和多巴哥 | Trinidad and Tobago | `TTD` |
| `203` | 土耳其 | Turkey | `TRY` |
| `208` | 乌克兰 | Ukraine | `UAH` |
| `209` | 阿拉伯联合酋长国 | United Arab Emirates | `AED` |
| `210` | 英国 | United Kingdom | `GBP` |
| `211` | 美国 | United States | `USD` |
| `212` | 乌拉圭 | Uruguay | `UYU` |
| `213` | 乌兹别克斯坦 | Uzbekistan | `UZS` |
| `217` | 越南 | Vietnam | `VND` |
| `219` | 美属维尔京群岛 | U.S. Virgin Islands | `USD` |
| `224` | 赞比亚 | Zambia | `ZMW` |
| `235` | 科索沃 | Kosovo | `EUR` |
| `236` | 北马里亚纳群岛 | Northern Mariana Islands | `USD` |
