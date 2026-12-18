# 26.23 · 数据类型转换 / Type conversion

## 中文

在积木库展开“数据类型转换”，或直接搜索方法名。七个积木都可单独拖入语句区生成结果变量，也可嵌到其他积木的参数槽。

- **转整数** — `.tointeger()` 将小数向零截断，如 -3.8 得到 -3。
- **按进制转整数** — 对字符串调用 `.tointeger(base)`，下拉选择 2、8、10 或 16 进制。例如将 "FF" 按十六进制解析为 255。
- **转浮点数** — `.tofloat()` 可将 "3.5" 转为浮点数。
- **字符码转字符** — `.tochar()` 可将 65 转为 "A"。
- **转字符串** — 原有 `.tostring()` 移至新分类，旧工程仍可直接打开。
- **转布尔值** — 使用双重逻辑非 `!!`。字符串 "false" 和 "0" 都为真。
- **查询类型** — `typeof` 返回类型名称，不改变原值。

AI 工具目录和本地检索已同步。编辑器会检查常见的无效字面量和进制参数。运行时读取的值仍需检查类型和内容。

## English

Open **Type conversion** in the block library or search by method name. All seven blocks work as standalone statements with draggable results and as nested expressions.

- Convert to integer with `.tointeger()`, truncating toward zero.
- Parse integer text with `.tointeger(base)`. Pick binary, octal, decimal or hexadecimal from the dropdown.
- Convert to float with `.tofloat()` or convert a character code to a string with `.tochar()`.
- The existing `.tostring()` block has moved here. Existing projects retain their blocks.
- Convert by truthiness with `!!` or inspect a type name with `typeof`. The strings "false" and "0" are both truthy.

The AI catalog and local retrieval include these operations. The editor checks common invalid literals and radix choices. Validate dynamic input at runtime.
