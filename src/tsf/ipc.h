// ipc.h —— 设置窗口与输入法 DLL 之间的轻量通知
#pragma once
#include <windows.h>

// 设置保存后广播这条消息（RegisterWindowMessage 在两端返回同一个 id），
// 输入法收到后就地重新加载 config.ini —— 不需要重启任何应用。
inline UINT PandaReloadMessage() {
    static const UINT msg = RegisterWindowMessageW(L"PandaWubi.ReloadSettings");
    return msg;
}
// 悬浮栏"让位"消息：整个桌面只允许一条可见的栏。
// 谁把自己那条显示出来，就广播这条消息给**别的进程**的栏，让它们自行隐藏
// （跨进程不能直接 DestroyWindow —— 那正是之前炸出十几条幽灵栏的根因）。
inline UINT PandaBarYieldMessage() {
    static const UINT msg = RegisterWindowMessageW(L"PandaWubi.BarYield");
    return msg;
}

// ---- 托盘图标（panda-tray.exe）与输入法 DLL 之间的消息 ----
// 托盘右键菜单的命令号与 OnBarClick 的 idx 相同：
//   0=中/英  1=简/繁  100+n=换主题
// 托盘把命令 PostMessage 给目标进程里隐藏的 PandaWubiStatusBar 窗口（onClick → OnBarClick）。
inline UINT PandaTrayCommandMessage() {
    static const UINT msg = RegisterWindowMessageW(L"PandaWubi.TrayCommand");
    return msg;
}
// 输入法处理完命令（或切焦点、改主题）后回报当前状态：
//   wParam: bit0=english, bit1=trad, bit2..5=themeIdx
//   lParam: 状态栏窗口句柄（托盘据此认出是哪个进程的输入法，命令回发给它）
inline UINT PandaTrayStateMessage() {
    static const UINT msg = RegisterWindowMessageW(L"PandaWubi.TrayState");
    return msg;
}
inline const wchar_t* const kTrayWndClass = L"PandaWubiTrayWnd";
