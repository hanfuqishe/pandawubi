// 熊猫五笔 顶栏状态图标（GNOME Shell 扩展）
// 把输入源指示器里的“中”字替换成状态图标：
//   正常 = 主题图标（熊猫/猫/狗/鹤），英文 = a，CapsLock = A，繁体 = 繁。
// 状态来源：
//   - 中/英、简/繁、主题：~/.config/panda-wubi/state.json（engine.py 维护）
//   - CapsLock：用 xset q 读 XWayland 的 XKB indicator；读不到时退回 state.json 的 caps

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const STATE_POLL_MS = 300;
const CAPS_POLL_MS = 800;

const ICON_NORMAL = {
    panda: 'panda-wubi-panda',
    cat: 'panda-wubi-cat',
    dog: 'panda-wubi-dog',
    crane: 'panda-wubi-crane',
};
const ICON_EN = 'panda-wubi-en';
const ICON_CAPS = 'panda-wubi-caps';
const ICON_TRAD = 'panda-wubi-trad';

export default class PandaWubiExtension extends Extension {
    enable() {
        this._indicator = Main.panel.statusArea.keyboard ?? null;
        if (!this._indicator || !this._indicator._container) {
            log('panda-wubi: keyboard indicator unavailable');
            this._indicator = null;
            return;
        }
        this._manager = this._indicator._inputSourceManager ?? null;
        this._statePath = GLib.build_filenamev([
            GLib.get_user_config_dir(), 'panda-wubi', 'state.json',
        ]);
        this._state = {english: false, trad: false, theme: 'panda', caps: false};
        this._caps = null;
        this._xsetBroken = false;
        this._capsBusy = false;
        this._iconName = '';
        this._active = false;
        this._didForce = false;
        this._syncScheduled = false;
        this._signals = [];

        this._icon = new St.Icon({
            style_class: 'system-status-icon',
            icon_name: ICON_NORMAL.panda,
            visible: false,
        });
        this._indicator._container.add_child(this._icon);

        if (this._manager) {
            for (const sig of ['current-source-changed', 'sources-changed', 'keymap-changed']) {
                this._signals.push([
                    this._manager,
                    this._manager.connect(sig, () => this._scheduleSync()),
                ]);
            }
        }

        this._stateTimer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, STATE_POLL_MS, () => {
            this._readState();
            if (this._active)
                this._sync();
            return GLib.SOURCE_CONTINUE;
        });
        this._capsTimer = GLib.timeout_add(GLib.PRIORITY_LOW, CAPS_POLL_MS, () => {
            if (this._active)
                this._pollCaps();
            return GLib.SOURCE_CONTINUE;
        });

        this._readState();
        this._pollCaps();
        this._sync();
    }

    disable() {
        if (this._stateTimer) {
            GLib.source_remove(this._stateTimer);
            this._stateTimer = 0;
        }
        if (this._capsTimer) {
            GLib.source_remove(this._capsTimer);
            this._capsTimer = 0;
        }
        for (const [obj, id] of this._signals ?? []) {
            try {
                obj.disconnect(id);
            } catch (e) {
                // ignore
            }
        }
        this._signals = [];
        const ind = this._indicator;
        this._restoreLabels();
        if (ind && this._didForce) {
            // 恢复 GNOME 原本的显示逻辑：只有一个输入源又没有属性时隐藏
            let n = 0;
            try {
                n = Array.isArray(ind._inputSources) ? ind._inputSources.length : 0;
            } catch (e) {
                n = 0;
            }
            const src = this._currentSource();
            if (!src || (n < 2 && !src.properties))
                ind.hide();
            else
                ind.show();
        }
        this._didForce = false;
        if (this._icon) {
            this._icon.destroy();
            this._icon = null;
        }
        this._indicator = null;
        this._manager = null;
        this._state = null;
        this._active = false;
    }

    _scheduleSync() {
        if (this._syncScheduled || !this._indicator)
            return;
        this._syncScheduled = true;
        GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._syncScheduled = false;
            if (this._indicator)
                this._sync();
            return GLib.SOURCE_REMOVE;
        });
    }

    _readState() {
        try {
            const [, bytes] = GLib.file_get_contents(this._statePath);
            const d = JSON.parse(new TextDecoder('utf-8').decode(bytes));
            this._state = {
                english: !!d.english,
                trad: !!d.trad,
                theme: ICON_NORMAL[d.theme] ? d.theme : 'panda',
                caps: !!d.caps,
            };
        } catch (e) {
            // state.json 还没生成或正在替换：沿用上次状态
        }
    }

    _currentSource() {
        const ind = this._indicator;
        if (!ind)
            return null;
        try {
            if (typeof ind._getCurrentSource === 'function')
                return ind._getCurrentSource();
        } catch (e) {
            // ignore
        }
        try {
            return this._manager ? this._manager.currentSource : null;
        } catch (e) {
            return null;
        }
    }

    _isPanda(src) {
        return !!src && src.type === 'ibus' && src.id === 'panda';
    }

    _pickIcon() {
        if (this._caps === true)
            return ICON_CAPS;
        const s = this._state ?? {english: false, trad: false, theme: 'panda'};
        if (s.english)
            return ICON_EN;
        if (s.trad)
            return ICON_TRAD;
        return ICON_NORMAL[s.theme] ?? ICON_NORMAL.panda;
    }

    _sync() {
        const ind = this._indicator;
        const icon = this._icon;
        if (!ind || !icon)
            return;
        const mine = this._isPanda(this._currentSource());
        const wasActive = this._active;
        this._active = mine;
        if (!mine) {
            icon.hide();
            return;
        }
        // 只剩一个输入源时 GNOME 会隐藏整个指示器；熊猫在用时强制显示
        if (!ind.visible) {
            ind.show();
            this._didForce = true;
        }
        for (const k in ind._indicatorLabels) {
            const label = ind._indicatorLabels[k];
            if (label)
                label.hide();
        }
        const name = this._pickIcon();
        if (name !== this._iconName) {
            this._iconName = name;
            icon.icon_name = name;
        }
        icon.show();
        if (!wasActive)
            this._pollCaps();
    }

    _restoreLabels() {
        const ind = this._indicator;
        if (!ind || !ind._indicatorLabels)
            return;
        let idx = -1;
        try {
            const src = this._currentSource();
            if (src && typeof ind._calculateSourceIndicatorIndex === 'function')
                idx = ind._calculateSourceIndicatorIndex(src);
        } catch (e) {
            // ignore
        }
        for (const k in ind._indicatorLabels) {
            const label = ind._indicatorLabels[k];
            if (!label)
                continue;
            if (Number(k) === idx)
                label.show();
            else
                label.hide();
        }
    }

    _findXauth() {
        const runtime = GLib.get_user_runtime_dir();
        try {
            const dir = Gio.File.new_for_path(runtime);
            const e = dir.enumerate_children('standard::name',
                Gio.FileQueryInfoFlags.NONE, null);
            let info;
            while ((info = e.next_file(null)) !== null) {
                const n = info.get_name();
                if (n.startsWith('.mutter-Xwaylandauth')) {
                    e.close(null);
                    return GLib.build_filenamev([runtime, n]);
                }
            }
            e.close(null);
        } catch (err) {
            // ignore
        }
        const home = GLib.build_filenamev([GLib.get_home_dir(), '.Xauthority']);
        if (GLib.file_test(home, GLib.FileTest.EXISTS))
            return home;
        return null;
    }

    _pollCaps() {
        if (!this._active || this._capsBusy || this._xsetBroken)
            return;
        const xauth = this._findXauth();
        if (!xauth) {
            this._caps = this._state ? this._state.caps : null;
            this._sync();
            return;
        }
        this._capsBusy = true;
        try {
            const launcher = new Gio.SubprocessLauncher({
                flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE,
            });
            launcher.setenv('DISPLAY', GLib.getenv('DISPLAY') || ':0', true);
            launcher.setenv('XAUTHORITY', xauth, true);
            launcher.setenv('LC_ALL', 'C', true);
            const proc = launcher.spawnv(['xset', 'q']);
            proc.communicate_utf8_async(null, null, (p, res) => {
                this._capsBusy = false;
                let text = '';
                try {
                    const [, out] = p.communicate_utf8_finish(res);
                    text = out ?? '';
                } catch (e) {
                    this._caps = this._state ? this._state.caps : null;
                    return;
                }
                const m = /Caps Lock:\s*(on|off)/.exec(text);
                this._caps = m ? m[1] === 'on' : (this._state ? this._state.caps : null);
                this._sync();
            });
        } catch (e) {
            this._capsBusy = false;
            this._xsetBroken = true;
            this._caps = this._state ? this._state.caps : null;
            this._sync();
        }
    }
}
