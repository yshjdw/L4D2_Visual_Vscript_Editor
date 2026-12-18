# 26.22 · 移动与删除积木堆 / Move and delete block stacks

## 中文

- AI 脚本构建新增 `move_blocks` 和 `delete_blocks`。可以操作单块或一组语句积木。移动时保留积木 ID、注释、嵌套表达式和内部各分支，删除父积木时也会删除内部积木。
- 例如，可以要求 AI “把玩家有效性判断和里面的所有积木移到函数开头，再删除末尾两条调试输出”。先在草稿中检查变动，应用后可撤销。
- 移动目标可以是分区或指定分支。按传入顺序放置，位置从 0 开始，按移出后的列表计算。省略位置时追加到末尾。跨选区操作需先扩大范围。
- 无效批次整体回滚。草稿会检查失效的引用，合并时遇到冲突会保留手动编辑。
- “文本与计时”新增原生 `(value).tostring()` 转换积木，支持嵌套表达式、拖出结果变量和 AI 检索。

## English

- AI script building now supports `move_blocks` and `delete_blocks` for one or more statements. Moving a stack preserves IDs, comments, nested expressions and branches. Deleting a parent removes its contents.
- Ask the assistant to move a guard to the top of a function or remove several debug calls. Review the draft before applying it. Applied changes can be undone.
- Supply ordered root IDs and a destination section or branch. The zero-based index counts remaining statements after removal. Omit it to append. Expand the selection before editing outside it.
- Invalid batches roll back together. Draft checks flag broken references and merge conflicts protect manual edits.
- Text and timing now includes native `(value).tostring()` with inline expressions, draggable results and AI lookup.
