# AI 目录调用排查

范围为编辑器随附的本地目录快照，包含游戏 API、Squirrel 内置函数和脚本辅助函数。按所属对象和名称去重，共 632 项。逐项证据见[修改前](before.csv)和[修改后](after.csv)。

## 结果

- 原有 536 项可生成调用，其中 24 项的返回类型与目录不一致。96 项被拒绝，其中 84 项命中旧名称规则，7 项涉及函数引用，5 项涉及共用同一目录分组的 Vector2D 和 Vector4D。
- 修改后 591 项可直接搭建，14 项需要符合参数约束，9 项调用对象待核对。上述 614 项都通过了示例积木插入、导出和返回类型比对。将这些调用放进测试函数后，Squirrel 编译器的 `-c` 语法检查通过。校验时没有执行调用。
- 共新增 78 项，其中 64 项直接可用，13 项有参数条件，1 项归属待核对。新增项中有 32 项只有签名。尤其是调试函数，签名可能缺少参数，使用前需核实当前游戏版本。
- 24 项返回类型差异已对齐，包括 `Vector.Cross` 从 float 改为 Vector、`GetContext` 从 unknown 改为 variable，以及 22 项原先统称为 hscript 的返回值。特殊的 `GetEntityHandle` 返回不透明的 EHANDLE，不能当成普通脚本句柄。
- 38 个工具积木全部可插入，原有 5 个。302 个事件、1,682 项直接声明的网络属性分别通过事件创建、读取和设置积木的生成检查。设置积木可生成不代表游戏允许写入。未逐个验证继承组合。
- 632 个完整接口名均通过目录查询及本地 RAG 召回测试。RAG 按实际调用路径提示 AI，资料分级独立于工具权限。中文别名覆盖读写配置、实体输入、输出查询等常见需求。

## 新开放的接口

按目录所属对象列出。括号中的“受控”表示参数有限制，“待核对”表示不得直接推断所属对象。

- **CBaseEntity**　`ConnectOutput`（受控）、`DisconnectOutput`（受控）
- **CCallChainer**　`PostScriptExecute`
- **CDirector**　`IsPlayingOnConsole`
- **CEnvEntityMaker**　`SpawnEntity`、`SpawnEntityAtEntityOrigin`、`SpawnEntityAtLocation`、`SpawnEntityAtNamedEntityOrigin`
- **CScriptEntityOutputs**　`AddOutput`（受控）、`GetOutputTable`、`HasOutput`、`RemoveOutput`
- **CSimpleCallChainer**　`PostScriptExecute`
- **Convars**　`GetClientConvarValue`
- **Globals · 其他**　`AddThinkToEnt`（受控）、`AddToScriptHelp`、`ConnectOutputs`、`DoEntFire`（受控）、`EntFire`（受控）、`PrecacheEntityFromTable`、`RegisterScriptGameEventListener`（受控）、`SetFakeClientConVarValue`、`SpawnEntityFromTable`、`SpawnEntityGroupFromTable`、`StageInfo_Execute`、`StringToFile`（受控）、`__DumpScope`、`getconsttable`、`getroottable`、`getstackinfos`
- **Globals · 调试**　`BeginScriptDebug`、`EndScriptDebug`、`ScriptDebugAddTextFilter`、`ScriptDebugAddTrace`、`ScriptDebugAddWatch`、`ScriptDebugAddWatchPattern`、`ScriptDebugAddWatches`、`ScriptDebugClearTraces`、`ScriptDebugClearWatches`、`ScriptDebugDefaultWatchColor`、`ScriptDebugDraw`、`ScriptDebugDrawWatches`、`ScriptDebugDumpKeys`、`ScriptDebugIterateKeys`、`ScriptDebugIterateKeysRecursive`、`ScriptDebugRemoveTextFilter`、`ScriptDebugRemoveTrace`、`ScriptDebugRemoveWatch`、`ScriptDebugRemoveWatchPattern`、`ScriptDebugRemoveWatches`、`ScriptDebugText`、`ScriptDebugTextDraw`、`ScriptDebugTextPrint`、`ScriptDebugTextTrace`、`ScriptDebugTraceAll`、`ScriptDebugWatches`
- **Globals · 更新回调**　`ScriptedMode_AddSlowPoll`（受控）、`ScriptedMode_AddUpdate`（受控）、`ScriptedMode_CallNextUpdate`（受控）、`ScriptedMode_RemoveSlowPoll`（受控）、`ScriptedMode_RemoveUpdate`（受控）
- **Globals · 响应规则**　`rr_AddDecisionRule`、`rr_ApplyContext`、`rr_CharacterSpeak`、`rr_CommitAIResponse`、`rr_EmitSound`、`rr_GetResponseTargets`、`rr_PlaySoundFile`、`rr_ProcessCriterion`、`rr_ProcessResponse`、`rr_ProcessRules`、`rr_QueryBestResponse`
- **Quaternion**　`CheckOrSetMapCallback`（待核对）
- **Vector2D, Vector4D**　`Dot`、`Length`、`LengthSqr`、`Norm`、`ToKVString`

## 参数与替代路径

- `FileToString` 读取固定 EMS 相对路径。仅在明确要求保存时生成 `StringToFile`，必须指定子目录，例如 `mod/config.txt`。仅支持 txt、cfg、ini。运行时可能覆盖文件。
- `EntFire`、`DoEntFire` 和 `AddOutput` 的输入名必须是固定常规操作，可在目录结果的 `ai_access.allowed_inputs` 查看完整列表，匹配时忽略大小写。
- `ConnectOutput`、`DisconnectOutput`、`AddThinkToEnt` 使用工程中存在的回调名字符串。五个 ScriptedMode 更新接口使用可见的无参函数标识符。注册监听时只接受目录内的事件名。
- `IncludeScript` 和 `DoIncludeScript` 使用工程内的 `include_script` 工具。`__CollectGameEventCallbacks` 由事件分区自动生成。这些替代路径只覆盖编辑器支持的加载和注册场景。

## 保留限制的 15 项

- **影响全局回调**　`ClearGameEventCallbacks`、`__CollectEventCallbacks`、`__RunEventCallbacks`
- **虚拟机控制或全局环境替换**　`ScriptDebugHook`、`__ReplaceClosures`、`callee`、`newthread`、`resurrectunreachable`、`setconsttable`、`seterrorhandler`、`setroottable`、`suspend`
- **动态执行或控制台命令**　`SendToConsole`、`SendToServerConsole`、`compilestring`

## 需要核对所属对象的 9 项

`CheckOrSetMapCallback`、`DeepPrintTable`、`DuplicateTable`、`InjectTable`、`SpawnStartBox`、`TeleportPlayersToStartPoints`、`Ticker_AddToHud`、`Ticker_NewStr`、`TimeToDisplayString`。本地快照将这些函数归入 Quaternion，生成测试只用了占位对象，不能据此推荐四元数调用。

## 复查

在项目根目录执行以下命令。第一条重新生成修改后清单，第二条验证检索、积木、导出及拒绝条件。

```powershell
py -3 -B -X utf8 tools/audit_catalog_calls.py reports/catalog-calls/after.csv
py -3 -B -X utf8 -m unittest discover -s tests -p test_ai_catalog_access.py
```

每个条目采用一组样例参数。结果只说明本地工具能否生成相应语句，不代表所有参数组合、游戏模式或服务器环境均已验证，也没有测量外部模型首稿通过率。
