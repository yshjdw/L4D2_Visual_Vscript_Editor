"""Bilingual editor guidance, deliberately separate from quoted source descriptions."""
NOTES = {
    'Globals.StringToFile': (
        '游戏运行时自动创建缺失的文件和父目录。已有同名文件会被覆盖，不会追加。路径相对 left4dead2/ems/，例如 mod/config.txt。只需首次创建时先用 FileToString 检查，保留已有配置。返回 void。',
        'Creates missing folders and files under left4dead2/ems/ at runtime, e.g. mod/config.txt. Overwrites existing content. For first-run defaults, check FileToString before writing. Returns void.'),
    'player_death': (
        '死亡玩家用 userid，非玩家实体用 entityid。玩家来源用 attacker，非玩家来源检查 attackerentid。先检查字段、再解析句柄，世界来源可能没有有效玩家。',
        'Resolve a dead player by userid, other entities by entityid. Check attacker for a player and attackerentid for other sources. World events may have no valid player.'),
    'player_incapacitated': (
        'userid 是倒地者。倒地与死亡是两个事件，不能假定 player_hurt 一定先触发。',
        'userid identifies the incapacitated player. This is separate from death. Do not require a preceding player_hurt.'),
    'player_team': (
        'team 和 oldteam 是队伍编号。检查 disconnect，离开服务器的玩家句柄可能已失效。',
        'team and oldteam are team numbers. Check disconnect before relying on a player handle.'),
    'player_disconnect': (
        'userid、networkid 和 xuid 是不同标识。优先按已保存的对应标识清理状态，不能假定仍能获取玩家实体。',
        'userid, networkid and xuid are distinct. Clean up by the stored identifier because the player handle may already be invalid.'),
    'player_bot_replace': (
        '机器人接管真人。player 是离开的真人用户 ID，bot 是接管者的用户 ID。',
        'A bot takes over from a human. player is the outgoing human user ID and bot is the incoming bot user ID.'),
    'bot_player_replace': (
        '真人接管机器人。bot 是被替换的机器人用户 ID，player 是接管者的用户 ID。',
        'A human takes over from a bot. bot is the outgoing bot user ID and player is the incoming human user ID.'),
    'heal_success': (
        'userid 是治疗者，subject 是接受治疗者，health_restored 是恢复量。自疗时两者可能相同。',
        'userid is the healer, subject the recipient, health_restored the amount restored. The two players can coincide.'),
    'revive_success': (
        'userid 是施救者，subject 是被扶起者。用 ledge_hang 区分挂边救援，先检查字段是否存在。',
        'userid is the rescuer and subject the rescued player. Check for ledge_hang before distinguishing a ledge rescue.'),
    'player_use': (
        '用 GetPlayerFromUserID(env.userid) 取使用者，用 EntIndexToHScript(env.targetid) 取目标。两者都要判空。',
        'Use GetPlayerFromUserID(env.userid) for the user and EntIndexToHScript(env.targetid) for the target. Check both for null.'),
    'round_start': (
        '按回合重置状态。等待具体玩家可用时使用玩家事件并判空，避免每回合重复注册同一个回调。',
        'Reset per-round state here. Use player events for player readiness. Avoid registering the same callback every round.'),
    'round_end': (
        'winner 和 reason 需结合模式核对，不能直接把 winner 当玩家用户 ID。',
        'Interpret winner and reason in the current mode. Do not assume winner is a player user ID.'),
    'Globals.TraceLine': (
        '传入包含 start、end 的表。返回 bool，结果写回原表。调用成功后再检查 hit 和可选字段 enthit，切勿把布尔返回值当成表。',
        'Pass a table with start and end. TraceLine returns bool and fills that same table. Check hit and optional enthit on the table after success.'),
    'Globals.GetInvTable': (
        '传入玩家和一个表，物品写回该表。读取槽位前先检查键是否存在。',
        'Pass a player and a table. Inventory entries are written into that table. Check slot keys before access.'),
    'Globals.GetPlayerFromUserID': (
        '输入用户 ID，返回玩家句柄或 null。实体索引应使用 EntIndexToHScript。',
        'Takes a user ID and returns a player handle or null. Use EntIndexToHScript for entity indices.'),
    'Globals.EntIndexToHScript': (
        '输入实体索引。返回的实体未必是玩家，调用玩家方法前检查有效性和 IsPlayer()。',
        'Takes an entity index. Check validity and IsPlayer() before calling player methods.'),
    'Globals.AddThinkToEnt': (
        '传入实体和脚本作用域中的函数名字符串。用可视化 Think 分区管理回调及返回间隔。',
        'Pass an entity and a function name string in its script scope. Use a Think section to manage the callback and its interval.'),
    'Globals.IncludeScript': (
        '原生 scope = null 使用当前作用域。编辑器默认显式传 getroottable()。项目内依赖用脚本引用工具连接。',
        'Native scope = null uses the current scope. Editor blocks default to getroottable(). Use include_script for project dependencies.'),
    'Globals.__CollectGameEventCallbacks': (
        '在回调都定义完后注册所属表。事件分区已自动生成注册语句，避免手动重复注册。',
        'Register the table after defining callbacks. The event section already generates registration.'),
    'CBaseEntity.GetScriptScope': (
        '只读取现有作用域，可能为 null。确需创建时先调用 ValidateScriptScope() 并检查结果。',
        'Reads an existing scope and may return null. To create one, check ValidateScriptScope() first.'),
    'CBaseEntity.ValidateScriptScope': (
        '作用域不存在时尝试创建。只想查询是否存在时使用 GetScriptScope()。',
        'May create a missing scope. Use GetScriptScope() for a read-only existence check.'),
    'CBaseEntity.GetHealth': (
        '返回当前生命值，不含幸存者临时生命。临时生命另查 GetHealthBuffer()。',
        'Excludes temporary survivor health. Read GetHealthBuffer() separately.'),
    'CTerrorPlayer.GetButtonMask': (
        '结果是位掩码。按位与后比较是否为零，直接相等会漏掉同时按多个键的情况。',
        'Returns a bit mask. Test selected bits with bitwise AND. Equality can miss simultaneous presses.'),
    'CNetPropManager.GetPropArraySize': (
        '返回数组长度或 -1。只有 0 <= index < length 才属于数组范围。',
        'Returns the array size or -1. Check 0 <= index < length before indexing.'),
    'CDirector.GetGameMode': (
        '突变模式下返回当前突变名称。不要直接把这个值当成基础模式。',
        'In a mutation the result names the mutation. Do not assume it identifies the base mode.'),
    'Vector.Cross': (
        '原始快照的签名与正文冲突。按正文，叉积结果是向量。点积请使用 Dot。',
        'The snapshot signature conflicts with its text. The described cross product is a vector. Use Dot for a scalar product.'),
    'Globals.FileToString': (
        '在游戏运行时读取 left4dead2/ems/ 下的文本。AI 使用 call 积木和固定相对路径，例如 l4d2_mash/config.txt。每回合读一次，使用 parse_config、config_number 并保留默认值。',
        'Read text at game runtime under left4dead2/ems/. Use a native call with a fixed relative path such as l4d2_mash/config.txt. Read once per round, then parse_config and config_number with defaults.'),
    'entity_shoved': (
        '工作区 Mod 常用 EntIndexToHScript(env.entityid) 取被推实体，GetPlayerFromUserID(env.attacker) 取推人者。原资料只写 player index，建议实测核对。两种 ID 可能同时命中不同玩家，禁止按非空结果猜测或自动回退。被推实体可能不是玩家，先判空并检查 IsPlayer()。',
        'Local mod convention: EntIndexToHScript(env.entityid) for the target and GetPlayerFromUserID(env.attacker) for the shover. The source says player index. Verify in game. Both ID spaces can resolve to different players. Never auto-fallback on null. Check null and IsPlayer() before player methods.'),
    'infected_hurt': (
        '普通感染者或 Witch 受伤。attacker 是玩家 userid，entityid 是目标实体索引。仅另有 hitgroup、amount、type，没有 weapon。当前手持物不能证明伤害来源，调试应记录本事件的 type 和实际实体类名。',
        'Common infected or Witch. attacker is a player userid, entityid a target entity index. Other fields are hitgroup, amount and type. No weapon field. An active item is not proof of cause. Log this event’s type and active classname.'),
    'player_hurt': (
        'userid 是受伤玩家的用户 ID。玩家来源用 GetPlayerFromUserID(env.attacker)，非玩家来源检查 attackerentid。先检查字段是否存在。weapon 是事件名称字符串，不能假定等于实体类名 weapon_melee，先记录实际值。回调内追加伤害须防重入。',
        'userid identifies the hurt player. Use GetPlayerFromUserID(env.attacker) for player sources, check attackerentid for others. Check field presence. Log weapon before matching it. Its event value need not equal the entity classname weapon_melee. Guard against re-entry.'),
    'pills_used': (
        'userid 指原持有者，subject 指服用者。效果要给服用者时优先检查 subject，转换为玩家后判空。缺失时先核对日志。',
        'userid denotes the holder and subject the consumer. For effects on the consumer check subject first, resolve the player and check for null. Log missing fields.'),
    'CTerrorPlayer.Stagger': (
        'Stagger 让玩家向远离给定坐标的方向踉跄。参数是世界坐标，不能据此认定玩家已倒地。返回 void。',
        'Stagger moves the player away from a world position. It returns void and does not confirm a knockdown.'),
    'CBaseEntity.TakeDamage': (
        '返回 void。调用可能再次触发 player_hurt，单凭剩余生命值不能防重入。按受伤实体设置防重入标记，并在正常和异常路径清除。如需按实体限时去重，可用 claim_window，避免共享计时误伤其他目标。同一目标在窗口内的正常事件也会被过滤。用 player_death 核对死亡和归属。',
        'Returns void. May trigger player_hurt again. Health alone is not a re-entry guard. Clear a per-target guard on success and error. For timed deduplication use claim_window per entity. A global timer drops unrelated targets. Same-target events within that window are also suppressed. Verify death and attribution with player_death.'),
    'CTerrorPlayer.UseAdrenaline': (
        '施加指定时长的加速和视觉效果，不增加生命值。可用 IsAdrenalineActive() 查询状态。',
        'Applies speed and visual effects without adding health. Check IsAdrenalineActive() for current state.'),
    'CTerrorPlayer.GetZombieType': (
        '先确认是玩家。Charger 对应 6。类型值不能说明当前是否存活或处于可交互状态。',
        'Check IsPlayer() first. Charger is 6. Type alone does not establish life or interaction state.'),
}


METHOD_KEYS = {key.split('.')[-1]:key for key in NOTES if '.' in key}


def editor_note(key, language=None):
    key = METHOD_KEYS.get(key,key)
    if key not in NOTES:
        return ''
    if language is None:
        from .display_profile import current_profile
        language = current_profile().language
    zh, en = NOTES[key]
    return 'Editor guidance · ' + en if language == 'en' else '编辑器提示 · ' + zh
