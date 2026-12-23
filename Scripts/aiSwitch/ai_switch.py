# -*- coding: utf-8 -*-
"""
Claude 环境变量切换器
修改系统级别的环境变量（需要管理员权限，启动时自动提权），方便切换 Claude Code 的 API 提供商。
配置保存在同目录 profiles.json 中。

Gemini 走本地 LiteLLM 代理：切换器只负责把 Claude Code 指向 http://127.0.0.1:4000，
真正的 Gemini API Key 放在 litellm/gemini_key.txt，由 litellm/start_litellm.bat 启动代理。
"""
import ctypes
import json
import os
import sys
import winreg
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

# 打包成 exe（PyInstaller）后，__file__ 指向临时解包目录，
# 此时以 exe 所在目录作为基准目录，保证 profiles.json 与 exe 放在一起。
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "profiles.json"

# 需要管理的 Claude Code 环境变量（应用配置前会先全部清空，避免残留上一套配置的键）
ENV_KEYS = [
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY",
    "NO_PROXY",
]

# 配置文件中每个配置至少填写 base_url / token / model，
# ANTHROPIC_API_KEY 自动取 token；DEFAULT_SONNET/OPUS/HAIKU_MODEL 留空时自动取 model。
# 可选：ANTHROPIC_DEFAULT_SONNET_MODEL / ANTHROPIC_DEFAULT_OPUS_MODEL /
#       ANTHROPIC_DEFAULT_HAIKU_MODEL / CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY / NO_PROXY
DEFAULT_PROFILES = {
    "Kimi (k3)": {
        "ANTHROPIC_BASE_URL": "https://api.kimi.com/coding/",
        "ANTHROPIC_AUTH_TOKEN": "sk-kimi-BeSdcA7XaW0DRdhHQWwDsD39VRlirOfbIf09ajtd8GJmDh8f4BhRd4xPaZwmQ0Op",
        "ANTHROPIC_MODEL": "k3[1m]",
    },
    "DeepSeek Pro": {
        "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
        "ANTHROPIC_AUTH_TOKEN": "sk-f2ae0e9a66d640e4a6a2af9dae27d6d1",
        "ANTHROPIC_MODEL": "deepseek-v4-pro[1m]",
    },
    "DeepSeek Flash": {
        "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
        "ANTHROPIC_AUTH_TOKEN": "sk-f2ae0e9a66d640e4a6a2af9dae27d6d1",
        "ANTHROPIC_MODEL": "deepseek-v4-flash",
    },
    "Gemini (LiteLLM 本地代理)": {
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:4000",
        "ANTHROPIC_AUTH_TOKEN": "sk-local-123456",
        "ANTHROPIC_MODEL": "gemini-4-neon",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "gemini-4-neon",
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "gemini-4-carbon",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "gemini-3.5-flash-lite",
        "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": "1",
        "NO_PROXY": "127.0.0.1,localhost",
    },
}

REG_PATH = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
REG_ROOT = winreg.HKEY_LOCAL_MACHINE


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    """以管理员身份重新启动本程序，成功返回 True。"""
    if getattr(sys, "frozen", False):
        # exe 自身即可执行，不需要脚本参数
        exe = str(Path(sys.executable).resolve())
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", exe, None, None, 1
        )
    else:
        rc = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, f'"{Path(__file__).resolve()}"', None, 1
        )
    return rc > 32


def load_profiles():
    if CONFIG_FILE.exists():
        try:
            profiles = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            # 补齐内置配置（如新增的 Gemini 配置），不覆盖用户已有配置
            changed = False
            for name, profile in DEFAULT_PROFILES.items():
                if name not in profiles:
                    profiles[name] = profile
                    changed = True
            if changed:
                save_profiles(profiles)
            return profiles
        except Exception:
            pass
    profiles = DEFAULT_PROFILES.copy()
    save_profiles(profiles)
    return profiles


def save_profiles(profiles):
    CONFIG_FILE.write_text(
        json.dumps(profiles, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def build_env(profile):
    """把一条配置展开成完整的 Claude Code 环境变量表。"""
    token = profile.get("ANTHROPIC_AUTH_TOKEN", "")
    model = profile.get("ANTHROPIC_MODEL", "")
    sonnet = profile.get("ANTHROPIC_DEFAULT_SONNET_MODEL") or model
    opus = profile.get("ANTHROPIC_DEFAULT_OPUS_MODEL") or model
    haiku = profile.get("ANTHROPIC_DEFAULT_HAIKU_MODEL") or model
    return {
        "ANTHROPIC_BASE_URL": profile.get("ANTHROPIC_BASE_URL", ""),
        "ANTHROPIC_AUTH_TOKEN": token,
        "ANTHROPIC_API_KEY": token,
        "ANTHROPIC_MODEL": model,
        "ANTHROPIC_SMALL_FAST_MODEL": haiku,
        "ANTHROPIC_DEFAULT_SONNET_MODEL": sonnet,
        "ANTHROPIC_DEFAULT_OPUS_MODEL": opus,
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": haiku,
        "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY": profile.get(
            "CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY", ""),
        "NO_PROXY": profile.get("NO_PROXY", ""),
    }


def read_env(name):
    """从注册表读取系统环境变量。"""
    try:
        with winreg.OpenKey(REG_ROOT, REG_PATH) as key:
            value, _ = winreg.QueryValueEx(key, name)
            return value
    except FileNotFoundError:
        return ""


def write_env(name, value):
    """写入（或当 value 为空时删除）系统环境变量。"""
    with winreg.OpenKey(
        REG_ROOT, REG_PATH, 0, winreg.KEY_SET_VALUE
    ) as key:
        if value:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


def broadcast_env_change():
    """通知系统环境变量已更改，新打开的终端/程序将读取到最新值。"""
    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    result = ctypes.c_long()
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment",
        SMTO_ABORTIFHUNG, 3000, ctypes.byref(result),
    )


def mask_token(token):
    if len(token) <= 12:
        return token[:4] + "****" if token else "(空)"
    return token[:10] + "..." + token[-4:]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Claude 环境变量切换器")
        self.geometry("640x580")
        self.minsize(560, 500)

        self.profiles = load_profiles()
        self._build_ui()
        self.refresh_current()
        self.refresh_profiles()

    # ---------- UI ----------
    def _build_ui(self):
        pad = {"padx": 10, "pady": 5}

        top = ttk.LabelFrame(self, text="当前系统环境变量（系统级）")
        top.pack(fill="x", **pad)
        self.current_text = tk.Text(top, height=len(ENV_KEYS), state="disabled",
                                    font=("Consolas", 9))
        self.current_text.pack(fill="x", padx=8, pady=6)

        mid = ttk.LabelFrame(self, text="配置列表（双击应用）")
        mid.pack(fill="both", expand=True, **pad)

        cols = ("base_url", "token", "model")
        self.tree = ttk.Treeview(mid, columns=cols, show="tree headings",
                                 height=8)
        self.tree.heading("#0", text="名称")
        self.tree.heading("base_url", text="ANTHROPIC_BASE_URL")
        self.tree.heading("token", text="TOKEN")
        self.tree.heading("model", text="MODEL")
        self.tree.column("#0", width=170)
        self.tree.column("base_url", width=220)
        self.tree.column("token", width=140)
        self.tree.column("model", width=110)
        self.tree.pack(fill="both", expand=True, padx=8, pady=6)
        self.tree.bind("<Double-1>", lambda e: self.apply_selected())

        btns = ttk.Frame(self)
        btns.pack(fill="x", **pad)
        ttk.Button(btns, text="应用选中配置", command=self.apply_selected).pack(side="left", padx=4)
        ttk.Button(btns, text="新增配置", command=self.add_profile).pack(side="left", padx=4)
        ttk.Button(btns, text="编辑配置", command=self.edit_profile).pack(side="left", padx=4)
        ttk.Button(btns, text="删除配置", command=self.delete_profile).pack(side="left", padx=4)
        ttk.Button(btns, text="清除 Claude 环境变量", command=self.clear_env).pack(side="right", padx=4)

        self.status = tk.StringVar(value="就绪")
        ttk.Label(self, textvariable=self.status, anchor="w",
                  relief="sunken").pack(fill="x", side="bottom")

    # ---------- 刷新 ----------
    def refresh_current(self):
        self.current_text.config(state="normal")
        self.current_text.delete("1.0", "end")
        for k in ENV_KEYS:
            v = read_env(k)
            if k in ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
                v = mask_token(v)
            self.current_text.insert("end", f"{k} = {v or '(未设置)'}\n")
        self.current_text.config(state="disabled")

    def refresh_profiles(self):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for name, p in self.profiles.items():
            self.tree.insert("", "end", text=name, values=(
                p.get("ANTHROPIC_BASE_URL", ""),
                mask_token(p.get("ANTHROPIC_AUTH_TOKEN", "")),
                p.get("ANTHROPIC_MODEL", ""),
            ))

    def _selected_name(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先选择一个配置")
            return None
        return self.tree.item(sel[0], "text")

    # ---------- 操作 ----------
    def apply_selected(self):
        name = self._selected_name()
        if not name:
            return
        env = build_env(self.profiles[name])
        try:
            # 先把所有受管键写一遍（空值即删除），避免残留其他配置的键
            for k in ENV_KEYS:
                write_env(k, env.get(k, ""))
            broadcast_env_change()
        except Exception as e:
            messagebox.showerror("错误", f"写入注册表失败：{e}")
            return
        self.refresh_current()
        self.status.set(f"已应用配置【{name}】。请重新打开终端/Claude Code 生效。")
        tip = ""
        if env.get("ANTHROPIC_BASE_URL", "").startswith("http://127.0.0.1"):
            tip = "\n\n提示：该配置依赖本地 LiteLLM 代理，\n请确认已运行 litellm\\start_litellm.bat。"
        messagebox.showinfo(
            "成功",
            f"已切换到【{name}】\n\n"
            "注意：已在运行的终端和程序仍使用旧变量，\n"
            "请重新打开终端或 Claude Code 后生效。" + tip,
        )

    def clear_env(self):
        if not messagebox.askyesno("确认", "将删除以下系统环境变量：\n\n" + "\n".join(ENV_KEYS) + "\n\n继续？"):
            return
        try:
            for k in ENV_KEYS:
                write_env(k, "")
            broadcast_env_change()
        except Exception as e:
            messagebox.showerror("错误", f"操作失败：{e}")
            return
        self.refresh_current()
        self.status.set("已清除 Claude 相关环境变量")

    def add_profile(self):
        self._profile_dialog("新增配置")

    def edit_profile(self):
        name = self._selected_name()
        if name:
            self._profile_dialog("编辑配置", name, self.profiles[name])

    def _profile_dialog(self, title, old_name=None, profile=None):
        dlg = tk.Toplevel(self)
        dlg.title(title)
        dlg.transient(self)
        dlg.grab_set()

        fields = {}
        labels = [
            ("名称", "name"),
            ("ANTHROPIC_BASE_URL", "ANTHROPIC_BASE_URL"),
            ("TOKEN（同时写入 AUTH_TOKEN 和 API_KEY）", "ANTHROPIC_AUTH_TOKEN"),
            ("MODEL（同时写入 MODEL 和 SMALL_FAST_MODEL）", "ANTHROPIC_MODEL"),
            ("OPUS 模型（可选，留空同 MODEL）", "ANTHROPIC_DEFAULT_OPUS_MODEL"),
            ("SONNET 模型（可选，留空同 MODEL）", "ANTHROPIC_DEFAULT_SONNET_MODEL"),
            ("HAIKU 模型（可选，留空同 MODEL）", "ANTHROPIC_DEFAULT_HAIKU_MODEL"),
            ("NO_PROXY（可选，如 127.0.0.1,localhost）", "NO_PROXY"),
        ]
        defaults = {"name": old_name or ""}
        if profile:
            defaults.update(profile)

        for i, (label, key) in enumerate(labels):
            ttk.Label(dlg, text=label).grid(row=i, column=0, sticky="w",
                                            padx=8, pady=4)
            var = tk.StringVar(value=defaults.get(key, ""))
            ttk.Entry(dlg, textvariable=var, width=52).grid(
                row=i, column=1, padx=8, pady=4)
            fields[key] = var

        gateway_var = tk.BooleanVar(
            value=defaults.get("CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY", "") == "1")
        ttk.Checkbutton(dlg, text="启用网关模型发现（CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY=1）",
                        variable=gateway_var).grid(
            row=len(labels), column=0, columnspan=2, sticky="w", padx=8, pady=4)

        def on_ok():
            name = fields["name"].get().strip()
            if not name:
                messagebox.showwarning("提示", "名称不能为空", parent=dlg)
                return
            if old_name and old_name != name:
                self.profiles.pop(old_name, None)
            data = {
                "ANTHROPIC_BASE_URL": fields["ANTHROPIC_BASE_URL"].get().strip(),
                "ANTHROPIC_AUTH_TOKEN": fields["ANTHROPIC_AUTH_TOKEN"].get().strip(),
                "ANTHROPIC_MODEL": fields["ANTHROPIC_MODEL"].get().strip(),
            }
            for key in ("ANTHROPIC_DEFAULT_OPUS_MODEL",
                        "ANTHROPIC_DEFAULT_SONNET_MODEL",
                        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                        "NO_PROXY"):
                v = fields[key].get().strip()
                if v:
                    data[key] = v
            if gateway_var.get():
                data["CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY"] = "1"
            self.profiles[name] = data
            save_profiles(self.profiles)
            self.refresh_profiles()
            dlg.destroy()

        row = len(labels) + 1
        ttk.Button(dlg, text="确定", command=on_ok).grid(
            row=row, column=0, pady=8)
        ttk.Button(dlg, text="取消", command=dlg.destroy).grid(
            row=row, column=1, pady=8, sticky="e", padx=8)

    def delete_profile(self):
        name = self._selected_name()
        if not name:
            return
        if messagebox.askyesno("确认", f"删除配置【{name}】？"):
            self.profiles.pop(name, None)
            save_profiles(self.profiles)
            self.refresh_profiles()


if __name__ == "__main__":
    if sys.platform != "win32":
        print("此程序仅支持 Windows（通过注册表修改系统环境变量）")
        sys.exit(1)
    if not is_admin():
        if relaunch_as_admin():
            sys.exit(0)
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("权限不足", "修改系统环境变量需要管理员权限，已取消。")
        sys.exit(1)
    App().mainloop()
