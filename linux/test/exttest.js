import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

const EXT_PATH = ARGV[0] || 'linux/extension/panda-wubi@hanfu/extension.js';

// 临时配置目录
const cfg = GLib.dir_make_tmp('wubi-exttest-XXXXXX');
GLib.setenv('XDG_CONFIG_HOME', cfg, true);
// 让 _findXauth 找不到 Xauth 文件，测试里 caps 走 state.json 回退
GLib.setenv('XDG_RUNTIME_DIR', cfg, true);
const stateDir = GLib.build_filenamev([cfg, 'panda-wubi']);
GLib.mkdir_with_parents(stateDir, 0o755);
const statePath = GLib.build_filenamev([stateDir, 'state.json']);

function writeState(english, trad, theme, caps) {
    GLib.file_set_contents(statePath, JSON.stringify({
        english, trad, theme, caps, pid: 1,
    }));
}

class FakeLabel {
    constructor() { this.visible = false; }
    show() { this.visible = true; }
    hide() { this.visible = false; }
    destroy() { this.visible = false; }
}

function spin(ms) {
    const loop = GLib.MainLoop.new(null, false);
    GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
        loop.quit();
        return GLib.SOURCE_REMOVE;
    });
    loop.run();
}

class FakeIcon {
    constructor(o) {
        this.visible = o.visible ?? false;
        this.icon_name = o.icon_name ?? '';
        this.style_class = o.style_class;
        this.destroyed = false;
    }
    show() { this.visible = true; }
    hide() { this.visible = false; }
    destroy() { this.visible = true; this.destroyed = true; }
}

const St = {Icon: FakeIcon};

let failures = 0;
let checks = 0;
function check(cond, msg) {
    checks++;
    if (!cond) {
        failures++;
        print('FAIL: ' + msg);
    } else {
        print('ok: ' + msg);
    }
}

const signals = [];
const manager = {
    currentSource: null,
    connect(sig, cb) { signals.push([sig, cb]); return signals.length; },
    disconnect() {},
};
const labels = {0: new FakeLabel(), 1: new FakeLabel()};
const container = {
    child: null,
    add_child(c) { this.child = c; },
};
const indicator = {
    visible: true,
    _container: container,
    _inputSourceManager: manager,
    _indicatorLabels: labels,
    _currentSource: null,
    _getCurrentSource() { return this._currentSource; },
    _calculateSourceIndicatorIndex(s) { return s ? s.index : -1; },
    show() { this.visible = true; },
    hide() { this.visible = false; },
};
const Main = {panel: {statusArea: {keyboard: indicator}}};
class Extension { constructor() {} }

const [, bytes] = GLib.file_get_contents(EXT_PATH);
let text = new TextDecoder('utf-8').decode(bytes);
text = text.replace(/^import .*$/gm, '');
text = text.replace('export default class', 'class');
const make = new Function('Gio', 'GLib', 'St', 'Main', 'Extension',
    text + '\nreturn new PandaWubiExtension();');
const ext = make(Gio, GLib, St, Main, Extension);
// 测试里不让扩展真的去跑 xset，caps 一律走 state.json 回退
ext._findXauth = () => null;

const panda = {type: 'ibus', id: 'panda', index: 0};
const us = {type: 'xkb', id: 'us', index: 1};

// 1. 初始状态：panda 输入源
writeState(false, false, 'panda', false);
indicator._currentSource = panda;
labels[0].visible = true;
labels[1].visible = false;
ext.enable();
check(container.child === ext._icon, 'icon added to indicator container');
check(ext._icon.visible === true, 'icon visible for panda source');
check(ext._icon.icon_name === 'panda-wubi-panda', 'normal icon = panda');
check(labels[0].visible === false && labels[1].visible === false, 'builtin labels hidden');

// 2. 英文
writeState(true, false, 'panda', false);
ext._readState(); ext._sync();
check(ext._icon.icon_name === 'panda-wubi-en', 'english icon = en');

// 3. 繁体
writeState(false, true, 'panda', false);
ext._readState(); ext._sync();
check(ext._icon.icon_name === 'panda-wubi-trad', 'trad icon = trad');

// 4. 主题
writeState(false, false, 'cat', false);
ext._readState(); ext._sync();
check(ext._icon.icon_name === 'panda-wubi-cat', 'normal icon follows theme');

// 5. caps 状态（xset 不可用时退回 state.json）
writeState(false, false, 'panda', true);
ext._readState(); ext._pollCaps();
spin(100);
check(ext._icon.icon_name === 'panda-wubi-caps', 'caps icon = caps');
writeState(false, false, 'panda', false);
ext._readState(); ext._pollCaps();
spin(100);
check(ext._icon.icon_name === 'panda-wubi-panda', 'caps off returns to panda');

// 6. 切到别的输入源
indicator._currentSource = us;
manager.currentSource = us;
signals.find(([s]) => s === 'current-source-changed')[1]();
// 等 idle 回调
spin(50);
check(ext._icon.visible === false, 'icon hidden for other source');

// 7. 切回 panda，且指示器被 GNOME 隐藏
indicator.visible = false;
indicator._currentSource = panda;
manager.currentSource = panda;
ext._sync();
check(ext._icon.visible === true, 'icon visible again for panda');
check(indicator.visible === true, 'indicator forced visible for panda');

// 8. disable 恢复
labels[0].visible = false;
ext.disable();
check(ext._icon === null, 'icon removed on disable');
check(labels[0].visible === true, 'active source label restored on disable');

print(`checks=${checks} failures=${failures}`);
