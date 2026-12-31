// Auto-synced 4-language UI sentence catalog (validated at compile time by pa-app/build.rs & tools/validate_i18n.py).
export const UI_MESSAGES = {
  "settings.locale_failed": {
    "ko": "표시 언어 저장에 실패하여 기존 언어 설정을 유지합니다.",
    "en": "Failed to save display language. Keeping current language.",
    "zh": "保存显示语言失败，已保持当前语言设置。",
    "ja": "表示言語の保存に失敗したため、現在の言語設定を維持します。"
  },
  "settings.fullscreen_warn": {
    "ko": "⚠ 게임이 <strong>독점 전체화면</strong>으로 실행 중입니다. 게임 설정에서 <strong>[전체 창 화면]</strong>으로 변경하면 프레임 저하 없이 부드럽게 작동합니다.",
    "en": "⚠ Game is running in <strong>Exclusive Fullscreen</strong>. Switch to <strong>[Borderless Windowed]</strong> in game settings for smooth frame-loss-free overlays.",
    "zh": "⚠ 游戏正以<strong>独占全屏</strong>运行。请在游戏设置中切换为<strong>【无边框窗口】</strong>以确保无掉帧流畅显示。",
    "ja": "⚠ ゲームが<strong>排他的フルスクリーン</strong>で実行中です。ゲーム設定で<strong>［ボーダーレスウィンドウ］</strong>に変更するとフレーム低下なく滑らかに動作します。"
  },
  "settings.backup_replace_confirm": {
    "ko": "현재 PC의 개인 프로필·재고·북마크를 선택한 백업 JSON으로 완전히 교체할까요? (복원 전 자동 .bak 백업이 생성됩니다)",
    "en": "Replace all local profiles, inventory, and bookmarks on this PC with the selected backup JSON? (An automatic .bak backup will be created first.)",
    "zh": "确定用所选备份 JSON 完全替换当前电脑的个人档案、库存与书签吗？（恢复前会自动生成 .bak 备份）",
    "ja": "このPCの個人プロフィール・在庫・ブックマークを選択したバックアップJSONで完全に置き換えますか？（復元前に自動で .bak が作成されます）"
  },
  "settings.backup_mode_merge": {
    "ko": "안전 병합",
    "en": "Safe Merge",
    "zh": "安全合并",
    "ja": "安全マージ"
  },
  "settings.backup_mode_replace": {
    "ko": "덮어쓰기",
    "en": "Overwrite",
    "zh": "完全覆盖",
    "ja": "上書き"
  },
  "settings.backup_restored": {
    "ko": "개인 데이터 복원 완료 ({mode} · 프로필 {profiles}개 · 재고 {stash}건)",
    "en": "Personal data restored ({mode} · {profiles} profiles · {stash} inventory rows)",
    "zh": "个人数据恢复完成（{mode} · 档案 {profiles}个 · 库存 {stash}条）",
    "ja": "個人データの復元が完了しました（{mode} · プロフィール {profiles}件 · 在庫 {stash}件）"
  },
  "settings.backup_failed": {
    "ko": "백업 복원 실패: {err}",
    "en": "Backup restore failed: {err}",
    "zh": "备份恢复失败：{err}",
    "ja": "バックアップ復元に失敗しました：{err}"
  },
  "settings.scanning_applying": {
    "ko": "스캔·적용 중...",
    "en": "Scanning & applying...",
    "zh": "正在扫描并应用...",
    "ja": "スキャン・適用中..."
  },
  "settings.auto_onboard_done": {
    "ko": "자동 데이터 세팅을 완료했습니다.",
    "en": "Automatic data setup completed.",
    "zh": "已完成自动数据设置。",
    "ja": "自動データ設定が完了しました。"
  },
  "share.input": {
    "ko": "파티원이 공유한 {prefix} 코드를 붙여넣어 주세요:",
    "en": "Paste the {prefix} squad route code shared by your teammate:",
    "zh": "请粘贴队友分享的 {prefix} 小队路线代码：",
    "ja": "味方が共有した {prefix} ルートコードを貼り付けてください："
  },
  "share.clipboard_unavailable": {
    "ko": "브라우저 클립보드 쓰기 권한을 사용할 수 없습니다.",
    "en": "Browser clipboard write permission is unavailable.",
    "zh": "无法使用浏览器剪贴板写入权限。",
    "ja": "ブラウザのクリップボード書き込み権限を使用できません。"
  },
  "share.copied": {
    "ko": "스쿼드 공유 코드({count}곳)를 클립보드에 복사했습니다! 디스코드 등에 바로 붙여넣으세요.",
    "en": "Copied squad route code ({count} nodes) to clipboard! Paste it directly in Discord or chat.",
    "zh": "已将小队路线分享码（{count}处）复制到剪贴板！可直接粘贴至 Discord 或聊天窗口。",
    "ja": "スクワッド共有コード（{count}箇所）をクリップボードにコピーしました！Discord等にそのまま貼り付けられます。"
  },
  "share.copy_failed": {
    "ko": "공유 코드 생성 실패: {err}",
    "en": "Failed to generate route share code: {err}",
    "zh": "生成分享码失败：{err}",
    "ja": "共有コードの生成に失敗しました：{err}"
  },
  "share.maps_unsupported": {
    "ko": "현재 게임 팩은 원정 지도 공유 코드를 지원하지 않습니다.",
    "en": "The active game pack does not support expedition map share codes.",
    "zh": "当前游戏包不支持远征地图分享码。",
    "ja": "現在のゲームパックは遠征マップ共有コードに対応していません。"
  },
  "share.boss_mismatch": {
    "ko": "보스런 설정이 요청한 상태로 저장되지 않았습니다 (서버 설정 유지).",
    "en": "Boss Run setting was not saved in the requested state (keeping server state).",
    "zh": "头目速刷设置未能按请求状态保存（已保持服务器当前设置）。",
    "ja": "ボス周回設定が要求した状態で保存されませんでした（サーバー設定を維持します）。"
  },
  "share.boss_saved_on_others": {
    "ko": "보스런 설정 저장됨 (켜짐 · 기존 선택 노드 {count}종도 함께 다시 표시됩니다)",
    "en": "Boss Run setting saved (ON · {count} previously selected node layers also re-enabled)",
    "zh": "头目速刷设置已保存（开启 · 同时恢复显示原先已选的 {count} 种节点）",
    "ja": "ボス周回設定を保存しました（ON · 選択済みの他ノード {count}種も再表示）"
  },
  "share.boss_saved_on_recheck": {
    "ko": "보스런 설정 저장됨 (켜짐 · 재조회로 확인됨)",
    "en": "Boss Run setting saved (ON · verified by readback)",
    "zh": "头目速刷设置已保存（开启 · 已通过回读确认）",
    "ja": "ボス周回設定を保存しました（ON · 再照会で確認済み）"
  },
  "share.boss_saved_on": {
    "ko": "보스런 설정 저장됨 (켜짐 · 웹 지도 및 인게임 M 지도 반영)",
    "en": "Boss Run setting saved (ON · synced to Web Map & in-game M-Map)",
    "zh": "头目速刷设置已保存（开启 · 已同步至网页地图与游戏内 M 地图）",
    "ja": "ボス周回設定を保存しました（ON · Web地図およびゲーム内M地図に反映）"
  },
  "share.boss_saved_off_recheck": {
    "ko": "보스런 설정 저장됨 (꺼짐 · 재조회로 확인됨)",
    "en": "Boss Run setting saved (OFF · verified by readback)",
    "zh": "头目速刷设置已保存（关闭 · 已通过回读确认）",
    "ja": "ボス周回設定を保存しました（OFF · 再照会で確認済み）"
  },
  "share.boss_saved_off": {
    "ko": "보스런 설정 저장됨 (꺼짐)",
    "en": "Boss Run setting saved (OFF)",
    "zh": "头目速刷设置已保存（关闭）",
    "ja": "ボス周回設定を保存しました（OFF）"
  },
  "stash.open_item_aria": {
    "ko": "{name} 상세 설정 열기",
    "en": "Open {name} details",
    "zh": "打开 {name} 详细设置",
    "ja": "{name} の詳細設定を開く"
  },
  "stash.step_aria.stash_dec": {
    "ko": "{name} 창고 1개 감소",
    "en": "Decrease {name} stash by 1",
    "zh": "{name} 仓库减少 1个",
    "ja": "{name} 倉庫を1個減らす"
  },
  "stash.step_aria.stash_inc": {
    "ko": "{name} 창고 1개 추가",
    "en": "Increase {name} stash by 1",
    "zh": "{name} 仓库增加 1个",
    "ja": "{name} 倉庫を1個増やす"
  },
  "stash.step_aria.bag_dec": {
    "ko": "{name} 가방 1개 감소",
    "en": "Decrease {name} bag by 1",
    "zh": "{name} 背包减少 1个",
    "ja": "{name} バッグを1個減らす"
  },
  "stash.step_aria.bag_inc": {
    "ko": "{name} 가방 1개 추가",
    "en": "Increase {name} bag by 1",
    "zh": "{name} 背包增加 1个",
    "ja": "{name} バッグを1個増やす"
  },
  "triage.current_char": {
    "ko": "현재 캐릭터",
    "en": "Active Character",
    "zh": "当前角色",
    "ja": "現在のキャラクター"
  },
  "triage.error_banner": {
    "ko": "⚠ 귀환 정산 계산 중 오류가 발생했습니다: {err} (확인 전 자동 처분을 보류합니다)",
    "en": "⚠ Error calculating post-raid triage: {err} (automatic disposal is held until verified)",
    "zh": "⚠ 计算撤离结算时发生错误：{err}（核实前暂停自动处理）",
    "ja": "⚠ 帰還精算の計算中にエラーが発生しました：{err}（確認まで自動処分を保留します）"
  },
  "triage.title_no_sp": {
    "ko": "귀환 정산 ({profile} · 가방 {types}종 / {units}개)",
    "en": "Post-Raid Triage ({profile} · Bag {types} types / {units} units)",
    "zh": "撤离结算（{profile} · 背包 {types}种 / {units}个）",
    "ja": "帰還精算（{profile} · バッグ {types}種 / {units}個）"
  },
  "triage.title_with_sp": {
    "ko": "귀환 정산 ({profile} · 가방 {types}종 / {units}개 · 금고 보호 {sp}개)",
    "en": "Post-Raid Triage ({profile} · Bag {types} types / {units} units · Safe Pocket {sp})",
    "zh": "撤离结算（{profile} · 背包 {types}种 / {units}个 · 安全箱保护 {sp}个）",
    "ja": "帰還精算（{profile} · バッグ {types}種 / {units}個 · 金庫保護 {sp}個）"
  },
  "triage.sub_with_sp": {
    "ko": "사망 시 일반 가방 <strong>{bag}개 손실</strong> · 금고 <strong style=\"color:var(--green)\">{sp}개 보존</strong> | 목표·의뢰 보존 후 판매 가능 잉여 예상 수익: <strong style=\"color:var(--blue)\">{rev}</strong>",
    "en": "On death: General Bag <strong>{bag} lost</strong> · Safe Pocket <strong style=\"color:var(--green)\">{sp} preserved</strong> | Est. revenue from safe surplus after quest/target protection: <strong style=\"color:var(--blue)\">{rev}</strong>",
    "zh": "阵亡时：普通背包 <strong>损失 {bag}个</strong> · 安全箱 <strong style=\"color:var(--green)\">保留 {sp}个</strong> | 保留任务与保护品后可安全出售盈余预估收益：<strong style=\"color:var(--blue)\">{rev}</strong>",
    "ja": "死亡時：一般バッグ <strong>{bag}個喪失</strong> · 金庫 <strong style=\"color:var(--green)\">{sp}個保全</strong> | 依頼・保護品確保後の売却可能余剰 予想収益：<strong style=\"color:var(--blue)\">{rev}</strong>"
  },
  "triage.sub_no_sp": {
    "ko": "사망 시 가방 <strong>{bag}개 손실</strong> | 목표·의뢰 보존 후 판매 가능 잉여 예상 수익: <strong style=\"color:var(--blue)\">{rev}</strong>",
    "en": "On death: Bag <strong>{bag} lost</strong> | Est. revenue from safe surplus after quest/target protection: <strong style=\"color:var(--blue)\">{rev}</strong>",
    "zh": "阵亡时：背包 <strong>损失 {bag}个</strong> | 保留任务与保护品后可安全出售盈余预估收益：<strong style=\"color:var(--blue)\">{rev}</strong>",
    "ja": "死亡時：バッグ <strong>{bag}個喪失</strong> | 依頼・保護品確保後の売却可能余剰 予想収益：<strong style=\"color:var(--blue)\">{rev}</strong>"
  },
  "triage.btn_draft_raid": {
    "ko": "₩ 예상 수익 초안 저장",
    "en": "₩ Save Est. Revenue Draft",
    "zh": "₩ 保存预估收益草稿",
    "ja": "₩ 予想収益の下書き保存"
  },
  "triage.btn_draft_raid_tt": {
    "ko": "생존율 통계에 산입하지 않고 원정 예상 수익 초안으로만 임시 보관합니다",
    "en": "Saves an estimated revenue draft without affecting survival statistics",
    "zh": "仅作为远征预估收益草稿保存，不计入生存率统计",
    "ja": "生存率統計に含めず、遠征の予想収益下書きとして一時保存します"
  },
  "triage.btn_deposit_keep": {
    "ko": "탈출 · 보관품만 창고 반출",
    "en": "Extract · Deposit Protected Only",
    "zh": "撤离 · 仅将保留品存入仓库",
    "ja": "脱出 · 保管対象のみ倉庫へ搬出"
  },
  "triage.btn_deposit_keep_tt": {
    "ko": "보호·의뢰 수량만 창고로 반출하고, 판매 가능 잉여는 가방에 남깁니다",
    "en": "Deposits protected & quest items into Stash while leaving sellable surplus in Bag",
    "zh": "仅将受保护与任务所需数量存入仓库，可出售盈余留在背包",
    "ja": "保護・依頼必要分のみ倉庫へ移し、売却可能な余剰はバッグに残します"
  },
  "triage.btn_deposit_all": {
    "ko": "탈출 · 전체 반출",
    "en": "Extract · Deposit All",
    "zh": "撤离 · 全部存入仓库",
    "ja": "脱出 · すべて倉庫へ搬出"
  },
  "triage.btn_died_sp": {
    "ko": "사망 · 금고만 보존",
    "en": "Died · Preserve Safe Pocket",
    "zh": "阵亡 · 仅保留安全箱",
    "ja": "死亡 · 金庫のみ保全"
  },
  "triage.btn_died_sp_tt": {
    "ko": "일반 가방은 손실 처리하고 금고 보호품만 보존합니다 (직전 정산 되돌리기 가능)",
    "en": "Clears general bag as lost on death and preserves Safe Pocket items (undoable)",
    "zh": "将普通背包记为阵亡损失，仅保留安全箱物品（可撤销上一次结算）",
    "ja": "一般バッグを死亡喪失として処理し、金庫の保護品のみ残します（直前の精算は元に戻せます）"
  },
  "triage.btn_died_nosp": {
    "ko": "사망 · 가방 손실 정산",
    "en": "Died · Clear Lost Bag",
    "zh": "阵亡 · 结算背包损失",
    "ja": "死亡 · バッグ喪失精算"
  },
  "triage.btn_died_nosp_tt": {
    "ko": "일반 가방을 손실 처리합니다 (직전 정산 되돌리기 가능)",
    "en": "Clears general bag as lost on death (undoable)",
    "zh": "将背包记为阵亡损失（可撤销上一次结算）",
    "ja": "一般バッグを死亡喪失として処理します（直前の精算は元に戻せます）"
  },
  "triage.btn_undo": {
    "ko": "↩ 원정 정산 되돌리기",
    "en": "↩ Undo Last Settlement",
    "zh": "↩ 撤销上次结算",
    "ja": "↩ 直前の精算を元に戻す"
  },
  "triage.btn_undo_tt": {
    "ko": "직전 원정 정산(창고·가방·금고·원정 통계)을 한 번에 되돌립니다",
    "en": "Atomically reverts the last raid settlement (Stash, Bag, Safe Pocket, and stats)",
    "zh": "一键撤销上一次远征结算（仓库、背包、安全箱与统计记录）",
    "ja": "直前の遠征精算（倉庫・バッグ・金庫・統計）を一括で元に戻します"
  },
  "triage.badge_turn_in": {
    "ko": "탈출 시 제출 가능 {n}",
    "en": "Ready to Turn In {n}",
    "zh": "撤离可交任务 {n}",
    "ja": "脱出時納品可能 {n}"
  },
  "triage.badge_keep": {
    "ko": "목표·의뢰 보존 {n}",
    "en": "Keep / Protected {n}",
    "zh": "目标/保护保留 {n}",
    "ja": "目標・保護保管 {n}"
  },
  "triage.badge_sell": {
    "ko": "판매 가능 잉여 {n} ({rev})",
    "en": "Safe Surplus to Sell {n} ({rev})",
    "zh": "可安全出售盈余 {n}（{rev}）",
    "ja": "売却可能な余剰 {n}（{rev}）"
  },
  "triage.badge_verify": {
    "ko": "판단 보류 (확인 필요) {n}",
    "en": "Hold / Verify First {n}",
    "zh": "暂缓判断（需核对） {n}",
    "ja": "判断保留（要確認） {n}"
  },
  "triage.extract_title": {
    "ko": "✓ 탈출 성공 시 예측",
    "en": "✓ If Extracted Successfully",
    "zh": "✓ 成功撤离预测",
    "ja": "✓ 脱出成功時の予測"
  },
  "triage.extract_bag_val": {
    "ko": "가방 총 가치: <strong class=\"mono\">{val}</strong>",
    "en": "Total Bag Value: <strong class=\"mono\">{val}</strong>",
    "zh": "背包总价值：<strong class=\"mono\">{val}</strong>",
    "ja": "バッグ総価値：<strong class=\"mono\">{val}</strong>"
  },
  "triage.extract_quests_hit": {
    "ko": "새로 충족될 의뢰 <strong style=\"color:var(--green)\">{n}건</strong>: {titles}",
    "en": "Newly satisfied quests <strong style=\"color:var(--green)\">{n}</strong>: {titles}",
    "zh": "新满足的任务 <strong style=\"color:var(--green)\">{n}项</strong>：{titles}",
    "ja": "新たに達成される依頼 <strong style=\"color:var(--green)\">{n}件</strong>：{titles}"
  },
  "triage.extract_quests_none": {
    "ko": "추가 충족되는 진행 의뢰 없음",
    "en": "No additional active quests newly completed",
    "zh": "无新增集齐的进行中任务",
    "ja": "追加で達成される進行中依頼なし"
  },
  "triage.death_title": {
    "ko": "⚠ 지금 사망 시 손실 위험",
    "en": "⚠ Loss Risk If Killed Now",
    "zh": "⚠ 当前阵亡损失风险",
    "ja": "⚠ 今死亡した場合の喪失リスク"
  },
  "triage.death_loss_sp": {
    "ko": "가방 손실: <strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong> ({units}개) · 금고 보존 <strong style=\"color:var(--green)\">{sp_val}</strong>",
    "en": "Bag Loss: <strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong> ({units}) · Safe Pocket Preserved <strong style=\"color:var(--green)\">{sp_val}</strong>",
    "zh": "背包损失：<strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong>（{units}个） · 安全箱保留 <strong style=\"color:var(--green)\">{sp_val}</strong>",
    "ja": "バッグ喪失：<strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong>（{units}個） · 金庫保全 <strong style=\"color:var(--green)\">{sp_val}</strong>"
  },
  "triage.death_loss_nosp": {
    "ko": "가방 손실: <strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong> ({units}개)",
    "en": "Bag Loss: <strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong> ({units})",
    "zh": "背包损失：<strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong>（{units}个）",
    "ja": "バッグ喪失：<strong class=\"mono\" style=\"color:var(--red)\">-{loss}</strong>（{units}個）"
  },
  "triage.death_risk_items": {
    "ko": "위험 노출 핵심품 <strong style=\"color:#FBBF24\">{n}종</strong>: {items}",
    "en": "Critical items at risk <strong style=\"color:#FBBF24\">{n}</strong>: {items}",
    "zh": "面临损失的关键物品 <strong style=\"color:#FBBF24\">{n}种</strong>：{items}",
    "ja": "喪失リスクのある重要品 <strong style=\"color:#FBBF24\">{n}種</strong>：{items}"
  },
  "triage.death_risk_none": {
    "ko": "사망 시 소실되는 의뢰·잠금 핵심품 없음",
    "en": "No quest or locked items exposed to death loss",
    "zh": "无面临阵亡损失的任务或锁定物品",
    "ja": "死亡時に失われる依頼・ロック重要品なし"
  },
  "triage.sp_rec_title": {
    "ko": "🔒 금고 이동 최우선 추천:",
    "en": "🔒 Priority Move to Safe Pocket:",
    "zh": "🔒 优先移入安全箱推荐：",
    "ja": "🔒 金庫移動の最優先おすすめ："
  },
  "triage.turn_in_list": {
    "ko": "✓ 탈출 시 제출 가능: {items}",
    "en": "✓ Ready to turn in on extract: {items}",
    "zh": "✓ 撤离后可提交：{items}",
    "ja": "✓ 脱出時に納品可能：{items}"
  },
  "triage.top_surplus_list": {
    "ko": "₩ 판매 가능 잉여 상위: {items}",
    "en": "₩ Top Safe Surplus to Sell: {items}",
    "zh": "₩ 可安全出售盈余前列：{items}",
    "ja": "₩ 売却可能な余剰（上位）：{items}"
  },
  "triage.details_summary": {
    "ko": "정산 분류 근거 펼쳐 보기 ({n}건)",
    "en": "Expand Triage Classification Reasons ({n})",
    "zh": "展开查看结算分类依据（{n}项）",
    "ja": "精算分類の根拠を展開して表示（{n}件）"
  },
  "triage.row_turn_in": {
    "ko": "• [제출 가능] <span data-no-i18n=\"1\">{name}</span> (가방 {bag} / 금고 {sp}) — {reason}",
    "en": "• [Turn In] <span data-no-i18n=\"1\">{name}</span> (Bag {bag} / Safe {sp}) — {reason}",
    "zh": "• [可交任务] <span data-no-i18n=\"1\">{name}</span>（背包 {bag} / 安全箱 {sp}）— {reason}",
    "ja": "• [納品可能] <span data-no-i18n=\"1\">{name}</span>（バッグ {bag} / 金庫 {sp}）— {reason}"
  },
  "triage.row_keep": {
    "ko": "• [보존 대상] <span data-no-i18n=\"1\">{name}</span> (가방 {bag} / 금고 {sp}) — {reason}",
    "en": "• [Protected] <span data-no-i18n=\"1\">{name}</span> (Bag {bag} / Safe {sp}) — {reason}",
    "zh": "• [保留保护] <span data-no-i18n=\"1\">{name}</span>（背包 {bag} / 安全箱 {sp}）— {reason}",
    "ja": "• [保管対象] <span data-no-i18n=\"1\">{name}</span>（バッグ {bag} / 金庫 {sp}）— {reason}"
  },
  "triage.row_sell": {
    "ko": "• [잉여 판매] <span data-no-i18n=\"1\">{name}</span> ×{qty} ({val}) — {reason}",
    "en": "• [Safe Surplus] <span data-no-i18n=\"1\">{name}</span> ×{qty} ({val}) — {reason}",
    "zh": "• [盈余出售] <span data-no-i18n=\"1\">{name}</span> ×{qty}（{val}）— {reason}",
    "ja": "• [余剰売却] <span data-no-i18n=\"1\">{name}</span> ×{qty}（{val}）— {reason}"
  },
  "triage.row_verify": {
    "ko": "• [판단 보류] <span data-no-i18n=\"1\">{name}</span> (가방 {bag}) — {reason}",
    "en": "• [Verify First] <span data-no-i18n=\"1\">{name}</span> (Bag {bag}) — {reason}",
    "zh": "• [暂缓核对] <span data-no-i18n=\"1\">{name}</span>（背包 {bag}）— {reason}",
    "ja": "• [判断保留] <span data-no-i18n=\"1\">{name}</span>（バッグ {bag}）— {reason}"
  },
  "triage.default_reason_turn_in": {
    "ko": "탈출 성공 시 제출 가능",
    "en": "Ready to turn in upon extraction",
    "zh": "成功撤离后即可提交",
    "ja": "脱出成功時に納品可能"
  },
  "triage.default_reason_keep": {
    "ko": "목표·의뢰·필수품 보존",
    "en": "Protected for quests / targets / essentials",
    "zh": "任务、目标或必需品保护",
    "ja": "依頼・目標・必需品として保護"
  },
  "triage.default_reason_sell": {
    "ko": "보존 수량 충족 후 잉여",
    "en": "Surplus above protected stock",
    "zh": "满足保留数量后的可售盈余",
    "ja": "保護数量を満たした後の余剰"
  },
  "triage.default_reason_verify": {
    "ko": "수량·시세 확인 필요",
    "en": "Verify quantity or price before selling",
    "zh": "出售前需核对数量或价格",
    "ja": "売却前に数量・価格の確認が必要"
  },
  "quests.tile_failed": {
    "ko": "지하 층 고해상도 지도 타일 {failed}/{total}장을 불러오지 못했습니다 (오프라인 또는 손상 타일 · 핀 좌표는 정상 표시 중).",
    "en": "Could not load {failed}/{total} underground floor map tiles (offline or corrupted tile · pin markers remain accurate).",
    "zh": "未能加载 {failed}/{total} 张地下层高清地图瓦片（离线或瓦片损坏 · 标点坐标仍正常显示）。",
    "ja": "地下フロアの高解像度マップタイル {failed}/{total}枚を読み込めませんでした（オフラインまたは破損タイル · ピン座標は正常表示中）。"
  },
  "quests.status_updated": {
    "ko": "퀘스트 상태를 변경했습니다.",
    "en": "Quest status updated.",
    "zh": "已更新任务状态。",
    "ja": "クエスト状態を更新しました。"
  },
  "quests.reset_done": {
    "ko": "퀘스트를 초기화했습니다.",
    "en": "Quest progress reset.",
    "zh": "已重置任务状态。",
    "ja": "クエスト状態をリセットしました。"
  },
  "quotes.unit_hint": {
    "ko": "동화 단위 입력 (100동 = 1실 · 100실 = 1금)",
    "en": "Enter in copper units (100c = 1s · 100s = 1g)",
    "zh": "按铜币单位输入（100铜 = 1银 · 100银 = 1金）",
    "ja": "銅貨単位で入力（100銅 = 1銀 · 100銀 = 1金）"
  },
  "quotes.converted_preview": {
    "ko": "환산 표시: {amount}",
    "en": "Converted: {amount}",
    "zh": "换算显示：{amount}",
    "ja": "換算表示：{amount}"
  },
  "quotes.enter_trader_price": {
    "ko": "상인명과 금액({sym})을 입력하세요.",
    "en": "Enter both trader name and buy price ({sym}).",
    "zh": "请输入商人名称与收购金额（{sym}）。",
    "ja": "商人名と買取金額（{sym}）を入力してください。"
  },
  "quotes.positive_int": {
    "ko": "매입가는 1 이상의 양의 정수로 입력하세요.",
    "en": "Enter a positive integer (1 or greater) for the buy price.",
    "zh": "收购价请输入 1 及以上的正整数。",
    "ja": "買取価格は1以上の正の整数で入力してください。"
  },
  "quotes.safe_positive_int": {
    "ko": "매입가는 1 이상의 안전한 양의 정수로 입력하세요.",
    "en": "Enter a valid safe positive integer (1 or greater) for the buy price.",
    "zh": "收购价请输入有效且安全的正整数（≥1）。",
    "ja": "買取価格は有効な1以上の正の整数で入力してください。"
  },
  "quotes.verify_mismatch": {
    "ko": "매입가 저장 응답 검증에 실패했습니다.",
    "en": "Failed to verify recorded buy-price response.",
    "zh": "收购价保存响应校验失败。",
    "ja": "買取価格の保存応答の検証に失敗しました。"
  },
  "quotes.verify_keep_prev": {
    "ko": "저장 확인 실패: 서버 응답을 확인할 수 없어 입력값과 기존 표시를 유지합니다.",
    "en": "Save verification failed: server response could not be confirmed; keeping input and previous display.",
    "zh": "保存确认失败：无法确认服务器响应，已保留当前输入与原有显示。",
    "ja": "保存確認失敗：サーバー応答を確認できないため、入力値と既存の表示を維持します。"
  },
  "quotes.save_failed": {
    "ko": "매입가를 저장하지 못했습니다.",
    "en": "Failed to save buy price.",
    "zh": "未能保存收购价。",
    "ja": "買取価格を保存できませんでした。"
  },
  "quotes.saved": {
    "ko": "{trader} 매입가 {amount}을 기록했습니다.",
    "en": "Recorded {trader} buy price: {amount}.",
    "zh": "已记录 {trader} 收购价：{amount}。",
    "ja": "{trader} の買取価格 {amount} を記録しました。"
  },
  "quotes.saved_refresh_failed": {
    "ko": "매입가는 저장되었으나 화면 새로고침에 실패했습니다. 새로고침을 눌러 주세요.",
    "en": "Buy price was saved, but refreshing the view failed. Please click Refresh.",
    "zh": "收购价已保存，但刷新界面失败，请点击刷新按钮。",
    "ja": "買取価格は保存されましたが、画面の更新に失敗しました。更新ボタンを押してください。"
  },
  "item_drawer.profile_changed_char": {
    "ko": "⚠ 다른 화면에서 활성 캐릭터가 변경되었습니다. 오기록 방지를 위해 다시 불러온 뒤 저장하세요.",
    "en": "⚠ Active character changed in another tab. Reload before saving to prevent cross-profile writes.",
    "zh": "⚠ 其他界面已切换当前角色。为防止写入错误档案，请重新加载后再保存。",
    "ja": "⚠ 別の画面で有効なキャラクターが変更されました。誤記録防止のため再読込してから保存してください。"
  },
  "item_drawer.profile_changed_prof": {
    "ko": "⚠ 다른 화면에서 활성 프로필이 변경되었습니다. 오기록 방지를 위해 다시 불러온 뒤 저장하세요.",
    "en": "⚠ Active profile changed in another tab. Reload before saving to prevent cross-profile writes.",
    "zh": "⚠ 其他界面已切换当前档案。为防止写入错误档案，请重新加载后再保存。",
    "ja": "⚠ 別の画面で有効なプロフィールが変更されました。誤記録防止のため再読込してから保存してください。"
  },
  "item_drawer.unregistered": {
    "ko": "미등록",
    "en": "Unscanned",
    "zh": "未登记",
    "ja": "未登録"
  },
  "item_drawer.risk_title": {
    "ko": "원정 위험 분리 상태",
    "en": "Expedition Risk & Stock Split",
    "zh": "远征库存与风险分离状态",
    "ja": "遠征リスク分離ステータス"
  },
  "item_drawer.risk_stock_sp": {
    "ko": "창고 확정 {stash} · 금고 보호 {sp} · 가방 위험 {bag} · 예약 {res}",
    "en": "Stash {stash} · Safe Pocket {sp} · At-Risk Bag {bag} · Reserved {res}",
    "zh": "仓库确认 {stash} · 安全箱保护 {sp} · 背包风险 {bag} · 预留 {res}",
    "ja": "倉庫確定 {stash} · 金庫保護 {sp} · バッグ危険 {bag} · 予約 {res}"
  },
  "item_drawer.risk_stock_nosp": {
    "ko": "창고 확정 {stash} · 가방 위험 {bag} · 예약 {res}",
    "en": "Stash {stash} · At-Risk Bag {bag} · Reserved {res}",
    "zh": "仓库确认 {stash} · 背包风险 {bag} · 预留 {res}",
    "ja": "倉庫確定 {stash} · バッグ危険 {bag} · 予約 {res}"
  },
  "item_drawer.risk_forecast": {
    "ko": "탈출 성공 시 총 <strong class=\"mono\" style=\"color:var(--green)\">{ext}</strong>개 확보 · 사망 시 가방 <strong class=\"mono\" style=\"color:var(--red)\">{lost}</strong>개 손실{shortage}",
    "en": "If extracted: <strong class=\"mono\" style=\"color:var(--green)\">{ext}</strong> total secured · If killed: <strong class=\"mono\" style=\"color:var(--red)\">{lost}</strong> lost from Bag{shortage}",
    "zh": "成功撤离共持有 <strong class=\"mono\" style=\"color:var(--green)\">{ext}</strong>个 · 阵亡将损失背包 <strong class=\"mono\" style=\"color:var(--red)\">{lost}</strong>个{shortage}",
    "ja": "脱出成功時 計<strong class=\"mono\" style=\"color:var(--green)\">{ext}</strong>個確保 · 死亡時 バッグ<strong class=\"mono\" style=\"color:var(--red)\">{lost}</strong>個喪失{shortage}"
  },
  "item_drawer.risk_shortage": {
    "ko": " (부족 {n}개)",
    "en": " (shortage {n})",
    "zh": "（缺口 {n}个）",
    "ja": "（不足 {n}個）"
  },
  "item_drawer.prof_badge_needed": {
    "ko": "내 직업 제작·승급 재료",
    "en": "Equipped Profession Material",
    "zh": "当前职业制作/晋升材料",
    "ja": "装備中職業の製作・昇格素材"
  },
  "item_drawer.prof_badge_ref": {
    "ko": "직업 제작 재료",
    "en": "Profession Crafting Material",
    "zh": "职业制作材料",
    "ja": "職業製作素材"
  },
  "item_drawer.cos_badge": {
    "ko": "외형(스킨) 제작 재료",
    "en": "Cosmetic / Skin Material",
    "zh": "外观（皮肤）制作材料",
    "ja": "外見（スキン）製作素材"
  },
  "item_drawer.saved": {
    "ko": "아이템 정보를 저장했습니다.",
    "en": "Item stock and preferences saved.",
    "zh": "已保存物品库存与偏好设置。",
    "ja": "アイテム情報を保存しました。"
  },
  "item_drawer.forget_done": {
    "ko": "학습된 아이콘 {n}건을 초기화했습니다. 인게임에서 마우스를 올리면 새로 학습됩니다.",
    "en": "Reset {n} learned icon templates. Hover the item in-game to re-learn.",
    "zh": "已重置 {n} 条已学习图标模板。在游戏内悬停该物品即可重新学习。",
    "ja": "学習済みアイコン {n}件を初期化しました。ゲーム内でマウスを乗せると再学習します。"
  },
  "item_drawer.reassign_enter_id": {
    "ko": "이전할 대상 item_id를 입력하세요.",
    "en": "Enter the destination item_id to reassign templates.",
    "zh": "请输入要转移到的目标 item_id。",
    "ja": "移動先の対象 item_id を入力してください。"
  },
  "item_drawer.reassign_done": {
    "ko": "{name}({id})로 아이콘 {n}건을 이동했습니다.",
    "en": "Reassigned {n} icon templates to {name} ({id}).",
    "zh": "已将 {n} 条图标模板转移至 {name}（{id}）。",
    "ja": "{name}（{id}）へアイコン {n}件を移動しました。"
  }
};
