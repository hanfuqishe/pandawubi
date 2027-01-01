// panda-tray.cpp —— 熊猫五笔托盘图标（单进程常驻）
//
// 原来那条"悬浮状态栏"跟着前台/焦点飘来飘去很烦人，现在收进系统托盘：
// 托盘图标 + 右键菜单＝中文输入(勾)、简繁输出(勾)、主题子菜单、设置…、关于、退出。
// 左键双击＝打开设置。
//
// 托盘不直接改输入法状态：它用 RegisterWindowMessage 把命令发给当前输入法进程里
// 隐藏的 PandaWubiStatusBar 窗口（wubi_bar.cpp → onClick → OnBarClick，语义与原来
// 栏上点击完全一致）；输入法处理完把新状态 PostMessage 回来，托盘据此打勾/换图标。
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <shellapi.h>
#include <string>
#include <cstdarg>
#include <cstdio>
#include "../engine/wubi_config.h"
#include "../tsf/ipc.h"
#include "../tsf/panda_version.h"

static const wchar_t* kTrayClass = L"PandaWubiTrayWnd";
static const wchar_t* kAppName   = L"熊猫五笔";
static const UINT WM_TRAY        = WM_APP + 1;
static const UINT kTrayId        = 1;
static const UINT kRetryTimer    = 1;
static const UINT kCapsTimer     = 2;

enum {
    IDM_EN       = 40001,
    IDM_TRAD     = 40002,
    IDM_SETTINGS = 40003,
    IDM_ABOUT    = 40004,
    IDM_EXIT     = 40005,
    IDM_THEME0   = 40010,
};

static HWND   g_hwnd = nullptr;
static HINSTANCE g_inst = nullptr;
static HICON  g_icon = nullptr;
static bool   g_iconAdded = false;
static bool   g_english = false;   // false = 中文模式
static bool   g_trad = false;
static bool   g_caps = false;      // CapsLock 锁定大写
static int    g_themeIdx = 0;
static DWORD  g_targetPid = 0;     // 最近一次上报状态的输入法进程
static UINT   g_taskbarCreated = 0;
static HANDLE g_mutex = nullptr;

// 轻量日志（%LOCALAPPDATA%\PandaWubi\tray.log），排查托盘收不到状态时看这个
static void LogTray(const wchar_t* fmt, ...) {
    wchar_t base[MAX_PATH] = { 0 };
    if (GetEnvironmentVariableW(L"LOCALAPPDATA", base, ARRAYSIZE(base)) == 0) return;
    const std::wstring dir = std::wstring(base) + L"\\PandaWubi";
    CreateDirectoryW(dir.c_str(), nullptr);
    const std::wstring path = dir + L"\\tray.log";
    HANDLE f = CreateFileW(path.c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE,
                           nullptr, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (f == INVALID_HANDLE_VALUE) return;
    wchar_t line[512];
    va_list ap;
    va_start(ap, fmt);
    _vsnwprintf_s(line, ARRAYSIZE(line), _TRUNCATE, fmt, ap);
    va_end(ap);
    std::wstring text = std::wstring(line) + L"\r\n";
    DWORD wr = 0;
    WriteFile(f, text.c_str(), (DWORD)(text.size() * sizeof(wchar_t)), &wr, nullptr);
    CloseHandle(f);
}

static int ThemeIndexOf(const std::wstring& theme) {
    if (theme == L"cat")   return 1;
    if (theme == L"dog")   return 2;
    if (theme == L"crane") return 3;
    return 0;
}
static const wchar_t* ThemeNameOf(int idx) {
    static const wchar_t* names[4] = { L"熊猫（默认）", L"狸花猫", L"中华田园犬", L"丹顶鹤" };
    return names[idx >= 0 && idx < 4 ? idx : 0];
}

static std::wstring ExeDir() {
    wchar_t buf[MAX_PATH] = { 0 };
    GetModuleFileNameW(nullptr, buf, ARRAYSIZE(buf) - 1);
    std::wstring s(buf);
    const size_t p = s.find_last_of(L"\\/");
    return p == std::wstring::npos ? std::wstring() : s.substr(0, p + 1);
}

static void ReloadFromConfig() {
    wubi::Settings s = wubi::LoadSettings(wubi::GetConfigPath());
    g_trad = s.TradChinese != 0;
    g_themeIdx = ThemeIndexOf(s.Theme);
}

// 托盘状态图标（编译进 exe 的资源，见 panda-tray.rc）：
//   2..5 = 正常（蓝底，按主题）；6 = 英文 a；7 = 大写锁定 A；8 = 繁体 繁
// 正常态特意用蓝底，和语言指示栏那个黑白熊猫区分开。
static bool CapsOn() {
    // 低字节 bit0 是 CapsLock 的"锁定"状态；不能用 GetAsyncKeyState 的 bit0（那是"上次调用后按过"）
    return (GetKeyState(VK_CAPITAL) & 1) != 0;
}
static int CurrentIconState() {
    if (g_caps)    return 7;   // A
    if (g_english) return 6;   // a
    if (g_trad)    return 8;   // 繁
    return 2 + (g_themeIdx & 3);
}
static HICON LoadStateIcon() {
    const int cx = GetSystemMetrics(SM_CXSMICON);
    const int cy = GetSystemMetrics(SM_CYSMICON);
    HICON h = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(CurrentIconState()), IMAGE_ICON, cx, cy, 0);
    if (h) return h;
    // 退路：exe 内嵌程序图标（没有的话给系统默认图标）
    h = (HICON)LoadImageW(g_inst, MAKEINTRESOURCEW(1), IMAGE_ICON, cx, cy, 0);
    if (h) return h;
    return LoadIconW(nullptr, IDI_APPLICATION);
}

static const wchar_t* StateText() {
    if (g_caps)    return L"大写锁定";
    if (g_english) return L"英文";
    if (g_trad)    return L"繁体";
    return L"中文（简体）";
}

static void FillTooltip(wchar_t* tip, size_t n) {
    swprintf_s(tip, n, L"%ls · %ls", kAppName, StateText());
}

static void UpdateTray() {
    if (!g_hwnd) return;
    NOTIFYICONDATAW nid = {};
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = kTrayId;
    nid.uFlags = NIF_ICON | NIF_TIP;
    nid.hIcon = g_icon;
    FillTooltip(nid.szTip, ARRAYSIZE(nid.szTip));
    Shell_NotifyIconW(NIM_MODIFY, &nid);
}

static void RefreshIcon() {
    HICON old = g_icon;
    g_icon = LoadStateIcon();
    LogTray(L"icon state=%d hicon=%p", CurrentIconState(), (void*)g_icon);
    if (old) DestroyIcon(old);
    UpdateTray();
}

static bool AddTrayIcon() {
    NOTIFYICONDATAW nid = {};
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = kTrayId;
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
    nid.uCallbackMessage = WM_TRAY;
    nid.hIcon = g_icon;
    FillTooltip(nid.szTip, ARRAYSIZE(nid.szTip));
    g_iconAdded = Shell_NotifyIconW(NIM_ADD, &nid) != FALSE;
    if (!g_iconAdded) {
        // 开机时 Explorer 可能还没就绪：稍后重试
        SetTimer(g_hwnd, kRetryTimer, 2000, nullptr);
    }
    return g_iconAdded;
}

static void RemoveTrayIcon() {
    if (!g_iconAdded) return;
    NOTIFYICONDATAW nid = {};
    nid.cbSize = sizeof(nid);
    nid.hWnd = g_hwnd;
    nid.uID = kTrayId;
    Shell_NotifyIconW(NIM_DELETE, &nid);
    g_iconAdded = false;
}

static void LaunchSettings() {
    const std::wstring exe = ExeDir() + L"panda-settings.exe";
    if (GetFileAttributesW(exe.c_str()) == INVALID_FILE_ATTRIBUTES) {
        MessageBoxW(nullptr, L"找不到 panda-settings.exe（安装目录可能不完整）。", kAppName, MB_OK | MB_ICONWARNING);
        return;
    }
    ShellExecuteW(nullptr, L"open", exe.c_str(), nullptr, nullptr, SW_SHOWNORMAL);
}

static void ShowAbout() {
    wchar_t msg[512];
    swprintf_s(msg, ARRAYSIZE(msg),
        L"熊猫五笔 v" PANDA_WUBI_VERSION L"\n\n构建: %hs %hs\n\n"
        L"右键托盘图标：中文输入 / 简繁输出 / 主题 / 设置 / 退出\n"
        L"左键双击：打开设置\n\n"
        L"切换中/英：单击 Shift（左右均可）",
        __DATE__, __TIME__);
    MessageBoxW(nullptr, msg, L"关于 熊猫五笔", MB_OK | MB_ICONINFORMATION);
}

// 把命令发给目标进程里隐藏的栏窗口；目标找不到（托盘刚启动/那个进程退出）就发给所有正在跑的
static void SendCommand(int idx) {
    const UINT msg = PandaTrayCommandMessage();
    HWND target = nullptr;
    if (g_targetPid != 0) {
        HWND h = nullptr;
        while ((h = FindWindowExW(nullptr, h, L"PandaWubiStatusBar", nullptr)) != nullptr) {
            DWORD pid = 0;
            GetWindowThreadProcessId(h, &pid);
            if (pid == g_targetPid) { target = h; break; }
        }
    }
    if (target) {
        LogTray(L"tray cmd %d -> bar %p (pid=%lu)", idx, (void*)target, (unsigned long)g_targetPid);
        PostMessageW(target, msg, (WPARAM)idx, 0);
        return;
    }
    LogTray(L"tray cmd %d -> all bars", idx);
    HWND h = nullptr;
    while ((h = FindWindowExW(nullptr, h, L"PandaWubiStatusBar", nullptr)) != nullptr) {
        PostMessageW(h, msg, (WPARAM)idx, 0);
    }
}

static void ShowMenu() {
    ReloadFromConfig();   // 简繁/主题以 config.ini 为准（设置窗口或输入法都会写它）

    HMENU hTheme = CreatePopupMenu();
    for (int i = 0; i < 4; ++i) {
        AppendMenuW(hTheme, MF_STRING | (i == g_themeIdx ? MF_CHECKED : 0),
                    IDM_THEME0 + i, ThemeNameOf(i));
    }
    HMENU hMenu = CreatePopupMenu();
    AppendMenuW(hMenu, MF_STRING | (g_english ? 0 : MF_CHECKED), IDM_EN, L"中文输入");
    AppendMenuW(hMenu, MF_STRING | (g_trad ? MF_CHECKED : 0), IDM_TRAD, L"简繁输出");
    AppendMenuW(hMenu, MF_POPUP, (UINT_PTR)hTheme, L"主题");
    AppendMenuW(hMenu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(hMenu, MF_STRING, IDM_SETTINGS, L"设置...");
    AppendMenuW(hMenu, MF_STRING, IDM_ABOUT, L"关于熊猫五笔 v" PANDA_WUBI_VERSION);
    AppendMenuW(hMenu, MF_SEPARATOR, 0, nullptr);
    AppendMenuW(hMenu, MF_STRING, IDM_EXIT, L"退出");

    POINT pt;
    GetCursorPos(&pt);
    SetForegroundWindow(g_hwnd);
    const int cmd = TrackPopupMenu(hMenu,
        TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, pt.x, pt.y, 0, g_hwnd, nullptr);
    PostMessageW(g_hwnd, WM_NULL, 0, 0);
    DestroyMenu(hMenu);   // 子菜单随父菜单一起销毁

    switch (cmd) {
    case IDM_EN:       SendCommand(0); break;
    case IDM_TRAD:     SendCommand(1); break;
    case IDM_SETTINGS: LaunchSettings(); break;
    case IDM_ABOUT:    ShowAbout(); break;
    case IDM_EXIT:     PostMessageW(g_hwnd, WM_CLOSE, 0, 0); break;
    default:
        if (cmd >= IDM_THEME0 && cmd < IDM_THEME0 + 4) SendCommand(100 + (cmd - IDM_THEME0));
        break;
    }
}

static LRESULT CALLBACK TrayWndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    if (msg == PandaTrayStateMessage()) {
        const bool oldEnglish = g_english;
        const bool oldTrad = g_trad;
        const int oldTheme = g_themeIdx;
        const bool oldCaps = g_caps;
        g_english = (wp & 1) != 0;
        g_trad = (wp & 2) != 0;
        const int t = (int)((wp >> 2) & 0xF);
        g_themeIdx = t;
        g_caps = CapsOn();
        if (lp && IsWindow((HWND)lp)) {
            DWORD pid = 0;
            GetWindowThreadProcessId((HWND)lp, &pid);
            if (pid) g_targetPid = pid;
        }
        const bool iconChanged = (g_english != oldEnglish) || (g_trad != oldTrad) ||
                                 (g_themeIdx != oldTheme) || (g_caps != oldCaps);
        LogTray(L"state: en=%d trad=%d theme=%d caps=%d pid=%lu", (int)g_english, (int)g_trad, t,
                (int)g_caps, (unsigned long)g_targetPid);
        if (iconChanged) RefreshIcon();
        else UpdateTray();
        return 0;
    }
    if (msg == PandaReloadMessage()) {
        // 设置窗口保存了：刷新托盘自己的配置副本（图标/勾选）
        const int oldState = CurrentIconState();
        const int oldTheme = g_themeIdx;
        ReloadFromConfig();
        g_caps = CapsOn();
        if (oldState != CurrentIconState() || oldTheme != g_themeIdx) RefreshIcon();
        return 0;
    }
    if (msg == g_taskbarCreated) {
        // Explorer 重启了：重新加图标
        g_iconAdded = false;
        AddTrayIcon();
        return 0;
    }
    switch (msg) {
    case WM_TIMER:
        if (wp == kRetryTimer) {
            KillTimer(hwnd, kRetryTimer);
            if (!g_iconAdded) AddTrayIcon();
        } else if (wp == kCapsTimer) {
            const bool caps = CapsOn();
            if (caps != g_caps) {
                g_caps = caps;
                LogTray(L"caps=%d (poll)", (int)g_caps);
                RefreshIcon();
            }
        }
        return 0;
    case WM_TRAY:
        switch (lp) {
        case WM_RBUTTONUP:
        case WM_CONTEXTMENU:
            ShowMenu();
            break;
        case WM_LBUTTONDBLCLK:
            LaunchSettings();
            break;
        default:
            break;
        }
        return 0;
    case WM_CLOSE:
        RemoveTrayIcon();
        DestroyWindow(hwnd);
        return 0;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    default:
        break;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE, PWSTR cmdLine, int) {
    // --quit：通知已经运行的托盘退出（安装/升级/卸载前用）
    if (cmdLine && wcsstr(cmdLine, L"--quit")) {
        HWND h = FindWindowW(kTrayClass, nullptr);
        if (h) PostMessageW(h, WM_CLOSE, 0, 0);
        return 0;
    }

    g_inst = inst;
    // 单实例：托盘只能有一个
    g_mutex = CreateMutexW(nullptr, FALSE, L"Local\\PandaWubiTraySingleton");
    if (g_mutex && GetLastError() == ERROR_ALREADY_EXISTS) {
        CloseHandle(g_mutex);
        return 0;
    }

    // 高 DPI 下托盘图标按小图标尺寸取（取不到就 96dpi）
    {
        HMODULE u32 = GetModuleHandleW(L"user32.dll");
        if (u32) {
            typedef BOOL(WINAPI* SetDpiAwareFn)(void);
            auto fn = (SetDpiAwareFn)GetProcAddress(u32, "SetProcessDPIAware");
            if (fn) fn();
        }
    }

    g_taskbarCreated = RegisterWindowMessageW(L"TaskbarCreated");

    WNDCLASSEXW wc = {};
    wc.cbSize = sizeof(wc);
    wc.lpfnWndProc = &TrayWndProc;
    wc.hInstance = inst;
    wc.lpszClassName = kTrayClass;
    wc.hIcon = LoadIconW(nullptr, IDI_APPLICATION);
    if (!RegisterClassExW(&wc)) return 1;

    g_hwnd = CreateWindowExW(0, kTrayClass, kAppName, WS_POPUP,
                             0, 0, 0, 0, nullptr, nullptr, inst, nullptr);
    if (!g_hwnd) return 1;

    ReloadFromConfig();
    g_caps = CapsOn();
    g_icon = LoadStateIcon();
    AddTrayIcon();
    SetTimer(g_hwnd, kCapsTimer, 300, nullptr);   // CapsLock 不经过输入法，托盘自己轮询

    MSG m;
    while (GetMessageW(&m, nullptr, 0, 0) > 0) {
        TranslateMessage(&m);
        DispatchMessageW(&m);
    }

    RemoveTrayIcon();
    if (g_icon) DestroyIcon(g_icon);
    if (g_mutex) CloseHandle(g_mutex);
    return 0;
}
