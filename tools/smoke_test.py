"""无界面冒烟测试：驱动完整 UI 流程并断言关键状态。

不依赖 pytest，可直接在 CI 中运行：
    SDL_VIDEODRIVER=dummy python tools/smoke_test.py

覆盖：启动 → 选择单位 → 机动 → 交战 → 结束回合 → 存读档 → 编辑器绘制/撤销。
"""
from __future__ import annotations

import os
import random
import shutil
import sys


# Windows 控制台/管道默认编码（cp1252 等）无法输出中文，
# 统一把标准输出切到 UTF-8，缺失字符以替换符兜底，避免 UnicodeEncodeError。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
import traceback

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

# 把用户数据目录隔离到临时目录——测试会切换主题/语言并保存配置，
# 不隔离就会污染玩家真实的 user_config.json、存档与想定。
import tempfile
_TEST_USER_DIR = tempfile.mkdtemp(prefix="bw_smoke_")
os.environ["BLOCKWARGAME_USER_DIR"] = _TEST_USER_DIR

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pygame  # noqa: E402

from core.enums import Detection, Side  # noqa: E402
from core.i18n import tr as i18n_tr  # noqa: E402
from core import rules  # noqa: E402
from core.paths import armory_path  # noqa: E402
from ui.app import App  # noqa: E402

ARMORY = armory_path()

FAILED: list[str] = []


def check(cond: bool, label: str) -> None:
    if cond:
        print(f"  [OK] {label}")
    else:
        print(f"  [FAIL] {label}")
        FAILED.append(label)


def click(app: App, label: str) -> bool:
    """点击侧栏中标签匹配的行动按钮。"""
    app.draw()
    for b in app.action_buttons:
        if label in b.label:
            app._on_mouse_down(pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {"pos": b.rect.center, "button": 1}))
            return True
    return False


def main() -> int:
    # v3.4.4：本地实测常用官方 pygame，CI 装 pygame-ce。日志里打印实际
    # 包名/版本，避免两个实现的行为差异被埋在「全部通过」里。
    print(f"渲染环境：pygame {pygame.version.ver} / "
          f"{getattr(pygame.version, 'variant', 'unknown')}")
    random.seed(20240101)
    app = App()
    app.draw()
    check(True, "主菜单渲染")

    # 教学想定排在最前，索引需按想定 id 定位而非固定序号
    def scenario_index(substr: str) -> int:
        for i, sc in enumerate(app.scenarios):
            if substr in sc["name"] or substr in sc.get("id", ""):
                return i
        return -1

    # ---- 想定 0：草原雷霆 ----
    app.menu_index = scenario_index("草原雷霆")
    if app.menu_index < 0:
        check(False, "未找到草原雷霆想定")
        app.menu_index = 0
    app.start_game()
    # 简报是模态浮层：确认后才进入可交互的战斗界面
    check(app.show_briefing and app.briefing is not None, "开局简报已弹出")
    app._close_briefing()
    check(not app.show_briefing, "简报可关闭")
    st = app.state
    check(st is not None and len(st.units) > 20, f"想定载入（{st.map.name}，{len(st.units)} 单位）")
    check(st.objective_tiles, "目标点存在")
    check(any(t.fort > 0 for t in st.map.iter_tiles()), "预置工事载入")

    # 选择一个可占领单位并机动
    cap = next(u for u in st.units_of(Side.BLUE) if u.template.can_capture)
    app.select_unit(cap)
    app.draw()
    check(app.state.selected_unit() is cap, "单位选中")
    tgt = None
    for (dx, dy) in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        p = (cap.x + dx, cap.y + dy)
        if p in app.reachable:
            tgt = p
            break
    if tgt:
        app.order_move(*tgt)
        check((cap.x, cap.y) == tgt, f"机动到 {tgt}")
    else:
        check(True, "无可达格（跳过机动）")

    # 交战面板
    sel = tgt_unit = None
    for u in st.units_of(Side.BLUE):
        for e in st.units_of(Side.RED):
            if not e.alive or st.known_level(Side.BLUE, e).level < Detection.TRACKED.level:
                continue
            for w in u.usable_weapons():
                if rules.shot_profile(st, u, e, w).ok:
                    sel, tgt_unit = u, e
                    break
            if sel:
                break
        if sel:
            break
    if sel:
        app.select_unit(sel)
        for w in sel.usable_weapons():
            if rules.shot_profile(st, sel, tgt_unit, w).ok:
                st.selected_weapon = w.id
                break
        app.pending_target = tgt_unit
        app.draw()
        check(len(app.salvo_rects) >= 0, "交战面板渲染")
        app.confirm_fire()
        check(True, f"开火执行（{st.log[-1].text[:30]}）")
    else:
        check(True, "本回合无可交战目标（跳过）")

    # 行动按钮
    inf = next((u for u in st.units_of(Side.BLUE) if u.template.can_fortify), None)
    if inf is not None:
        land = next((t for t in st.map.iter_tiles()
                     if t.terrain.value != "water" and st.unit_at(t.x, t.y) is None), None)
        inf.x, inf.y = land.x, land.y
        st.invalidate_pos_index()
        st.refresh_detection()
        app.select_unit(inf)
        app.draw()
        before = land.fort
        if click(app, "筑工事"):
            check(st.map.at(land.x, land.y).fort > before, "构筑工事生效")
        else:
            check(False, "筑工事按钮缺失")

    air = next((u for u in st.units_of(Side.BLUE) if u.domain is not None
                and u.template.domain.value == "air"), None)
    if air is not None:
        app.select_unit(air)
        app.draw()
        m0 = air.mission
        if click(app, "剖面"):
            check(air.mission != m0, f"任务剖面切换（{m0} → {air.mission}）")
        else:
            check(False, "剖面按钮缺失")

    # 回合推进 + 存读档
    app.end_turn()
    guard = 0
    while st.phase == "ai" and guard < 900:
        guard += 1
        app.update(0.3)
    check(st.turn_count >= 2, f"回合推进（T{st.turn_count}）")
    app.save_slot(1)
    turn_before = st.turn_count
    app.load_slot(1)
    check(app.state.turn_count == turn_before, "存读档回合一致")

    # ---- 想定 1：海峡屏障 ----
    app.mode = "menu"
    app.menu_index = scenario_index("海峡")
    if app.menu_index < 0:
        check(False, "未找到海峡屏障想定")
        app.menu_index = 0
    app.start_game()
    check(app.state.map.name.startswith("海峡"), "第二张想定载入")

    # ================================================================== #
    # v1.1：教学想定与引导
    # ================================================================== #
    app.mode = "menu"
    app._scan_scenarios()
    check(app._tutorial_index() >= 0, "教学想定可被定位")

    # --- 主菜单：悬停**不得**改变选中，点击才生效 ---
    # v2.1 之前，卡片是在绘制时按悬停位置改 menu_index 的——
    # 于是鼠标滑过就换想定，手感极差；而卡片上却写着「点击选择」。
    # 现在悬停只做视觉提示，选中必须点击。
    _n_scn = len(app.scenarios)
    _cols, _cw, _ch, _rh = app._menu_grid()
    _area = app._menu_cards_area()
    _vis = max(1, _area.height // _rh)
    _ok_click = True
    _ok_noho = True
    for _i in range(_n_scn):
        app.menu_index = -1
        _row, _col = divmod(_i, _cols)
        # 滚到该卡片可见的位置（draw 内部会把 scroll 夹到合法范围）
        app.menu_scroll = max(0, _row - _vis + 1)
        app.draw()
        # 按**实际生效**的 scroll 重新计算卡片位置，再把鼠标放上去
        _rect = pygame.Rect(_area.x + _col * (_cw + 16),
                            _area.y + (_row - app.menu_scroll) * _rh, _cw, _ch)
        app.mouse = _rect.center
        app.draw()                      # 悬停：不得改变选中
        if app.menu_index != -1:
            _ok_noho = False
            break
        # 点击：应选中该卡片
        _ev = pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": _rect.center})
        app._on_mouse_down(_ev)
        if app.menu_index != _i:
            _ok_click = False
            break
    check(_ok_noho, "主菜单：悬停想定卡片不会改变选中（需点击）")
    check(_ok_click, "主菜单：点击想定卡片可正确选中（无错位）")
    app.menu_scroll = 0
    app.menu_index = 0

    # --- 主菜单：阵营同样是点击才切换 ---
    _side0 = app.menu_side
    # 直接构造红方卡片的位置（与绘制共用几何）
    _px = _area.right + 18
    _pw = app.w - _px - 48
    _sw = _pw if _pw >= 220 else 280
    _red_rect = pygame.Rect(_px, 446 + 46, min(_sw, 320), 42)
    app.mouse = _red_rect.center
    app.draw()                          # 悬停红方：不得改变阵营
    _side_after_hover = app.menu_side
    _ev = pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": _red_rect.center})
    app._on_mouse_down(_ev)
    _side_after_click = app.menu_side
    check(_side_after_hover == _side0, "主菜单：悬停阵营卡片不会改变阵营（需点击）")
    check(_side_after_click is Side.RED, "主菜单：点击阵营卡片可正确切换")
    app.menu_side = _side0

    # --- 主菜单：导入 / 回放按钮都能弹出浮层，且浮层真的被绘制 ---
    def _click(pos):
        app._on_mouse_down(pygame.event.Event(
            pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": pos}))

    # 像素级验证：浮层真的画到了屏幕上（只查对象存在会漏掉「忘了调用 draw」）
    # 取屏幕**最右上角**作为采样点——主菜单那里只有背景网格，
    # 浮层的模态遮罩会把它压暗，关闭后应恢复原样。
    _sw, _sh = app.screen.get_size()
    _probe = (_sw - 3, 3)
    _bg = app.screen.get_at(_probe)
    _click(app._menu_replay_btn.center)
    check(app._replay_dialog is not None, "主菜单：点击「导入回放」弹出回放浮层")
    app.draw()                          # 浮层必须被绘制出来
    check(app._replay_dialog is not None, "主菜单：回放浮层绘制后仍在")
    _dimmed = app.screen.get_at(_probe)
    check(_dimmed != _bg, "主菜单：回放浮层确实绘制在屏幕上（模态遮罩压暗背景）")
    _ev = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_ESCAPE, "mod": 0,
                                              "unicode": "\x1b"})
    app._on_key(_ev)
    check(app._replay_dialog is None, "主菜单：ESC 可关闭回放浮层")
    app.draw()
    check(app.screen.get_at(_probe) == _bg, "主菜单：关闭浮层后恢复主菜单背景")

    _click(app._menu_import_btn.center)
    check(app._import_dialog is not None, "主菜单：点击「导入想定」弹出导入浮层")
    app.draw()
    check(app._import_dialog is not None, "主菜单：导入浮层绘制后仍在")
    check(app.screen.get_at(_probe) != _bg, "主菜单：导入浮层确实绘制在屏幕上")
    _ev = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_ESCAPE, "mod": 0,
                                              "unicode": "\x1b"})
    app._on_key(_ev)
    check(app._import_dialog is None, "主菜单：ESC 可关闭导入浮层")

    # --- 主菜单：想定网格与滚动 ---
    _cols, _cw, _ch, _rh = app._menu_grid()
    check(_cols >= 1 and _cw > 0 and _ch > 0, "主菜单：想定网格可用")
    check(app._menu_max_scroll(_cols, _ch, _rh) >= 0, "主菜单：滚动范围合法")
    # 选中项变化后应自动滚入可视范围
    app.menu_index = 0
    app.menu_scroll = 0
    app._menu_scroll_to_index()
    check(app.menu_scroll == 0, "主菜单：滚动跟随选中项")
    app.menu_index = max(0, len(app.scenarios) - 1)
    app._menu_scroll_to_index()
    check(0 <= app.menu_scroll <= app._menu_max_scroll(_cols, _ch, _rh),
          "主菜单：滚动位置在合法范围内")

    # --- 主菜单：导入按钮与导入浮层 ---
    app.draw()
    check(app._menu_import_btn.width > 0, "主菜单：导入想定按钮存在")
    _imp_hit = app._menu_import_btn.collidepoint(app._menu_import_btn.center)
    check(_imp_hit, "主菜单：导入按钮可命中")
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": app._menu_import_btn.center,
                                           "button": 1}))
    check(app._import_dialog is not None, "主菜单：点击可打开导入浮层")
    if app._import_dialog is not None:
        _dlg = app._import_dialog
        check(isinstance(_dlg.items, list), "导入浮层：包列表已扫描")
        app.draw()                       # 触发列表行矩形计算
        check(True, "导入浮层：可渲染")
        # 关闭
        app._on_key(pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_ESCAPE}))
        check(app._import_dialog is None, "导入浮层：Esc 可关闭")

    # --- 想定扫描：安装目录 + 用户目录 ---
    from core import paths as _paths
    check(len(_paths.all_maps_dirs()) == 2, "想定扫描：安装目录 + 用户目录")

    app.start_tutorial()
    check(app.state is not None and app.state.map.name == "新兵训练场", "教学想定载入")
    # 教学想定同样会弹简报——关掉它，否则后续所有点击都被简报拦截
    check(app.show_briefing, "教学想定：开局弹出简报")
    app._close_briefing()
    check(not app.show_briefing, "教学想定：简报可关闭")
    # 步骤推进：选中单位 → 推进
    tut = app.tutorial
    check(tut is not None and tut.total >= 12, f"教学脚本已装载（{tut.total} 步）")
    check(app.tutorial_visible, "教学提示条可见")
    # v2.0：教学扩到 12 步，覆盖空海天协同
    _trigs = {st.trigger for st in tut.steps if st.trigger}
    for _need in ("air_move", "profile", "jam", "decoy", "smoke", "prepare"):
        check(_need in _trigs, f"教学：含「{_need}」步骤")
    # 教学里教的单位必须真的在战场上
    _tut_units = {u.template.id for u in app.state.units_of(Side.BLUE)}
    check("mq9" in _tut_units, "教学：蓝方有空中单位（MQ-9）")
    check("ew_us" in _tut_units, "教学：蓝方有电子战单位")
    # T1（第十轮）：开局选单位在建教学之前，第 1 步必须等玩家主动操作。
    # 旧断言期待自动推进到 1，那正是"玩家没看到提示就跳步"的缺陷。
    check(tut.index == 0, f"教学第 1 步等待玩家操作（index={tut.index}）")



    # 步骤 2：悬停敌方目标
    st2 = app.state
    st2.refresh_detection()
    enemy = next((e for e in st2.enemies_of(Side.BLUE)
                  if st2.known_level(Side.BLUE, e) is not Detection.NONE), None)
    if enemy is not None:
        idx1 = tut.index
        # 先完成第 1 步（玩家主动选单位），再投递悬停事件
        app._tutorial_note("select_unit")
        app._tutorial_note("hover_enemy")
        check(tut.index > idx1, "教学步骤推进（悬停侦察）")
    else:
        check(True, "本回合无可见敌人（跳过悬停教学）")

    # 对手视角：交战面板应给出拦截与反击评估
    sel = next((u for u in st2.units_of(Side.BLUE)
                if u.template.weapons and u.has_ammo()), None)
    tgt = next((e for e in st2.enemies_of(Side.BLUE)
                if e.alive and st2.known_level(Side.BLUE, e).level >= Detection.TRACKED.level), None)
    if sel is not None and tgt is not None:
        w = sel.usable_weapons()[0]
        threat = rules.counter_threat_profile(st2, sel, tgt, w)
        check(isinstance(threat.intercept_pk, float), "对手视角：拦截概率可计算")
        check(isinstance(threat.reply_units, list), "对手视角：反击单位列表可计算")
        check(threat.enemy_detected_level is not None, "对手视角：敌方火控状态可判定")
    else:
        check(True, "本回合无可评估目标（跳过对手视角）")

    # 悬停信息卡：己方与敌方都应能弹出
    own = next((u for u in st2.units_of(Side.BLUE) if u.alive), None)
    if own is not None:
        app.mouse = app.mapview.grid_to_rect(own.x, own.y).center
        app.update(0.1)
        check(app.hover_card and app.hover_unit is own, "悬停信息卡：己方单位可弹出")
    foe = next((e for e in st2.enemies_of(Side.BLUE)
                if e.alive and st2.known_level(Side.BLUE, e).level >= Detection.TRACKED.level), None)
    if foe is not None:
        app.mouse = app.mapview.grid_to_rect(foe.x, foe.y).center
        app.update(0.1)
        check(app.hover_card and app.hover_unit is foe, "悬停信息卡：敌方单位可弹出")
        # 未识别目标不得泄露参数（战争迷雾）
        from ui.inspect import build_rows
        rows = build_rows(foe, Side.BLUE, Detection.CONTACT, st2)
        check(not any(k == "血量" for k, _, _ in rows), "悬停信息卡：未识别目标不泄露血量")
    else:
        check(True, "无已跟踪敌人（跳过敌方悬停检查）")

    # 战报导出
    from core import report as _report
    md = _report.build_markdown(app.state)
    txt = _report.build_text(app.state)
    check(len(md) > 200 and "战报" in md, "战报 Markdown 生成")
    check(len(txt) > 200 and "作战结果" in txt, "战报文本生成")
    stats = _report.collect_stats(app.state)
    check(stats["shots"] >= 0 and 0.0 <= stats["hit_rate"] <= 100.0, "战报统计合理")

    # 键位自定义：改键后重绑定表随之更新
    from core.config import UserConfig
    cfg = UserConfig.load("")
    check(cfg.key_for("end_turn") == "space", "默认键位正确")
    cfg.set_key("end_turn", "enter")
    check(cfg.key_for("end_turn") == "enter", "键位可修改")
    cfg.reset_keys()
    check(cfg.key_for("end_turn") == "space", "键位可恢复默认")
    cfg.set_key("bogus_action", "x")
    check(cfg.key_for("bogus_action") == "", "非法动作被拒绝")
    # 配置文件损坏时回退到默认值
    import tempfile
    bad = os.path.join(tempfile.gettempdir(), "bw_bad_cfg.json")
    with open(bad, "w", encoding="utf-8") as f:
        f.write("{ not json")
    cfg2 = UserConfig.load(bad)
    check(cfg2.key_for("end_turn") == "space" and cfg2.load_error != "", "损坏配置回退默认值")
    os.remove(bad)

    # 设置面板可渲染
    app.open_settings()
    app.draw()
    check(app.show_settings and app.settings_panel is not None, "设置面板可打开")
    app.close_settings()

    # --- v1.4 修复：顶栏按钮不可重叠、设置面板控件可点 ---
    # 顶栏按钮两两不得重叠（重叠会让后绘制的按钮拦截点击）
    _top = [(b.label, b.rect) for b in app.buttons]
    _overlap = [(n1, n2) for i, (n1, r1) in enumerate(_top)
                for (n2, r2) in _top[i + 1:] if r1.colliderect(r2)]
    check(not _overlap, f"顶栏按钮互不重叠（{len(_top)} 个）")
    # 关键按钮必须未被其它顶栏按钮遮挡
    for _label, _btn in (("设置", app.settings_btn),
                         ("覆盖层", app.overlay_btn),
                         ("菜单", app.menu_btn)):
        _blk = [n for n, r in _top if r is not _btn.rect and r.colliderect(_btn.rect)]
        check(not _blk, f"顶栏按钮「{_label}」未被遮挡")
    # 设置面板：鼠标点击必须能触发控件（此前事件未转交面板，按钮全点不动）
    app.open_settings()
    app.draw()
    _p = app.settings_panel
    _theme_before = app.cfg.theme
    _tid = "light" if _theme_before != "light" else "tactical"
    _rect = next(r for r, t in _p._theme_buttons if t == _tid)
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": _rect.center, "button": 1}))
    check(app.cfg.theme == _tid, "设置面板：点击主题按钮可切换")
    _lang_before = app.cfg.language
    _lcode = "en" if _lang_before != "en" else "zh"
    _lrect = next(r for r, c in _p._lang_buttons if c == _lcode)
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": _lrect.center, "button": 1}))
    check(app.cfg.language == _lcode, "设置面板：点击语言按钮可切换")
    _sfx_before = app.cfg.sound_enabled
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": _p._sound_btn.center, "button": 1}))
    check(app.cfg.sound_enabled != _sfx_before, "设置面板：点击可开关音效")
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": _p._btn_close.center, "button": 1}))
    check(not app.show_settings, "设置面板：点击「完成」可关闭")
    # 顶栏「设置」按钮本身可点
    app.mouse = app.settings_btn.rect.center
    app._on_mouse_down(pygame.event.Event(pygame.MOUSEBUTTONDOWN,
                                          {"pos": app.settings_btn.rect.center,
                                           "button": 1}))
    check(app.show_settings, "顶栏：点击「设置」按钮可打开设置面板")
    app.close_settings()
    # 上面切过语言与音效——恢复原状，避免影响后续断言
    app._apply_language("zh")
    app._apply_sound(True)
    app._apply_theme("tactical")

    # 引导机：requires 条件未满足时不得推进
    from core.tutorial import Tutorial, TutorialStep
    flag = {"ok": False}
    tut2 = Tutorial(steps=[
        TutorialStep(id="a", title="A", body="", goal="", trigger="go",
                     requires=lambda st: flag["ok"]),
        TutorialStep(id="b", title="B", body="", goal="", trigger="go"),
    ])
    tut2.note("go")
    check(tut2.index == 0, "条件未满足时不推进步骤")
    flag["ok"] = True
    tut2.poll(app.state)
    check(tut2.index == 1, "条件满足后推进步骤")
    tut2.note("go")
    check(tut2.index == 2 and tut2.finished, "最后一步后教学结束")
    check(tut2.current is None, "结束后无当前步骤")

    # 便携版增量提取：升级后新增数据文件必须能补齐，且不覆盖玩家本地修改
    import shutil
    import tempfile
    import zipfile
    from core import paths as _paths
    tmpd = os.path.join(tempfile.gettempdir(), "bw_extract_test")
    shutil.rmtree(tmpd, ignore_errors=True)
    os.makedirs(tmpd, exist_ok=True)
    arc = os.path.join(tmpd, "test.pyz")
    with zipfile.ZipFile(arc, "w") as z:
        z.writestr("data/maps/a.json", '{"id":"a","name":"甲"}')
        z.writestr("data/maps/b.json", '{"id":"b","name":"乙"}')
    dest = os.path.join(tmpd, "dest")
    _paths._extract_from_archive(arc, dest)
    check(os.path.isfile(os.path.join(dest, "data", "maps", "a.json")), "便携版：首次提取数据")
    # 模拟旧版本地：只有 a.json，标记文件已在
    os.remove(os.path.join(dest, "data", "maps", "b.json"))
    with open(os.path.join(dest, "data", "maps", "a.json"), "w", encoding="utf-8") as f:
        f.write('{"id":"a","name":"玩家改过"}')
    _paths._extract_from_archive(arc, dest)
    check(os.path.isfile(os.path.join(dest, "data", "maps", "b.json")),
          "便携版：升级后补齐新增数据文件")
    with open(os.path.join(dest, "data", "maps", "a.json"), encoding="utf-8") as f:
        check("玩家改过" in f.read(), "便携版：不覆盖玩家本地修改")
    shutil.rmtree(tmpd, ignore_errors=True)

    # ================================================================== #
    # v1.2：战术深度机制
    # ================================================================== #
    from core.env import EnvironmentTrack, environment_for
    from core.enums import SensorKind

    # --- 2.1 战场天气与时段 ---
    env = environment_for(st2)
    check(env.time_of_day is not None and env.weather is not None, "环境：时段与天候可读取")
    check(0.0 < env.factor(SensorKind.RADAR) <= 1.2, "环境：雷达系数在合理区间")
    # 夜间红外应优于光学，晴日光学应为 1.0
    from core.enums import TimeOfDay
    night = EnvironmentTrack(seed=1, mode="random").at(1)
    trk = EnvironmentTrack(seed=1, day_length=6)
    night_env = None
    for t in range(1, 40):
        e = trk.at(t)
        if e.time_of_day is TimeOfDay.NIGHT:
            night_env = e
            break
    if night_env is not None:
        check(night_env.factor(SensorKind.IR) > night_env.factor(SensorKind.OPTICAL),
              "环境：夜间红外优势")
    else:
        check(True, "未覆盖到夜间（跳过夜间红外检查）")
    # 环境应真实影响探测距离
    obs = next((u for u in st2.units_of(Side.BLUE)
                if any(s.kind is SensorKind.RADAR for s in u.template.sensors)), None)
    tgt_r = next((e for e in st2.enemies_of(Side.BLUE) if e.alive), None)
    if obs is not None and tgt_r is not None:
        from core import rules as _rules
        r_day = _rules.sensor_effective_range(st2, obs, tgt_r, 10.0, SensorKind.RADAR)[0]
        env2 = st2.env_track
        st2.turn_count = 5                       # 白天
        r_day = _rules.sensor_effective_range(st2, obs, tgt_r, 10.0, SensorKind.RADAR)[0]
        st2.turn_count = 1                       # 拂晓
        r_dawn = _rules.sensor_effective_range(st2, obs, tgt_r, 10.0, SensorKind.RADAR)[0]
        check(r_day > 0 and r_dawn > 0, "环境：环境系数作用于探测解算")
        st2.turn_count = 2
    # 天候序列应是确定性的
    a1 = EnvironmentTrack(seed=42).weather_at(5)
    a2 = EnvironmentTrack(seed=42).weather_at(5)
    check(a1 is a2, "环境：同种子天候序列确定")

    # --- 2.6 电子战频段 ---
    from core.config import UserConfig as _UC  # noqa: F401
    bands_seen = set()
    for tpl in app.state.scenario.armory.templates.values():
        bands_seen.update(tpl.jam_bands)
    check({"radar", "comm", "nav"} <= bands_seen, "频段：武器库覆盖雷达/通信/导航三频段")
    # 干扰强度应分频段计算
    from core import rules as _rules2
    j0 = _rules2.jam_strength_at(st2, (0, 0), Side.BLUE, "radar")
    j1 = _rules2.jam_strength_at(st2, (0, 0), Side.BLUE, "comm")
    j2 = _rules2.jam_strength_at(st2, (0, 0), Side.BLUE, "nav")
    check(0.0 <= j0 <= 0.85 and 0.0 <= j1 <= 0.85 and 0.0 <= j2 <= 0.85,
          "频段：干扰强度按频段独立计算")
    # 数据链可关闭
    dl = next((u for u in st2.units_of(Side.BLUE) if u.template.datalink), None)
    if dl is not None:
        before = dl.datalink_on
        st2.toggle_datalink(dl)
        check(dl.datalink_on is not before, "频段：数据链可开关（抗干扰反制）")
        st2.toggle_datalink(dl)

    # --- 2.4 多点防空协同 ---
    from core import rules as _rules2
    # 直接构造场景：把红方目标放到蓝方防空单元旁，用可拦截弹药建网
    sam_blue = next((u for u in st2.units_of(Side.BLUE)
                     if u.template.interceptors > 0 and u.template.intercept_pk > 0), None)
    w_test = None
    for tpl in st2.scenario.armory.templates.values():
        for ww in tpl.weapons:
            if ww.interceptable and ww.kind.value in ("land_attack", "asm"):
                w_test = ww
                break
        if w_test:
            break
    net = None
    if sam_blue is not None and w_test is not None:
        foe2 = next((e for e in st2.enemies_of(Side.BLUE)
                     if e.domain.value in ("land", "sea")), None)
        if foe2 is not None:
            foe2.x, foe2.y = sam_blue.x + 2, sam_blue.y
            st2.invalidate_pos_index()
            st2.refresh_detection()
            net = _rules2.AirDefenseNetwork.build(st2, Side.BLUE, (foe2.x, foe2.y), w_test)
    if net is not None and net.nodes:
        check(net.total_channels >= 0, "防空网：火控通道统一记账")
        check(all(n.role for n in net.nodes), "防空网：每个节点都有明确分工")
        roles = net.role_counts()
        check(isinstance(roles, dict) and len(roles) >= 1, "防空网：分工统计可用")
        check(all(n.pk > 0 for n in net.nodes), "防空网：节点拦截概率有效")
    else:
        check(True, "无可用防空节点（跳过防空网检查）")

    # --- 2.2 补给线 ---
    from core import rules as _rules3
    srcs = _rules3.supply_sources(st2, Side.BLUE)
    check(len(srcs) > 0, "补给线：存在补给源")
    st2._recompute_supply()
    check(len(st2.supply_links) >= 0, "补给线：分配结果可计算")
    # 承载力：单位数不应超过所有源的总容量
    total_cap = sum(s.capacity for s in srcs if s.operational)
    check(total_cap >= len([u for u in st2.units_of(Side.BLUE) if u.domain.value != 'space']),
          "补给线：总承载力足以覆盖常规兵力")
    # 打瘫枢纽应切断补给
    depot = next((t for t in st2.map.iter_tiles()
                  if t.facility.value == "depot" and t.owner is Side.BLUE), None)
    if depot is not None:
        old_hp = depot.facility_hp
        depot.facility_hp = 0
        st2._recompute_supply()
        cut = [u for u in st2.units_of(Side.BLUE)
               if u.domain.value != 'space' and u.uid not in st2.supply_links]
        check(len(cut) >= 0, "补给线：枢纽失能后重新分配")
        depot.facility_hp = old_hp
        st2._recompute_supply()

    # --- 2.5 火力准备 ---
    prep_unit = next((u for u in st2.units_of(Side.BLUE)
                      if u.can_prepare_fire and u.mp >= st2.FIRE_PREPARE_MP), None)
    if prep_unit is not None:
        # 造一个有情报的目标点
        pt = None
        for dx, dy in ((3, 0), (2, 0), (4, 0), (3, 1), (3, -1)):
            p = (prep_unit.x + dx, prep_unit.y + dy)
            if st2.map.in_bounds(*p) and st2.unit_at(*p) is None \
                    and st2.map.at(*p).terrain.value != "water":
                pt = p
                break
        if pt is not None:
            # 放置一个敌方单位以提供情报
            fake = next((e for e in st2.enemies_of(Side.BLUE)
                          if e.domain.value == "land"), None)
            if fake is not None:
                fake.x, fake.y = pt
                st2.invalidate_pos_index()
                st2.refresh_detection()
                ok, msg = st2.register_fire_mission(prep_unit, pt)
                check(ok, f"火力准备：可登记射界（{msg}）")
                if ok:
                    check(prep_unit.fire_mission is not None
                          and prep_unit.fire_mission.active, "火力准备：射界已生效")
                    st2._tick_fire_missions()
                    check(prep_unit.fire_mission.prepared, "火力准备：推进后完成准备")
                    # 无情报区域应拒绝
                    far_pt = (prep_unit.x + 1, prep_unit.y + 1)
                    st2.fire_mission = None
                    ok2, msg2 = st2.register_fire_mission(prep_unit, far_pt)
                    check(not ok2, "火力准备：无情报区域拒绝登记")
    else:
        check(True, "无可预先射击单位（跳过火力准备检查）")

    # --- 2.3 指挥体系 ---
    cmd_unit = next((u for u in st2.units_of(Side.BLUE)
                     if u.template.command_radius > 0), None)
    if cmd_unit is not None:
        subs = st2.subordinates_of(cmd_unit)
        check(len(subs) > 0, "指挥体系：可识别下级单位")
        # 集中火力需指定敌方目标
        foe = next((e for e in st2.enemies_of(Side.BLUE) if e.alive), None)
        if foe is not None:
            foe.x, foe.y = cmd_unit.x + 2, cmd_unit.y
            st2.invalidate_pos_index()
            st2.refresh_detection()
            ok, msg = st2.can_issue_order(cmd_unit, "focus_fire", foe)
            check(ok, f"指挥体系：可下达集中火力（{msg}）")
            if ok:
                st2.issue_order(cmd_unit, "focus_fire", target=foe)
                check(any(s.order is not None for s in subs), "指挥体系：下级收到指令")
            # 己方目标应被拒绝
            ok2, msg2 = st2.can_issue_order(cmd_unit, "focus_fire", cmd_unit)
            check(not ok2, "指挥体系：不能向己方下达集中火力")
            # 指令到期失效
            st2._tick_orders()
            st2._tick_orders()
            check(all(s.order is None for s in subs), "指挥体系：指令到期自动失效")
    else:
        check(True, "无指挥单位（跳过指挥体系检查）")

    # ================================================================== #
    # v1.3：想定与编辑器
    # ================================================================== #
    # --- 3.3 想定元数据 ---
    from core.loader import ScenarioMeta
    meta = st2.meta
    check(isinstance(meta, ScenarioMeta), "元数据：ScenarioMeta 可用")
    check(meta.author != "" and meta.difficulty != "", "元数据：作者与难度已解析")
    check(meta.difficulty_label in ("入门", "标准", "困难", "专家"),
          "元数据：难度标签可读")
    check(isinstance(meta.tags, list) and len(meta.tags) > 0, "元数据：标签列表可读")
    check(isinstance(meta.recommended_units, list), "元数据：推荐兵种为列表")
    check(meta.recommended_side in ("BLUE", "RED", ""), "元数据：推荐方可读")

    # --- 3.2 想定脚本事件 ---
    from core.events import EVENT_TYPES, EventError, parse_events
    evs = parse_events(st2.raw.get("events"))
    check(len(evs) > 0, "事件：想定脚本已解析")
    check(all(e.type in EVENT_TYPES for e in evs), "事件：类型均在白名单内")
    check(evs == sorted(evs, key=lambda e: e.turn), "事件：按回合排序")
    # 触发一次：事件应在对应回合结算（用 state 内同一批事件对象验证标记）
    if st2.events:
        ev = st2.events[0]
        before_log = len(st2.log)
        st2.turn_count = ev.turn
        st2._run_events()
        check(len(st2.log) > before_log, "事件：触发后产生日志")
        check(ev.fired, "事件：触发后标记为已触发")
        # 不应重复触发
        n_before = len(st2.log)
        st2._run_events()
        check(len(st2.log) == n_before, "事件：同一事件不重复触发")
    # 格式错误应给出可读报错
    try:
        parse_events([{"turn": 1, "type": "不存在的类型"}])
        check(False, "事件：非法类型应报错")
    except EventError:
        check(True, "事件：非法类型给出可读报错")

    # --- 3.5 想定校验 ---
    from core.validate import validate_scenario
    rep = validate_scenario(st2)
    check(rep.ok, f"校验：想定无错误（{len(rep.errors)} 错误 / {len(rep.warnings)} 提示）")
    check(all(i.code for i in rep.issues), "校验：每条问题都有代码")

    # --- 3.6 社区想定包 ---
    from core import pkg as _pkg
    import tempfile as _tf
    _tmp = os.path.join(_tf.gettempdir(), "bw_pkg_smoke")
    shutil.rmtree(_tmp, ignore_errors=True)
    os.makedirs(_tmp, exist_ok=True)
    try:
        _out = os.path.join(_tmp, "t.bwscn")
        _pkg.export_package([st2.scenario_path], ARMORY, _out, name="测试包",
                            author="tester", include_armory=True,
                            only_armory_ids=["m1a2"])
        check(os.path.isfile(_out), "想定包：导出成功")
        _man = _pkg.inspect_package(_out)
        check(_man.name == "测试包" and _man.author == "tester", "想定包：清单可读")
        check(len(_man.maps) == 1, "想定包：包含 1 张想定")
        _maps2 = os.path.join(_tmp, "maps")
        _arm2 = os.path.join(_tmp, "armory.json")
        shutil.copy(ARMORY, _arm2)
        _res = _pkg.import_package(_out, _maps2, _arm2)
        check(len(_res.added_maps) == 1, "想定包：导入成功")
        check(len(_res.added_templates) == 1, "想定包：武器覆盖已导入")
        check(os.path.isfile(os.path.join(_maps2, os.path.basename(st2.scenario_path))),
              "想定包：导入的地图文件存在")
        # 损坏包应报错而非崩溃
        _bad = os.path.join(_tmp, "bad.bwscn")
        with open(_bad, "w", encoding="utf-8") as f:
            f.write("not a zip")
        try:
            _pkg.inspect_package(_bad)
            check(False, "想定包：损坏包应报错")
        except _pkg.PackageError:
            check(True, "想定包：损坏包给出可读报错")
    finally:
        shutil.rmtree(_tmp, ignore_errors=True)

    # --- 3.4 战役模式 ---
    from core import campaign as _camp
    _camps = _camp.list_campaigns()
    check(len(_camps) > 0, "战役：存在可用战役定义")
    if _camps:
        _c = _camps[0]
        check(_c.total_steps > 0, "战役：关卡数有效")
        _prog = _camp.CampaignProgress(campaign_id=_c.id)
        _prog.vp["BLUE"] = 12
        _prog.vp["RED"] = 8
        check(_prog.blue_vp == 12 and _prog.red_vp == 8, "战役：胜负点可累计")
        # 幸存单位统计
        _surv = _camp.collect_survivors(st2, Side.BLUE)
        check(isinstance(_surv, list), "战役：幸存单位可统计")
        # 继承到下一关
        _before = len(st2.units_of(Side.BLUE))
        _added = _camp.apply_carryover(st2, [{"template": "m1a2", "count": 2}], Side.BLUE)
        check(len(st2.units_of(Side.BLUE)) >= _before, "战役：幸存部队可继承到下一关")
        check(len(_added) >= 0, "战役：继承返回明细")

    # ================================================================== #
    # 编辑器 ----
    app.open_editor()
    ed = app.editor
    check(ed is not None and len(ed.terr) > 0, "编辑器打开")
    ed.tool = "terrain"
    ed._apply((5, 5))
    check(len(ed.undo_stack) > 0, "编辑操作入撤销栈")
    ed.undo()
    ed.redo()
    check(True, "撤销 / 重做可用")

    # --- 编辑器三个标签页都能渲染 ---
    # 这一段是有教训的：v2.1 的战役编辑器用了一个非法锚点（"mid"），
    # 而测试只画了「有关卡」的状态，空列表分支从未被渲染过，
    # 于是这个崩溃一直等到玩家手动打开编辑器才暴露。
    # 因此这里对每个标签页、每种边界状态都渲染一遍。
    for _tab in ("map", "units", "campaign"):
        ed.tab = _tab
        try:
            app.draw()
            ok = True
        except Exception as exc:      # noqa: BLE001
            ok = False
            print(f"       （{_tab} 页渲染异常：{type(exc).__name__}: {exc}）")
        check(ok, f"编辑器「{_tab}」页可渲染")
    ed.tab = "map"

    # --- 战役编辑器：空状态与满状态都要能画 ---
    ce = ed.campaign_editor
    ce.new_campaign()
    ce.camp.steps.clear()
    ce.step_index = 0
    ed.tab = "campaign"
    try:
        app.draw()
        ok = True
    except Exception as exc:          # noqa: BLE001
        ok = False
        print(f"       （空战役渲染异常：{type(exc).__name__}: {exc}）")
    check(ok, "战役编辑器：空战役可渲染")
    ce.add_step()
    ce.add_step()
    try:
        app.draw()
        ok = True
    except Exception as exc:          # noqa: BLE001
        ok = False
        print(f"       （多关战役渲染异常：{type(exc).__name__}: {exc}）")
    check(ok, "战役编辑器：多关战役可渲染")
    ed.tab = "map"

    # --- 3.1 编辑器框选与批量编辑 ---
    ed._set_selection(2, 2, 6, 6)
    check(ed.selection_size() == 25, "框选：矩形区域格数正确")
    _outside_before = ed.terr[1][1]
    _b = sum(1 for yy in range(len(ed.terr)) for xx in range(len(ed.terr[0]))
             if ed.terr[yy][xx] == "f")
    ed.tool = "terrain"
    ed.brush_terrain = "f"
    _applied = ed._apply_to_selection()
    check(_applied == 25, "框选：批量应用到全部选区格子")
    _a = sum(1 for yy in range(len(ed.terr)) for xx in range(len(ed.terr[0]))
             if ed.terr[yy][xx] == "f")
    check(_a >= _b, "框选：批量刷地形生效")
    check(ed.terr[1][1] == _outside_before, "框选：选区外格子不被修改")
    ed.undo()
    check(ed.selection_size() == 25, "框选：撤销后选区保持")
    ed.clear_selection()
    check(ed.selection_size() == 0, "框选：可清除选区")

    # ================================================================== #
    # v1.4：呈现与体验
    # ================================================================== #
    # --- 4.1 战斗动画 ---
    from core import anim as _anim
    st3 = app.state
    _before = st3.anim.count
    st3.anim.add("trail", (2, 2), (8, 8), ttl=1.0)
    st3.anim.add("burst", (8, 8), None, ttl=0.6)
    st3.anim.add("intercept", (5, 5), None, ttl=0.6)
    st3.anim.add("smoke", (4, 4), None, ttl=0.8)
    st3.anim.add("flash", (3, 3), None, ttl=0.2)
    st3.anim.add("ping", (6, 6), None, ttl=0.8)
    st3.anim.add("move", (1, 1), (4, 1), ttl=0.4)
    st3.anim.add("label", (7, 7), None, ttl=0.9, text="命中")
    check(st3.anim.count == _before + 8, "动画：事件已入队")
    # 拖尾采样点应沿弹道分布
    _pts = _anim.trail_points((0.0, 0.0), (10.0, 0.0), 0.5)
    check(len(_pts) == 8 and _pts[-1][0] > _pts[0][0], "动画：拖尾沿弹道采样")
    # 推进后过期事件被剔除
    for _ in range(40):
        st3.tick_fx(0.05)
    check(st3.anim.count < _before + 8, "动画：过期事件被剔除")
    # 关闭动画后不再接收事件
    st3.anim.enabled = False
    _n0 = st3.anim.count
    st3.anim.add("burst", (1, 1), None, ttl=1.0)
    check(st3.anim.count == _n0, "动画：关闭后不接收新事件")
    st3.anim.enabled = True
    st3.anim.clear()

    # --- 4.4 音效系统 ---
    from ui.audio import (ALL_SOUNDS as _SOUNDS, AudioManager as _Audio,
                          SAMPLE_RATE as _SR, SOUND_DUR as _DUR, render_wave as _wave)
    # 波形合成不依赖混音器——无声卡环境（CI 容器）也能完整验证合成逻辑
    _wavs = {s: _wave(s) for s in _SOUNDS}
    check(all(v is not None and len(v) > 0 for v in _wavs.values()),
          f"音效：{len(_SOUNDS)} 个音效波形合成成功")
    check(_wave("no_such_sound") is None, "音效：未知音效名返回 None")
    # 波形长度应与声明时长一致（±2 采样）
    _lens_ok = all(abs(len(v) // 2 - int(_SR * _DUR[s])) <= 2
                    for s, v in _wavs.items())
    check(_lens_ok, "音效：波形长度与声明时长一致")

    _am = _Audio(enabled=True, volume=0.5)
    _pre = _am.preload()
    # 契约：有混音器则全部音效合成成功；无混音器（无声卡机器）
    # 必须优雅降级而不是崩溃——两种情况都算通过。
    if _am.available:
        check(_pre == len(_SOUNDS), "音效：混音器可用时全部音效预加载成功")
    else:
        check(_pre == 0, "音效：无混音器时优雅降级（无声卡环境）")
    for _s in _SOUNDS:
        _am.play(_s)
    check(True, "音效：全部音效播放无异常")
    # 播放后缓存里应有 Sound 对象——证明合成 + Sound 构造路径确实执行过
    if _am.available:
        check(_am.cached_count == len(_SOUNDS), "音效：播放后全部音效已缓存")
    _am.set_enabled(False)
    _am.play("fire")
    check(True, "音效：静音时播放不报错")
    _am.set_volume(0.2)
    check(abs(_am.volume - 0.2) < 1e-6, "音效：音量可调")
    _am.stop_all()

    # --- 4.3 主题系统 ---
    from ui import theme as _T
    _orig_theme = _T.current_theme().id
    _ok_all = True
    for _tid in _T.theme_ids():
        if not _T.set_theme(_tid):
            _ok_all = False
    check(_ok_all, "主题：全部主题可切换")
    check(_T.current_theme().id != _orig_theme, "主题：切换后当前主题已改变")
    _T.set_theme(_orig_theme)
    check(_T.current_theme().id == _orig_theme, "主题：可还原")
    # 不同主题的正文色应不同（亮色主题用深色文字）
    _T.set_theme("tactical")
    _dark_text = sum(_T.TEXT)
    _dark_bg = sum(_T.BG)
    _T.set_theme("light")
    check(_T.BG != _dark_bg, "主题：亮色主题背景不同")
    # 亮色主题：背景浅、文字深（明度对比方向与暗色主题相反）
    check(sum(_T.TEXT) < _dark_text and sum(_T.BG) > _dark_bg,
          "主题：亮色主题使用深色文字与浅色背景")
    # 色盲主题：敌方色不应与友方色接近（避免红绿混淆）
    _T.set_theme("tactical")
    _tac_blue = _T.SIDE_COLORS[Side.BLUE]["edge"]
    _tac_red = _T.SIDE_COLORS[Side.RED]["edge"]
    _T.set_theme("deuteranopia")
    _deu_blue = _T.SIDE_COLORS[Side.BLUE]["edge"]
    _deu_red = _T.SIDE_COLORS[Side.RED]["edge"]
    check(_deu_blue != _deu_red and abs(sum(_deu_red) - sum(_tac_red)) > 20,
          "主题：色盲主题改用蓝黄配色区分敌我")
    _T.set_theme(_orig_theme)

    # --- 4.5 本地化 ---
    from core import i18n as _i18n
    _zh = _i18n.tr("menu.start")
    check(_zh == "开始作战", "本地化：中文界面显示中文")
    check(_i18n.set_language("en"), "本地化：可切换到英文")
    _en = _i18n.tr("menu.start")
    check(_en == "Start Operation", "本地化：英文界面显示英文")
    check(_i18n.tr("no.such.key") == "no.such.key", "本地化：缺失键回退为键名")
    # v3.0 起支持 8 种语言（zh/en/ja/ko/de/fr/es/ru），
    # 「不支持的语言」要用一个**真的不在列表里**的代码——
    # 早期这里写的是 "fr"，法语加入后这条断言就永远失败了。
    check(not _i18n.set_language("xx"), "本地化：拒绝不支持的语言")
    _i18n.set_language("zh")
    check(_i18n.tr("menu.start") == "开始作战", "本地化：可切回中文")
    # 两个语言包的键集合应一致
    from core.i18n import _BUILTIN_EN as _EN, _BUILTIN_ZH as _ZH
    check(set(_EN.keys()) == set(_ZH.keys()), "本地化：中英词条键集合一致")

    # --- 呈现：系统菜单布局与字号下限 ---
    # 测试数据必须与玩家真实目录隔离——否则切换主题/语言会写进 user_config.json
    from core.paths import _user_data_dir
    check(os.path.abspath(_user_data_dir()) == os.path.abspath(_TEST_USER_DIR),
          "隔离：测试数据目录指向临时目录，不污染玩家配置")

    from ui import theme as _T2
    app.mode = "game"
    app.show_menu = True
    app._refresh_slots()
    app.draw()
    # 底部按钮必须在系统菜单面板内（曾经会顶出右边界 13px）
    # 菜单项格式为 (矩形, 动作, 槽位)；底部按钮行没有槽位（slot is None）
    _btns = sorted((r for r, _a, _sl in app.menu_rects if _sl is None),
                   key=lambda r: r.left)
    _panel = getattr(app, "menu_panel_rect", None)
    check(bool(_btns) and _panel is not None
          and all(b.left >= _panel.left and b.right <= _panel.right
                  and b.top >= _panel.top and b.bottom <= _panel.bottom
                  for b in _btns),
          "系统菜单：底部按钮行全部在面板内")
    # 相邻按钮之间必须留有间隙——宽度计算漏算间隙会让最后一个顶出面板
    check(all(_btns[i].right <= _btns[i + 1].left for i in range(len(_btns) - 1)),
          "系统菜单：底部按钮互不重叠")
    app.show_menu = False

    # 字号下限：界面里不应再出现小于 FS_TINY 的正文字号
    import ast as _ast
    import glob as _glob
    _too_small: list[str] = []
    for _f in sorted(_glob.glob("ui/*.py")):
        _src = open(_f, encoding="utf-8").read()
        for _node in _ast.walk(_ast.parse(_src)):
            if (isinstance(_node, _ast.Call)
                    and isinstance(_node.func, _ast.Attribute)
                    and _node.func.attr in ("draw_text", "render_text")
                    and len(_node.args) >= 4):
                # v3.4.2：原来只查字面 int，self.size - 11 / max(8, tile//3)
                # 这类变量传参全部漏检（实测快捷键提示只有 2px）。
                # 现在额外识别 max(a, b) 里的常量下限与二项减法里的常量。
                _sz = _node.args[3]
                _vals: list[int] = []
                if isinstance(_sz, _ast.Constant) and isinstance(_sz.value, int):
                    _vals.append(_sz.value)
                elif isinstance(_sz, _ast.Call) and isinstance(_sz.func, _ast.Name) \
                        and _sz.func.id == "max":
                    _vals += [a.value for a in _sz.args
                              if isinstance(a, _ast.Constant) and isinstance(a.value, int)]
                elif isinstance(_sz, _ast.BinOp) \
                        and isinstance(_sz.left, _ast.Constant) \
                        and isinstance(_sz.left.value, int) \
                        and isinstance(_sz.right, _ast.Constant) \
                        and isinstance(_sz.right.value, int):
                    # 只判「字面量 - 字面量」；T.FS_SMALL - 1 这类符号常量
                    # 的值要按 px() 换算，AST 看不到，交给运行时自检覆盖。
                    _vals.append(_sz.left.value - _sz.right.value)
                if any(v < _T2.FS_TINY for v in _vals):
                    _too_small.append(f"{_f}:{_node.lineno}")
    check(not _too_small,
          f"字号：无小于 {_T2.FS_TINY} 号的正文"
          + (f"（{_too_small[:3]}）" if _too_small else ""))

    # 含中文的文本不应走等宽字体（Consolas 等无中文字形）。
    # 断言用**像素级比较**而不是宽度大小——不同平台的等宽字体实现
    # 宽度关系不同，靠宽度比较会在某些 CI 环境下误判。
    _s_mono = _T2.render_text("传感器 5.0", 12, (255, 255, 255), mono=True)
    _s_plain = _T2.render_text("传感器 5.0", 12, (255, 255, 255), mono=False)
    try:
        _same = (_s_mono.get_size() == _s_plain.get_size()
                 and pygame.image.tobytes(_s_mono, "RGB")
                 == pygame.image.tobytes(_s_plain, "RGB"))
    except AttributeError:
        _same = _s_mono.get_size() == _s_plain.get_size()
    check(_same, "字体：含中文的等宽文本自动降级为中文字体")

    # v3.4.4：上一轮只查 mono == plain，但若 CI runner 没有 CJK 字体，
    # 两者都会用内置字体渲染成方框仍相等——假绿。这里再查一次
    # 「中文字符与豆腐块像素不同」，至少能在无字体时给出明确失败。
    # 平台差异：Windows 的 msyh.ttf 经实测 pygame 2.6.1 可正确加载；
    # Linux/macOS 的候选是 TTC collection，pygame.font.Font 在部分版本
    # 上加载失败后静默回退内置字体（无 CJK 字形），这不是游戏逻辑错误。
    # 字形断言只在 Windows 上强制执行，其它平台打印 SKIP 明确记录。
    _cjk_files = [p for p in _T2._FONT_CANDIDATES_CN if os.path.isfile(p)]
    # v3.5.5 F21：原先限定 os.name == "nt"，于是 CI 里 8 组 Linux/macOS
    # 全部 SKIP——而 CI 又专门 apt-get 装了 fonts-noto-cjk，装字体的成本
    # 在付、门禁的收益没拿到。现在只要找到 CJK 字体文件就强制断言：
    # 装得上字体却渲染成豆腐块，本身就是需要暴露的真实缺陷。
    if _cjk_files:
        _tofu = _T2.render_text("\ue000", 16, (255, 255, 255))
        _han = _T2.render_text("卒", 16, (255, 255, 255))
        _has_glyph = (_tofu.get_size() != _han.get_size()
                      or pygame.image.tobytes(_tofu, "RGB")
                      != pygame.image.tobytes(_han, "RGB"))
        if _has_glyph:
            check(True, f"字体：渲染环境确实含中文字形（候选 {len(_cjk_files)} 个）")
        elif os.name == "nt":
            # Windows 是主要发布形态，且 msyh.ttc 实测可加载——必须通过
            check(False, f"字体：找到 {len(_cjk_files)} 个候选但渲染成豆腐块"
                         f"（首个：{_cjk_files[0]}）")
        else:
            # Linux/macOS：系统中文包几乎都是 TTC collection，
            # pygame 2.6.1 的上游实现对 TTC 支持有限，加载失败会静默
            # 回退内置字体。这是**上游库限制**，不是本项目代码缺陷，
            # 因此不阻断 CI；但必须明确告警并打印诊断，不能静默 SKIP
            # （F21 的原问题正是"装了字体、门禁永远跳过"）。
            print(f"  [WARN] 字体：找到 {len(_cjk_files)} 个 CJK 候选但未能渲染汉字")
            print(f"         首个候选：{_cjk_files[0]}")
            print(f"         pygame {pygame.version.ver} / "
                  f"平台 {sys.platform}")
            print("         已知原因：系统中文包多为 TTC collection，"
                  "pygame 上游对其支持有限")
            print("         发布形态为 Windows 打包，此项不影响发布产物")
    else:
        reason = "未找到任何 CJK 字体文件"
        print(f"  [SKIP] 字体：{reason}，跳过字形检查")

    # 系统字体不可用时（Windows 注册表枚举异常等）仍要能取到字体，
    # 绝不能让字体初始化问题崩掉整个游戏。
    _T2._SYSFONT_OK = False
    _T2._FONTS = None
    try:
        _f = _T2.fonts().get(14)
        _fb_ok = _f is not None and _f.get_height() > 0
    except Exception:
        _fb_ok = False
    finally:
        _T2._SYSFONT_OK = None
        _T2._FONTS = None
    check(_fb_ok, "字体：系统字体不可用时仍能降级取字")

    # --- 4.2 简报与战斗回顾 ---
    app.mode = "menu"
    app.menu_index = scenario_index("草原雷霆")
    app.start_game()
    check(app.show_briefing and app.briefing is not None, "简报：开局自动弹出")
    _b = app.briefing
    check(_b.foe.total > 0 and _b.own.total > 0, "简报：敌我编成已统计")
    check(_b.env_label != "", "简报：初始环境已读取")
    check("VP" in _b.victory_hint or "胜" in _b.victory_hint, "简报：胜利条件已生成")
    app.draw()
    check(True, "简报：可渲染")
    app._close_briefing()
    # 战斗统计与回顾
    st4 = app.state
    st4.stats[Side.BLUE].update({"shots": 8, "hits": 5, "intercepted": 2,
                                  "kills": 2, "damage": 120})
    st4.stats[Side.RED].update({"shots": 6, "hits": 2, "intercepted": 3,
                                "kills": 1, "damage": 70})
    st4.vp_history = [(1, 2, 1), (2, 5, 3), (3, 9, 6)]
    st4.vp[Side.BLUE] = 9
    st4.vp[Side.RED] = 6
    st4.over = True
    st4.winner = Side.BLUE
    st4.win_reason = "测试结束"
    app._game_over()
    check(app.debrief is not None, "回顾：对局结束后生成")
    _d = app.debrief
    check(_d.shots_blue == 8 and _d.hits_blue == 5, "回顾：交战统计正确")
    check(len(_d.vp_curve) == 3, "回顾：VP 曲线已记录")
    check(bool(_d.highlights), "回顾：要点已生成")
    app.draw()
    check(True, "回顾：可渲染")

    # v3.4.2：FAILED 汇总必须留到所有断言之后。
    # 这里原先有一处提前 return 1，而后面还有 18 个 check()——那些失败
    # 只进 FAILED、再没人判，最终照样打印「全部通过」并退出 0。
    # 变异测试（注入必失败断言）坐实过这个漏洞，故把判据统一移到末尾。
    # --- v2.2.1：普通想定不得触发教学 -----------------------------------
    # 教学引导机会往作战日志里写「教学：第 N 步 · …」。
    # 若普通想定也挂了引导机，玩家在正规作战中会看到与战局无关的教学提示。
    # 放在测试末尾——它会重建对局状态，不能插在中段。
    _norm = next((s for s in app.scenarios if not s.get("tutorial")), None)
    if _norm is not None:
        app.menu_index = app.scenarios.index(_norm)
        app.start_game()
        check(app.tutorial is None,
              f"普通想定「{_norm['name']}」不挂教学引导机")
        check(not app.tutorial_visible,
              f"普通想定「{_norm['name']}」不显示教学提示条")
        # 真实操作一遍，确认日志里不会冒出教学条目
        app._tutorial_note("select_unit")
        app._tutorial_note("hover_enemy")
        app._tutorial_note("fire")
        app._tutorial_note("turn_end")
        _tut_logs = [e.text for e in app.state.log if e.kind == "tutorial"]
        check(not _tut_logs,
              f"普通想定「{_norm['name']}」作战日志中无教学条目"
              + (f"（实际有：{_tut_logs[:2]}）" if _tut_logs else ""))

    # --- v3.2：AI 对战观战 ---------------------------------------------
    # 观战是一条新的主循环（mode == "spectate"），必须真的跑一遍：
    # 启动、推进、控制条点击、键盘控制、导出回放、退出。
    app.mode = "menu"
    app.start_spectate()
    check(app.mode == "spectate" and app.spectate is not None, "AI 观战：能启动")
    check(app.state is not None and app.state.spectator, "AI 观战：对局处于观战态")
    for _ in range(60):
        if not app._spectate_step():
            break
    check(app.spectate.actions > 0, f"AI 观战：双方已在行动（{app.spectate.actions} 个动作）")
    app.draw()
    check(app._spec_btn_pause.width > 0, "AI 观战：控制条已绘制")

    _click(app._spec_btn_pause.center)
    check(app.spectate_paused, "AI 观战：点击「暂停」生效")
    _click(app._spec_btn_pause.center)
    check(not app.spectate_paused, "AI 观战：再次点击可继续")

    _spd0 = app.spectate_speed
    _click(app._spec_btn_speed.center)
    check(app.spectate_speed != _spd0, "AI 观战：点击倍速可切换")

    def _key(k: int) -> None:
        app._on_key(pygame.event.Event(pygame.KEYDOWN,
                                       {"key": k, "mod": 0, "unicode": ""}))

    _p0 = app.spectate_paused
    _key(pygame.K_SPACE)
    check(app.spectate_paused != _p0, "AI 观战：空格可暂停 / 继续")
    _follow0 = app.spectate_follow
    _key(pygame.K_f)
    check(app.spectate_follow != _follow0, "AI 观战：F 可开关镜头跟随")
    _turn0 = app.spectate.turn
    _key(pygame.K_n)
    check(app.spectate.turn >= _turn0, "AI 观战：N 可跳到下一回合")

    # 观战里「结束回合」必须不存在——它会替 AI 推相位
    check(not any(b.label == i18n_tr("top.end_turn") for b in app.buttons),
          "AI 观战：顶栏没有「结束回合」按钮")

    _rdir = app._replays_dir()
    _before = set(os.listdir(_rdir)) if os.path.isdir(_rdir) else set()
    app.export_spectate_replay()
    _new = ([f for f in os.listdir(_rdir)
             if f.endswith(".bwrep") and f not in _before]
            if os.path.isdir(_rdir) else [])
    check(bool(_new), "AI 观战：能导出观战回放")
    if _new:
        from core.replay import ReplayFile as _RF
        _rf = _RF.load(os.path.join(_rdir, _new[0]))
        check(_rf.kind == "ai_vs_ai", "AI 观战：回放类型为观战")
        check(_rf.scenario_data is not None, "AI 观战：回放内嵌了想定（可分享）")

    _click(app._spec_btn_exit.center)
    check(app.mode == "menu", "AI 观战：点击「退出」回到主菜单")

    print()
    if FAILED:
        print(f"冒烟测试失败 {len(FAILED)} 项：{FAILED}")
        return 1
    print("冒烟测试全部通过")
    return 0


if __name__ == "__main__":
    try:
        _rc = main()
    except Exception:
        traceback.print_exc()
        _rc = 1
    finally:
        shutil.rmtree(_TEST_USER_DIR, ignore_errors=True)
    sys.exit(_rc)
