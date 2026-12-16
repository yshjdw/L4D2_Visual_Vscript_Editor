# 26.20 · AI 积木草稿与内置示例

## 长字符串

从「变量与数据」拖动「长字符串 / Long string」到变量值或参数槽。可以直接粘贴原文，无需手动添加引号。长行按编辑框宽度自动折行，按 Enter 才会写入换行符。已有多行文本和超过 80 个字符的结构化字符串也使用多行编辑框。

## 工程命名空间与按玩家状态

- 桌面预览、AI 预览、NUT、VPK 和命令行导出使用同一个工程标识。画布仍写 `MyScript.Start()`，导出后为 `::L4VP_<工程ID>.MyScript.Start()`。工具函数、事件表和自动生成的 Think 实体按工程区分。多个脚本通过同一工程内的 IncludeScript 共享表。
- 旧工程首次加载时从工程名与脚本 ID 派生标识，保存后固定。打开内置示例副本或将已保存工程另存到新路径时分配新标识。文件系统直接复制的工程仍共用标识，同时安装前应将副本在编辑器内另存为新工程。
- 游戏固定入口保持原名。外部脚本按名称访问工程符号、手写字符串中的代码、手动命名的实体和同路径的脚本文件需要单独核对。已有 VPK 需重新导出才会使用新规则。
- AI 按玩家维护状态时优先用以玩家句柄为键的 Table，使用 Time() 计算冷却截止时间，处理按键边沿、解除控制、控制者变化及新回合。

38 个编辑器包装积木共用目录与本地 RAG 的参数说明。指定分类查无结果时，精确匹配的包装积木会标注实际类别和调用方式。AI 优先复用符合需求的现成积木。

AI 可用「设置成员」积木读写当前脚本的 Table 和 ScriptScope。用 rawin 检查键，首次用 <- 写入，已有键可用 += 累加。画布显示索引表达式，例如 Mash.marks[player]。

上下文加载策略已移至「AI 设置 → 高级参数」。可选完整加载（Full context）、智能预取（Smart prefetch）或默认的按需加载（On demand）。保存后对下一次提问生效，重启后沿用，所有模型共用。对比报告仍按上述顺序使用 A、B、C。

## 快速上手

1. 运行 `start_windows.bat` 或 `py -3 app.py`。原有的手动搭建、示例和离线资料库可直接使用。
2. 从 **文件 → 打开内置示例** 选择一份可编辑副本。用回合开始输出日志、玩家受伤查找、Think 计数、IncludeScript 公共函数学习事件、判空、定时器与多文件加载。每个示例都给出触发方式和预期现象。注释跟随分区、语句和嵌套表达式保存到工程，并随脚本导出。
3. 要启用 AI，在 **设置 → AI 设置** 选择 DeepSeek、Kimi、OpenAI、Claude、Gemini 或自定义兼容连接。填写自己的 Key，选模型和思考强度。测试连接会发出最多两次短请求，可能收费。工具检测通过后点保存，才可搭积木。仅聊天的模型可以讲解。自定义服务使用 HTTPS，本机也可用 HTTP。
4. 从工具栏打开 **AI 助手**。在画布中点选积木，或用下拉框指定分区。选区只向模型提供选中内容和必要的引用。选择全局工程后，模型可读取整个当前工程并在草稿中新建脚本。扩大草稿范围后，下一条请求才发送扩大后的上下文。
5. 试试“在 round_start 中输出 READY，为回调写注释，并列出触发步骤”。原生积木优先。AI 只能在说明能力缺口后使用受限的单条原始语句，不能用它声明变量、绑定参数或创建新槽。**讲解运行逻辑** 和 **讲解 API** 只读。
6. 在草稿上方切换文件和改动位置，下方查看代码与静态检查。可看原稿、停止、补充要求、丢弃或整批应用。断线保留已验证的操作。可让 AI 删除选中分区，或在全局范围清理指定分区及其关联数据工作区。预览会列出已删除的分区，应用后可撤销。缩放和平移画布后，分区标题的右键菜单跟随点击位置。应用前保存或导出仍使用原工程。移动分区或手动编辑后，继续提问和应用时会自动合并可兼容的改动。遇到冲突时两份内容均保留，处理提示中的冲突后可直接重试。应用后可撤销最近一批 AI 改动，后续手动修改会阻止覆盖。进入游戏前请检查生成的代码。

## 设置和历史

- Key 保存在 Windows 凭据管理器。高级设置接受 `model_kwargs`、`extra_body`、`stream` 和受支持的 `top_k`。支持 `chat_template` 的自定义服务器可在 `extra_body` 指定。不同模式的提示词可单独编辑。模型请求会发送当前授权范围内的内容，请在发送前检查脚本、注释和模板中的敏感信息。
- 完成的问答以本机 SQLite 明文保存，位置为 `%LOCALAPPDATA%\L4Visual\ai-history.sqlite3`，不写入工程或导出脚本。请勿在对话中粘贴密钥。发送最近 3 轮的限长文本，更早最多 6 轮只带短摘录。更换范围、工程或选中对象后重开上下文。“历史”可跨重启查看最近 21 组对话，每组保留最近 50 轮，单轮问题及回复分别截取前 8192 和 16384 个字符。“清空历史”经确认后删除所有工程的本机历史并清空当前聊天。重启后不自动加载旧上下文。点击“历史”，选中一条记录再点“继续对话”，可恢复近期问答并在下一次发送时读取当前工程。原范围存在时继续原对话。切换到全局或旧范围失效时会先确认，跨工程或范围失效时另开对话。不会恢复旧工具调用或未应用的草稿。旧版本未保存的问答无法恢复。每次请求重新读取当前状态。侧栏不限制工具往返轮数，持续调用可能增加费用。点击停止可保留已验证的草稿。
- 上下文 A 使用完整数据及目录，B 精简结构并预取相关签名，C 按需查阅，较大的非当前脚本先发送结构摘要。暂以 C 开始试用。界面用量来自服务返回，缓存命中已计入输入，缺失量无法用于完整对比。

## 可重复对照

```powershell
py -3 -B -X utf8 tools/compare_ai_context.py
```

默认离线构建 4 类任务和 4 个变体的首轮请求，汇总请求体字节，不访问外部服务。若有意使用已验证模型做收费对照，可运行以下命令，输出目录必须是新目录。每轮重复有 24 个试验，每个试验最多 16 次请求。工具读取和静态检查可在首稿中进行，完成后不自动追加修复。

```powershell
py -3 -B -X utf8 tools/compare_ai_context.py --live --repeat 3 --output .\comparison-01
py -3 -B -X utf8 tools/compare_ai_context.py --report .\comparison-01\trials.jsonl
```

保留每条记录和草稿副本。静态通过只代表产生了包含积木且未发现阻塞错误的完整草稿。按同一地图、版本和模式验证任务目标，在记录中填写 `syntax_pass`、`game_pass` 和 `evidence`，保留触发步骤及控制台证据。未测项保留 null。按 A/B/C 分别汇总全部消耗除以成功次数，含失败试验。缺失总用量、结论不完整或没有成功样本时不计算该指标。

## English

Use **File → Open built-in example** for four editable offline projects. In **Settings → AI settings**, choose a provider and model, enter your key, test and save. Keys live in Windows Credential Manager. A successful tool probe unlocks building. Explanations are read-only. Pick a block or section in **AI assistant**, or authorize the current project. Review pending changes by script, validate, then apply or discard. Stop and network errors preserve complete operations. Follow-up requests and Apply retain manual layout and compatible edits. Conflicts keep both versions for retry. Undo restores the state just before Apply and protects later manual edits.

Run the offline command above to compare initial request bytes. The optional `--live` command uses the saved connection and incurs provider charges. Measure successful tasks separately from static validity. Game evidence requires the actual trigger and console log.


## 从 EMS 读取数值配置

AI 可以用原生调用积木 `FileToString` 读取固定的 EMS 相对文本路径，支持 .txt、.cfg 和 .ini。脚本在游戏运行时读取文件。编辑器本身不会读取服务器文件，也不会自动创建服务器目录。包含盘符、绝对路径、父目录或动态表达式的读取会被拒绝。用户要求创建或保存文件时，AI 可生成 StringToFile 积木。游戏运行时会自动创建 EMS 路径中缺失的父目录和文本文件，已有文件会被覆盖。首次生成默认配置时先用 FileToString 检查。动态执行及原始代码读取仍受限。

AI 工具、目录检索和本地 RAG 现在共用调用规则。修复按名称片段误拦、复合向量类型、可选参数和可变参数问题，开放全部 38 个工具积木。详见[目录调用排查](../reports/catalog-calls/README.md)。

例如，脚本用 `FileToString("my_mod/config.txt")` 读取配置时，应将文件放在运行脚本的游戏或服务器的 `left4dead2/ems/my_mod/config.txt` 下。配置文件和游戏脚本分开保存，打包 VPK 不会自动将配置写入 EMS。

每行一项，格式为 `key=value`，可用 #、; 或 // 添加注释。使用十进制，最多 9 位整数，键名区分大小写。重复键取最后一条格式有效的值。parse_config 只解析文本，config_number 按默认值类型读取，整数选项不接受小数部分，布尔选项使用 0 或 1。
