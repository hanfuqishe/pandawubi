// wubi_bar.h —— 输入法状态悬浮栏（自绘，不依赖系统语言栏）
#pragma once
#include <windows.h>
#include <functional>
#include <string>
#include <vector>

namespace wubi {

class StatusBar {
public:
    // onClick: 0=中/英 1=简/繁 2=设置
    using ClickFn = std::function<void(int)>;
    using VoidFn  = std::function<void()>;

    StatusBar() = default;
    ~StatusBar() { Destroy(); }
    StatusBar(const StatusBar&) = delete;
    StatusBar& operator=(const StatusBar&) = delete;

    void Create(HINSTANCE inst, const std::wstring& iniPath, ClickFn onClick, VoidFn onReload = nullptr);
    void Destroy();

    // Show(true/false) 设定“本会话是否要这条栏”，并立刻尝试同步一次可见性；
    // HideNow() 只在**当前**盖住它（切到别的应用），不改变“要栏”的意愿，
    // 这样回到前台时会自动恢复。两者最终都由 Reconcile() 收敛。
    void Show(bool on);
    void HideNow();
    bool Visible() const { return hwnd_ && IsWindowVisible(hwnd_); }
    bool Wanted()  const { return want_; }
    HWND Hwnd()    const { return hwnd_; }

    void SetState(bool english, bool trad);
    void SetCaps(bool on);                        // 大小写（CapsLock）指示
    void SetIconFile(const std::wstring& name);   // 主题：panda.ico / cat.ico / dog.ico / crane.ico
    void SetThemeIndex(int idx);                  // 当前主题序号（右键菜单打勾用）
    void SetDocFocus(bool on);                   // 当前有没有"文档输入焦点"（没有就不显示）
    void Reposition(int x, int y);

private:
    static LRESULT CALLBACK WndProc(HWND, UINT, WPARAM, LPARAM);
    void EnsureCreated();
    void Reconcile();      // 计时器：want_ && 前台 → 显示，否则隐藏
    void YieldOtherBars(); // 让其它进程的悬浮栏隐藏（全系统只留一条）
    void Layout();
    void Paint(HDC dc);
    int  HitTest(int x) const;
    void SavePos();
    void LoadPos();
    void LoadIcon_();      // 产品图标（和输入法指示器同一个 panda.ico）

    HWND        hwnd_ = nullptr;
    HINSTANCE   inst_ = nullptr;
    std::wstring iniPath_;
    ClickFn     onClick_;
    VoidFn      onReload_;

    bool english_ = false;
    bool trad_    = false;
    bool caps_    = false;     // CapsLock 是否开着（栏上显示「A」/「a」）
    HICON icon_   = nullptr;   // 最左边的产品 Logo
    HICON gear_   = nullptr;   // 设置段的齿轮（资源 20；缺失时退回矢量画）
    std::wstring iconName_ = L"panda.ico";   // 当前主题的图标文件名
    int themeIdx_ = 0;                       // 0=熊猫 1=狸花猫 2=田园犬 3=丹顶鹤


    int  dpi_ = 96;
    int  width_ = 0;
    int  height_ = 0;
    std::vector<RECT> zones_;   // 每段的命中区域（客户坐标）

    bool  dragging_ = false;
    POINT dragOffset_ = { 0, 0 };
    int   posX_ = -1, posY_ = -1;   // -1 = 默认位置（右下角）
    bool  want_ = false;            // 本会话是否要这条栏（不因临时失焦而清除）
    int   yieldTick_ = 0;           // 可见期间周期性再"喊话"让别的栏让位的计数
    bool  docFocus_ = true;         // TSF 是否正处在某个文档里（false = 焦点不在输入框上）
    // 右键菜单弹出期间置位：TrackPopupMenu 会把前台抢到本窗口，宿主那边随即报"失去文档焦点"，
    // 栏就会自己藏起来（用户看到"菜单出来了、栏没了"）。这个标志让菜单期间强制保持显示。
    bool  menuOpen_ = false;
};

} // namespace wubi
