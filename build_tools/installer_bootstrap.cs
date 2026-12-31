// Native Win32/.NET Single-File Dark Tactical Setup & Prerequisite Bootstrapper (v4.8.32)
// Multi-language (KO / EN / ZH-CN / JA), Port 39421 (with legacy 4173 upgrade handoff).
// Atomic same-volume staging, SHA-256 verification, process-ownership shutdown guard & rollback recovery.
// Compiles directly with built-in Windows .NET Framework 4.x csc.exe (C# 5 compatible, zero external SDKs).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Play Assistant Setup")]
[assembly: AssemblyDescription("Play Assistant Single-File Installer & Prerequisite Bootstrapper")]
[assembly: AssemblyCompany("Play Assistant Local Project")]
[assembly: AssemblyProduct("Play Assistant")]
[assembly: AssemblyVersion("4.8.32.0")]
[assembly: AssemblyFileVersion("4.8.32.0")]

namespace PlayAssistantInstaller
{
    internal sealed class ExpectedPayloadSpec
    {
        public string RelPath;
        public long SizeBytes;
        public string Sha256Upper;
    }

    internal sealed class InstallerOptions
    {
        public bool Silent;
        public bool SelfTest;
        public bool Uninstall;
        public bool AllowDowngrade = false;
        public bool CreateDesktopShortcut = true;
        public bool ExplicitDesktopShortcutFlag = false;
        public bool CreateStartMenuAndRegistry = true;
        // Default FALSE: never block or trigger UAC/Windows Update DISM before installing PlayAssistant.exe!
        public bool AutoInstallOcr = false;
        public bool LaunchAfterInstall = true;
        public bool UninstallDryRun = false;
        public string InstallDir = "";
        public string AppVersion = "4.8.32-native";
        public string ReleaseBuildId = "";
        public int Port = 39421;
        public int LegacyPort = 4173;
        public string UiLanguage = "";
    }

    internal static class I18n
    {
        public static string NormalizeLang(string raw)
        {
            string s = (raw ?? "").Trim().ToLowerInvariant();
            if (s == "en" || s.StartsWith("en-") || s.StartsWith("en_")) return "en";
            if (s == "zh" || s.StartsWith("zh-") || s.StartsWith("zh_")) return "zh";
            if (s == "ja" || s == "jp" || s.StartsWith("ja-") || s.StartsWith("ja_")) return "ja";
            if (s == "ko" || s.StartsWith("ko-") || s.StartsWith("ko_")) return "ko";
            return "ko";
        }

        public static string DetectSystemLanguage()
        {
            try
            {
                string iso = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName.ToLowerInvariant();
                if (iso == "ko" || iso == "en" || iso == "zh" || iso == "ja") return iso;
                return "en";
            }
            catch
            {
                return "ko";
            }
        }

        public static string T(string lang, string key)
        {
            string l = NormalizeLang(lang);
            if (l == "en") return En(key);
            if (l == "zh") return Zh(key);
            if (l == "ja") return Ja(key);
            return Ko(key);
        }

        private static string Ko(string k)
        {
            switch (k)
            {
                case "win_title": return "Play Assistant v{0} 통합 설치 마법사";
                case "kicker": return "SINGLE-EXE INSTALLER · PURE NATIVE · ZERO PYTHON";
                case "header_title": return "Play Assistant v{0} 설치";
                case "header_sub": return "Python·외부 설치 없이 네이티브 엔진, 인게임 오버레이, 웹 대시보드를 한 번에 구성합니다.";
                case "lang_label": return "표시 언어 (Language)";
                case "pre_title": return "필수 실행 환경 자동 점검";
                case "pre_core": return "✔ 내장 런타임: 순수 네이티브 엔진 + GPU/Win32 오버레이 + 908종 기본 DB 포함";
                case "pre_ocr_checking": return "⏳ Windows OCR 언어 기능 확인 중...";
                case "pre_browser_checking": return "⏳ 웹 앱 창 호스트(Edge/Chrome) 확인 중...";
                case "pre_upgrade_checking": return "⏳ 기존 설치 및 실행 상태 확인 중...";
                case "dir_label": return "설치 폴더 (관리자 권한 불필요 · 개인 데이터는 별도 폴더에 안전 보존)";
                case "btn_browse": return "변경...";
                case "chk_desktop": return "바탕화면에 'Play Assistant' 실행 아이콘 만들기";
                case "chk_start": return "시작 메뉴 및 Windows '설치된 앱(프로그램 제거)'에 등록";
                case "chk_ocr": return "(선택) 설치 후 Windows OCR 언어팩 추가 시도 — 관리자·업데이트 필요 (체크 안 해도 설치됨)";
                case "chk_ocr_ready": return "✔ 선택한 언어의 Windows OCR이 이미 준비되어 추가 설치가 필요 없습니다";
                case "chk_launch": return "설치 완료 후 즉시 Play Assistant 실행";
                case "prog_ready": return "[설치 및 시작]을 누르면 관리자 권한 없이 1~2초 내로 설치가 완료됩니다.";
                case "btn_install": return "설치 및 시작";
                case "btn_cancel": return "취소";
                case "browse_desc": return "Play Assistant를 설치할 폴더를 선택하세요.";
                case "browser_edge": return "Microsoft Edge (--app 무테두리 창 지원)";
                case "browser_chrome": return "Google Chrome (--app 무테두리 창 지원)";
                case "browser_default": return "시스템 기본 브라우저 사용";
                case "browser_prefix_ok": return "✔ 웹 대시보드: ";
                case "browser_prefix_info": return "ℹ 웹 대시보드: ";
                case "upg_running": return "ℹ 실행 중인 이전 버전 감지됨 — 안전 종료 후 무중단 업데이트 (개인 데이터 보존)";
                case "upg_exists": return "ℹ 기존 설치 폴더 감지됨 — 최신 파일로 덮어쓰기 업데이트 (개인 DB 보존)";
                case "upg_clean": return "✔ 신규 클린 설치 준비 완료";
                case "ocr_skip": return "ℹ Windows OCR 사전 확인 생략 — 지금 바로 설치·실행 가능";
                case "ocr_ok": return "✔ Windows OCR 준비 완료: {0} (영문·숫자 겸용)";
                case "ocr_optional_info": return "ℹ Windows OCR 언어팩 미감지({0}) — 지금 바로 설치·실행 가능 (아이콘·지도·나침반 즉시 동작)";
                case "err_dir_title": return "설치 경로 오류";
                case "err_dir_msg": return "설치할 폴더 경로를 입력하세요.";
                case "done_title": return "설치 완료";
                case "done_msg": return "Play Assistant 설치가 완료되었습니다!\n설치 경로: {0}";
                case "err_title": return "설치 오류";
                case "err_msg": return "설치 중 오류가 발생했습니다:\n\n{0}";
                case "st_checking": return "실행 중인 기존 버전 확인 중...";
                case "st_shutdown": return "실행 중인 이전 Play Assistant 인스턴스에 안전 종료를 요청하는 중...";
                case "st_ocr_inst": return "누락된 Windows OCR 언어팩 설치 중...";
                case "st_extracting": return "파일 설치 중 ({0}/{1}): {2}";
                case "st_config": return "선택한 언어 및 기본 포트(39421) 설정 저장 중...";
                case "st_desktop": return "바탕화면 'Play Assistant' 아이콘 생성 중...";
                case "st_start": return "시작 메뉴 및 Windows 설치된 앱 등록 중...";
                case "st_done": return "설치가 완료되었습니다!";
                case "uninst_title": return "Play Assistant 제거";
                case "uninst_confirm": return "Play Assistant 프로그램을 제거하시겠습니까?\n\n설치 폴더: {0}\n(개인 창고 재고·퀘스트 진행도 SQLite 데이터는 안전하게 보존됩니다.)";
                case "uninst_done": return "Play Assistant 제거가 완료되었습니다.";
                default: return k;
            }
        }

        private static string En(string k)
        {
            switch (k)
            {
                case "win_title": return "Play Assistant v{0} Setup Wizard";
                case "kicker": return "SINGLE-EXE INSTALLER · PURE NATIVE · ZERO PYTHON";
                case "header_title": return "Install Play Assistant v{0}";
                case "header_sub": return "Zero Python required — installs native engine, in-game HUD overlay, and local web dashboard.";
                case "lang_label": return "Display Language";
                case "pre_title": return "Prerequisite Self-Check";
                case "pre_core": return "✔ Embedded Runtime: Pure-Rust Native Engine + GPU/Win32 Overlay + Full 908-Item Catalog";
                case "pre_ocr_checking": return "⏳ Checking Windows OCR language packs...";
                case "pre_browser_checking": return "⏳ Checking Web App host (Edge/Chrome)...";
                case "pre_upgrade_checking": return "⏳ Checking existing installation & running instance...";
                case "dir_label": return "Install Folder (No Admin needed · Personal SQLite data is safely preserved)";
                case "btn_browse": return "Browse...";
                case "chk_desktop": return "Create 'Play Assistant' Desktop shortcut";
                case "chk_start": return "Register Start Menu shortcut & Windows 'Installed Apps' uninstaller";
                case "chk_ocr": return "(Optional) Try adding Windows OCR pack after install — needs Admin/Update (not required to install)";
                case "chk_ocr_ready": return "✔ Windows OCR for the selected language is already installed";
                case "chk_launch": return "Launch Play Assistant immediately after installation";
                case "prog_ready": return "Click [Install & Launch] to finish setup in 1–2 seconds (no Admin required).";
                case "btn_install": return "Install & Launch";
                case "btn_cancel": return "Cancel";
                case "browse_desc": return "Select a folder to install Play Assistant.";
                case "browser_edge": return "Microsoft Edge (--app frameless window supported)";
                case "browser_chrome": return "Google Chrome (--app frameless window supported)";
                case "browser_default": return "System default web browser";
                case "browser_prefix_ok": return "✔ Web Dashboard: ";
                case "browser_prefix_info": return "ℹ Web Dashboard: ";
                case "upg_running": return "ℹ Running instance detected — graceful shutdown & seamless upgrade (data preserved)";
                case "upg_exists": return "ℹ Existing install detected — overwrite update (personal DB preserved)";
                case "upg_clean": return "✔ Ready for clean installation";
                case "ocr_skip": return "ℹ Windows OCR pre-check skipped — ready to install & run immediately";
                case "ocr_ok": return "✔ Windows OCR Ready: {0}";
                case "ocr_optional_info": return "ℹ Windows OCR pack not detected ({0}) — installs & runs immediately (icons/maps/compass work right away)";
                case "err_dir_title": return "Invalid Folder";
                case "err_dir_msg": return "Please enter an installation directory path.";
                case "done_title": return "Installation Complete";
                case "done_msg": return "Play Assistant installation is complete!\nInstall Path: {0}";
                case "err_title": return "Installation Error";
                case "err_msg": return "An error occurred during installation:\n\n{0}";
                case "st_checking": return "Checking for running instances...";
                case "st_shutdown": return "Requesting graceful shutdown of existing Play Assistant...";
                case "st_ocr_inst": return "Installing missing Windows OCR language packs...";
                case "st_extracting": return "Installing files ({0}/{1}): {2}";
                case "st_config": return "Saving selected language & port (39421) configuration...";
                case "st_desktop": return "Creating 'Play Assistant' Desktop shortcut...";
                case "st_start": return "Registering Start Menu & Windows Uninstaller...";
                case "st_done": return "Installation complete!";
                case "uninst_title": return "Uninstall Play Assistant";
                case "uninst_confirm": return "Do you want to uninstall Play Assistant?\n\nInstall Folder: {0}\n(Your personal stash/quest SQLite data will be preserved safely.)";
                case "uninst_done": return "Play Assistant has been uninstalled.";
                default: return k;
            }
        }

        private static string Zh(string k)
        {
            switch (k)
            {
                case "win_title": return "Play Assistant v{0} 安装向导";
                case "kicker": return "SINGLE-EXE INSTALLER · PURE NATIVE · ZERO PYTHON";
                case "header_title": return "安装 Play Assistant v{0}";
                case "header_sub": return "无需 Python 或额外环境，一键安装原生引擎、游戏内悬浮窗与本地仪表盘。";
                case "lang_label": return "界面语言 (Language)";
                case "pre_title": return "运行环境自动检测";
                case "pre_core": return "✔ 内置运行时：Rust 纯原生引擎 + GPU/Win32 悬浮窗 + 908种完整物品库";
                case "pre_ocr_checking": return "⏳ 正在检测 Windows OCR 语言包...";
                case "pre_browser_checking": return "⏳ 正在检测网页窗口宿主 (Edge/Chrome)...";
                case "pre_upgrade_checking": return "⏳ 正在检测已有安装及运行状态...";
                case "dir_label": return "安装目录（无需管理员权限 · 个人仓库/任务数据将安全保留）";
                case "btn_browse": return "浏览...";
                case "chk_desktop": return "在桌面创建 'Play Assistant' 快捷方式";
                case "chk_start": return "添加到开始菜单和 Windows 已安装应用（支持卸载）";
                case "chk_ocr": return "（可选）安装后尝试后台添加 Windows OCR 语言包（需管理员权限，不勾选也可直接安装）";
                case "chk_ocr_ready": return "✔ 当前所选语言的 Windows OCR 已就绪，无需额外安装";
                case "chk_launch": return "安装完成后立即启动 Play Assistant";
                case "prog_ready": return "点击 [安装并启动]，无需管理员权限，1~2 秒即可完成安装。";
                case "btn_install": return "安装并启动";
                case "btn_cancel": return "取消";
                case "browse_desc": return "请选择 Play Assistant 的安装目录。";
                case "browser_edge": return "Microsoft Edge（支持无边框 --app 窗口）";
                case "browser_chrome": return "Google Chrome（支持无边框 --app 窗口）";
                case "browser_default": return "使用系统默认浏览器";
                case "browser_prefix_ok": return "✔ 本地仪表盘：";
                case "browser_prefix_info": return "ℹ 本地仪表盘：";
                case "upg_running": return "ℹ 检测到旧版本正在运行 — 将安全关闭并无损覆盖更新（数据保留）";
                case "upg_exists": return "ℹ 检测到已有安装目录 — 将覆盖更新程序文件（个人数据保留）";
                case "upg_clean": return "✔ 已就绪，可进行全新安装";
                case "ocr_skip": return "ℹ 已跳过 OCR 预检 — 可直接安装并运行";
                case "ocr_ok": return "✔ Windows OCR 已就绪：{0}";
                case "ocr_optional_info": return "ℹ 未检测到 Windows OCR 语言包({0}) — 仍可直接安装运行（图标/地图/罗盘立即可用）";
                case "err_dir_title": return "路径错误";
                case "err_dir_msg": return "请输入有效的安装目录路径。";
                case "done_title": return "安装完成";
                case "done_msg": return "Play Assistant 已安装完成！\n安装路径：{0}";
                case "err_title": return "安装出错";
                case "err_msg": return "安装过程中发生错误：\n\n{0}";
                case "st_checking": return "正在检查运行中的实例...";
                case "st_shutdown": return "正在请求安全关闭运行中的旧版本...";
                case "st_ocr_inst": return "正在安装缺失的 Windows OCR 语言包...";
                case "st_extracting": return "正在安装文件 ({0}/{1}): {2}";
                case "st_config": return "正在保存语言偏好及默认端口 (39421)...";
                case "st_desktop": return "正在创建桌面快捷方式...";
                case "st_start": return "正在注册开始菜单与卸载程序...";
                case "st_done": return "安装已完成！";
                case "uninst_title": return "卸载 Play Assistant";
                case "uninst_confirm": return "确定要卸载 Play Assistant 吗？\n\n安装目录：{0}\n（您的个人仓库库存与任务进度 SQLite 数据将被安全保留。）";
                case "uninst_done": return "Play Assistant 已卸载完成。";
                default: return k;
            }
        }

        private static string Ja(string k)
        {
            switch (k)
            {
                case "win_title": return "Play Assistant v{0} セットアップウィザード";
                case "kicker": return "SINGLE-EXE INSTALLER · PURE NATIVE · ZERO PYTHON";
                case "header_title": return "Play Assistant v{0} をインストール";
                case "header_sub": return "Python不要・単一ファイルでネイティブエンジン、ゲーム内HUD、Webダッシュボードを導入します。";
                case "lang_label": return "表示言語 (Language)";
                case "pre_title": return "必須環境の自動チェック";
                case "pre_core": return "✔ 内蔵ランタイム: Rust ネイティブエンジン + GPU/Win32 オーバーレイ + 全908種DB";
                case "pre_ocr_checking": return "⏳ Windows OCR 言語パックを確認中...";
                case "pre_browser_checking": return "⏳ Webアプリホスト (Edge/Chrome) を確認中...";
                case "pre_upgrade_checking": return "⏳ 既存インストール・起動状態を確認中...";
                case "dir_label": return "インストール先フォルダ（管理者権限不要 · 個人DBは別フォルダに安全保存）";
                case "btn_browse": return "変更...";
                case "chk_desktop": return "デスクトップに 'Play Assistant' ショートカットを作成";
                case "chk_start": return "スタートメニューおよび Windows「インストール済みアプリ」に登録";
                case "chk_ocr": return "（任意）インストール後に Windows OCR 言語パック追加を試行（管理者権限必要・未チェックでも即導入可能）";
                case "chk_ocr_ready": return "✔ 選択した言語の Windows OCR は既に準備完了しています";
                case "chk_launch": return "インストール完了後に Play Assistant を起動";
                case "prog_ready": return "[インストールして開始] を押すと管理者権限不要で1〜2秒で完了します。";
                case "btn_install": return "インストールして開始";
                case "btn_cancel": return "キャンセル";
                case "browse_desc": return "Play Assistant のインストール先フォルダを選択してください。";
                case "browser_edge": return "Microsoft Edge (--app 枠なしウィンドウ対応)";
                case "browser_chrome": return "Google Chrome (--app 枠なしウィンドウ対応)";
                case "browser_default": return "既定のWebブラウザを使用";
                case "browser_prefix_ok": return "✔ Webダッシュボード: ";
                case "browser_prefix_info": return "ℹ Webダッシュボード: ";
                case "upg_running": return "ℹ 起動中の旧バージョンを検出 — 安全終了後にシームレス更新（データ保持）";
                case "upg_exists": return "ℹ 既存フォルダを検出 — 最新版へ上書き更新（個人DB保持）";
                case "upg_clean": return "✔ 新規クリーンインストールの準備完了";
                case "ocr_skip": return "ℹ Windows OCR 事前チェック省略 — このまま即インストール・起動可能";
                case "ocr_ok": return "✔ Windows OCR 準備完了: {0}";
                case "ocr_optional_info": return "ℹ Windows OCR 言語パック未検出({0}) — このまま即インストール・起動可能（アイコン/地図/コンパス動作）";
                case "err_dir_title": return "パスエラー";
                case "err_dir_msg": return "インストール先フォルダを入力してください。";
                case "done_title": return "インストール完了";
                case "done_msg": return "Play Assistant のインストールが完了しました！\nインストール先: {0}";
                case "err_title": return "インストールエラー";
                case "err_msg": return "インストール中にエラーが発生しました:\n\n{0}";
                case "st_checking": return "起動中の既存バージョンを確認中...";
                case "st_shutdown": return "起動中の旧 Play Assistant に安全終了を要求中...";
                case "st_ocr_inst": return "不足している Windows OCR 言語パックを導入中...";
                case "st_extracting": return "ファイルを展開中 ({0}/{1}): {2}";
                case "st_config": return "選択した言語とポート (39421) 設定を保存中...";
                case "st_desktop": return "デスクトップショートカットを作成中...";
                case "st_start": return "スタートメニューおよびアンインストーラーを登録中...";
                case "st_done": return "インストールが完了しました！";
                case "uninst_title": return "Play Assistant のアンインストール";
                case "uninst_confirm": return "Play Assistant をアンインストールしますか？\n\nインストール先: {0}\n（個人の倉庫在庫・クエスト進捗SQLiteデータは安全に保持されます。）";
                case "uninst_done": return "Play Assistant のアンインストールが完了しました。";
                default: return k;
            }
        }
    }

    internal static class InstallerCore
    {
        public const string PayloadResourceName = "PlayAssistantPayload.zip";
        public const string VersionResourceName = "PlayAssistantVersion.txt";
        public const string UninstallRegSubKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\PlayAssistant";
        public const string InstallManifestFileName = "INSTALL_MANIFEST.json";
        public static readonly string[] LegacyOnlyBinaryNames = new string[]
        {
            "PlayAssistant.exe",
            "Uninstall_PlayAssistant.exe"
        };

        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();

        public static string ComputeFileSha256Upper(string filePath)
        {
            using (FileStream fs = new FileStream(filePath, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(fs);
                StringBuilder sb = new StringBuilder(hash.Length * 2);
                for (int i = 0; i < hash.Length; i++) sb.Append(hash[i].ToString("X2", CultureInfo.InvariantCulture));
                return sb.ToString();
            }
        }

        public static bool ReadEmbeddedBuildMetadata(
            out string appVersion,
            out string releaseBuildId,
            out Dictionary<string, ExpectedPayloadSpec> expectedFiles)
        {
            appVersion = "4.8.32";
            releaseBuildId = "4.8.32-bare-csc";
            expectedFiles = new Dictionary<string, ExpectedPayloadSpec>(StringComparer.OrdinalIgnoreCase);
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream s = asm.GetManifestResourceStream(VersionResourceName))
                {
                    if (s == null) return false;
                    releaseBuildId = "";
                    using (StreamReader sr = new StreamReader(s, Encoding.UTF8))
                    {
                        string text = sr.ReadToEnd();
                        string[] lines = text.Split(new char[] { '\r', '\n' }, StringSplitOptions.RemoveEmptyEntries);
                        for (int i = 0; i < lines.Length; i++)
                        {
                            string ln = lines[i].Trim();
                            if (string.IsNullOrEmpty(ln)) continue;
                            if (i == 0 && !ln.Contains("="))
                            {
                                appVersion = ln;
                                continue;
                            }
                            if (ln.StartsWith("release_build_id=", StringComparison.OrdinalIgnoreCase))
                            {
                                releaseBuildId = ln.Substring("release_build_id=".Length).Trim();
                            }
                            else if (ln.StartsWith("file=", StringComparison.OrdinalIgnoreCase))
                            {
                                string rest = ln.Substring("file=".Length).Trim();
                                string[] parts = rest.Split('|');
                                if (parts.Length >= 3)
                                {
                                    long sz;
                                    if (long.TryParse(parts[1].Trim(), NumberStyles.Integer, CultureInfo.InvariantCulture, out sz))
                                    {
                                        ExpectedPayloadSpec spec = new ExpectedPayloadSpec();
                                        spec.RelPath = parts[0].Trim().Replace('\\', '/');
                                        spec.SizeBytes = sz;
                                        spec.Sha256Upper = parts[2].Trim().ToUpperInvariant();
                                        expectedFiles[spec.RelPath] = spec;
                                    }
                                }
                            }
                        }
                    }
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        public static string ReadEmbeddedVersion()
        {
            string ver, bid;
            Dictionary<string, ExpectedPayloadSpec> exp;
            ReadEmbeddedBuildMetadata(out ver, out bid, out exp);
            return ver;
        }

        public static bool TryParseSemverTuple(string raw, out int maj, out int min, out int pat)
        {
            maj = 0; min = 0; pat = 0;
            string s = (raw ?? "").Trim();
            if (s.StartsWith("v", StringComparison.OrdinalIgnoreCase)) s = s.Substring(1);
            int dash = s.IndexOf('-');
            if (dash > 0) s = s.Substring(0, dash);
            string[] segs = s.Split('.');
            if (segs.Length != 3) return false;
            return int.TryParse(segs[0], out maj)
                && int.TryParse(segs[1], out min)
                && int.TryParse(segs[2], out pat);
        }

        public static int CompareSemver(string a, string b)
        {
            int am, an, ap, bm, bn, bp;
            if (!TryParseSemverTuple(a, out am, out an, out ap)) return 0;
            if (!TryParseSemverTuple(b, out bm, out bn, out bp)) return 0;
            if (am != bm) return am < bm ? -1 : 1;
            if (an != bn) return an < bn ? -1 : 1;
            if (ap != bp) return ap < bp ? -1 : 1;
            return 0;
        }

        public static bool TryReadExistingManifestMeta(string installDir, out string existingVer, out string existingBuildId)
        {
            existingVer = "";
            existingBuildId = "";
            try
            {
                string mfPath = Path.Combine(installDir, InstallManifestFileName);
                if (!File.Exists(mfPath)) return false;
                string raw = File.ReadAllText(mfPath, Encoding.UTF8);
                Match mv = Regex.Match(raw, "\"version\"\\s*:\\s*\"([^\"]*)\"");
                if (mv.Success) existingVer = mv.Groups[1].Value.Trim();
                Match mb = Regex.Match(raw, "\"release_build_id\"\\s*:\\s*\"([^\"]*)\"");
                if (mb.Success) existingBuildId = mb.Groups[1].Value.Trim();
                return !string.IsNullOrEmpty(existingVer);
            }
            catch
            {
                return false;
            }
        }

        public static string DefaultInstallDir()
        {
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            if (string.IsNullOrEmpty(localAppData))
            {
                localAppData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "AppData", "Local");
            }
            return Path.Combine(localAppData, "Programs", "PlayAssistant");
        }

        public static void SaveLauncherLanguageAndPort(string uiLang, int port)
        {
            try
            {
                string normLang = I18n.NormalizeLang(uiLang);
                string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                if (string.IsNullOrEmpty(localAppData))
                {
                    localAppData = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "AppData", "Local");
                }
                string cfgDir = Path.Combine(localAppData, "PlayAssistant");
                Directory.CreateDirectory(cfgDir);
                string cfgPath = Path.Combine(cfgDir, "launcher_config.json");

                if (File.Exists(cfgPath))
                {
                    string raw = File.ReadAllText(cfgPath, Encoding.UTF8);
                    // Update or insert ui_language
                    if (Regex.IsMatch(raw, "\"ui_language\"\\s*:\\s*\"[^\"]*\""))
                    {
                        raw = Regex.Replace(raw, "\"ui_language\"\\s*:\\s*\"[^\"]*\"", "\"ui_language\": \"" + normLang + "\"");
                    }
                    else
                    {
                        int brace = raw.LastIndexOf('}');
                        if (brace > 0)
                        {
                            string before = raw.Substring(0, brace).TrimEnd();
                            string comma = before.EndsWith("{") ? "" : ",";
                            raw = before + comma + "\r\n  \"ui_language\": \"" + normLang + "\"\r\n}";
                        }
                    }
                    // Upgrade legacy 4173 port to 39421 cleanly
                    raw = Regex.Replace(raw, "\"port\"\\s*:\\s*4173\\b", "\"port\": " + port.ToString(CultureInfo.InvariantCulture));
                    File.WriteAllText(cfgPath, raw, new UTF8Encoding(false));
                }
                else
                {
                    string fresh =
                        "{\r\n" +
                        "  \"active_game_id\": \"hunger\",\r\n" +
                        "  \"port\": " + port.ToString(CultureInfo.InvariantCulture) + ",\r\n" +
                        "  \"ui_language\": \"" + normLang + "\",\r\n" +
                        "  \"skip_hub_on_startup\": true,\r\n" +
                        "  \"start_minimized_to_tray\": false,\r\n" +
                        "  \"acknowledged_policies\": {}\r\n" +
                        "}\r\n";
                    File.WriteAllText(cfgPath, fresh, new UTF8Encoding(false));
                }
            }
            catch { }
        }

        public static bool CheckRunningCompanionWithPid(int port, out int remotePid)
        {
            remotePid = 0;
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/health", port));
                req.Method = "GET";
                req.Timeout = 550;
                req.ReadWriteTimeout = 550;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    if (resp.StatusCode != HttpStatusCode.OK) return false;
                    using (Stream s = resp.GetResponseStream())
                    {
                        if (s == null) return false;
                        using (StreamReader sr = new StreamReader(s, Encoding.UTF8))
                        {
                            string body = sr.ReadToEnd();
                            bool isPa = body.IndexOf("\"play_assistant\"", StringComparison.OrdinalIgnoreCase) >= 0
                                || body.IndexOf("\"pure_rust_native_phase_c\"", StringComparison.OrdinalIgnoreCase) >= 0
                                || body.IndexOf("\"native_phase_c\"", StringComparison.OrdinalIgnoreCase) >= 0
                                || body.IndexOf("\"app_title_prefix\"", StringComparison.OrdinalIgnoreCase) >= 0;
                            if (!isPa) return false;
                            Match mp = Regex.Match(body, "\"pid\"\\s*:\\s*(\\d+)");
                            if (mp.Success)
                            {
                                int.TryParse(mp.Groups[1].Value, NumberStyles.Integer, CultureInfo.InvariantCulture, out remotePid);
                            }
                            return true;
                        }
                    }
                }
            }
            catch
            {
                return false;
            }
        }

        public static bool CheckRunningCompanion(int port)
        {
            int pid;
            return CheckRunningCompanionWithPid(port, out pid);
        }

        /// Verify that the PID listening on `port` actually belongs to a PlayAssistant executable
        /// owned by the current user session targeting `installDir` (never shuts down unrelated apps by port!).
        private static bool VerifyOwnedCompanionProcess(int remotePid, string installDir)
        {
            if (remotePid <= 0) return false;
            int mySession = Process.GetCurrentProcess().SessionId;
            string targetRoot = string.IsNullOrEmpty(installDir) ? "" : NormalizeDirPrefix(installDir);
            try
            {
                using (Process p = Process.GetProcessById(remotePid))
                {
                    if (p.SessionId != mySession) return false;
                    string pName = p.ProcessName ?? "";
                    string modPath = "";
                    try { modPath = Path.GetFullPath(p.MainModule.FileName); } catch { }
                    if (!string.IsNullOrEmpty(targetRoot) && !string.IsNullOrEmpty(modPath))
                    {
                        return modPath.StartsWith(targetRoot, StringComparison.OrdinalIgnoreCase);
                    }
                    return pName.StartsWith("PlayAssistant", StringComparison.OrdinalIgnoreCase);
                }
            }
            catch
            {
                return false;
            }
        }

        public static void RequestGracefulShutdown(int port, int legacyPort, string installDir, string lang, Action<string> log)
        {
            int[] portsToCheck = (legacyPort > 0 && legacyPort != port)
                ? new int[] { port, legacyPort }
                : new int[] { port };

            foreach (int pCheck in portsToCheck)
            {
                int remotePid;
                if (CheckRunningCompanionWithPid(pCheck, out remotePid) && VerifyOwnedCompanionProcess(remotePid, installDir))
                {
                    if (log != null) log(I18n.T(lang, "st_shutdown"));
                    try
                    {
                        byte[] body = Encoding.UTF8.GetBytes("{\"reason\":\"installer_upgrade\"}");
                        HttpWebRequest req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/system/shutdown", pCheck));
                        req.Method = "POST";
                        req.ContentType = "application/json";
                        req.ContentLength = body.Length;
                        req.Timeout = 1000;
                        using (Stream reqStream = req.GetRequestStream())
                        {
                            reqStream.Write(body, 0, body.Length);
                        }
                        using (WebResponse resp = req.GetResponse()) { }
                    }
                    catch { }

                    DateTime deadline = DateTime.UtcNow.AddSeconds(4.0);
                    while (DateTime.UtcNow < deadline)
                    {
                        if (!CheckRunningCompanion(pCheck)) break;
                        Thread.Sleep(150);
                    }
                }
            }

            if (string.IsNullOrEmpty(installDir) || !Directory.Exists(installDir)) return;
            string fullRoot = NormalizeDirPrefix(installDir);
            int selfPid = Process.GetCurrentProcess().Id;

            foreach (string procName in new string[] { "PlayAssistant", "PlayAssistant_Portable", "PlayAssistant_Diag" })
            {
                Process[] procs = Process.GetProcessesByName(procName);
                foreach (Process p in procs)
                {
                    try
                    {
                        if (p.Id == selfPid) continue;
                        string modPath = "";
                        try { modPath = Path.GetFullPath(p.MainModule.FileName); } catch { }
                        if (!string.IsNullOrEmpty(modPath) && modPath.StartsWith(fullRoot, StringComparison.OrdinalIgnoreCase))
                        {
                            try { p.CloseMainWindow(); } catch { }
                            if (!p.WaitForExit(1500))
                            {
                                try { p.Kill(); p.WaitForExit(1500); } catch { }
                            }
                        }
                    }
                    catch { }
                    finally { p.Dispose(); }
                }
            }
        }

        public static void CheckWindowsOcr(out bool checkedOk, out bool hasKo, out bool hasEn, out bool hasZh, out bool hasJa, out string tagsSummary)
        {
            checkedOk = false;
            hasKo = false;
            hasEn = false;
            hasZh = false;
            hasJa = false;
            tagsSummary = "";

            // 1) Fast (< 2ms), zero-PowerShell read-only check of Windows Component Based Servicing (CBS) Registry!
            try
            {
                using (RegistryKey hklm64 = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, RegistryView.Registry64))
                using (RegistryKey cbs = hklm64.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\Packages"))
                {
                    if (cbs != null)
                    {
                        string[] subNames = cbs.GetSubKeyNames();
                        if (subNames != null && subNames.Length > 0)
                        {
                            checkedOk = true;
                            List<string> foundTags = new List<string>();
                            for (int i = 0; i < subNames.Length; i++)
                            {
                                string sn = subNames[i];
                                if (sn.IndexOf("LanguageFeatures-OCR-", StringComparison.OrdinalIgnoreCase) < 0) continue;
                                using (RegistryKey pkg = cbs.OpenSubKey(sn))
                                {
                                    if (pkg == null) continue;
                                    object stObj = pkg.GetValue("CurrentState");
                                    int st = 0;
                                    if (stObj != null)
                                    {
                                        try { st = Convert.ToInt32(stObj, CultureInfo.InvariantCulture); } catch { st = 0; }
                                    }
                                    // CBS CurrentState: 112 (0x70) = Installed, 96 (0x60) = InstallPending
                                    if (st != 112 && st != 96) continue;
                                }
                                string low = sn.ToLowerInvariant();
                                if (low.IndexOf("-ocr-ko-", StringComparison.Ordinal) >= 0) { hasKo = true; if (!foundTags.Contains("ko-KR")) foundTags.Add("ko-KR"); }
                                if (low.IndexOf("-ocr-en-", StringComparison.Ordinal) >= 0) { hasEn = true; if (!foundTags.Contains("en-US")) foundTags.Add("en-US"); }
                                if (low.IndexOf("-ocr-zh-", StringComparison.Ordinal) >= 0) { hasZh = true; if (!foundTags.Contains("zh-CN")) foundTags.Add("zh-CN"); }
                                if (low.IndexOf("-ocr-ja-", StringComparison.Ordinal) >= 0) { hasJa = true; if (!foundTags.Contains("ja-JP")) foundTags.Add("ja-JP"); }
                            }
                            tagsSummary = string.Join(",", foundTags.ToArray());
                            if (foundTags.Count > 0) return;
                        }
                    }
                }
            }
            catch { }

            // 2) Fallback: query WinRT OcrEngine::AvailableRecognizerLanguages via PowerShell (short 2.5s cap)
            try
            {
                string psCmd =
                    "Add-Type -AssemblyName System.Runtime.WindowsRuntime | Out-Null; " +
                    "$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]; " +
                    "@([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag }) -join ','";
                ProcessStartInfo psi = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command \"" + psCmd + "\"");
                psi.CreateNoWindow = true;
                psi.UseShellExecute = false;
                psi.RedirectStandardOutput = true;
                psi.RedirectStandardError = true;
                using (Process proc = Process.Start(psi))
                {
                    if (proc != null && proc.WaitForExit(2500))
                    {
                        string stdout = proc.StandardOutput.ReadToEnd().Trim();
                        checkedOk = (proc.ExitCode == 0);
                        tagsSummary = stdout;
                        if (!string.IsNullOrEmpty(stdout))
                        {
                            string[] parts = stdout.Split(new char[] { ',' }, StringSplitOptions.RemoveEmptyEntries);
                            foreach (string raw in parts)
                            {
                                string t = raw.Trim().ToLowerInvariant();
                                if (t == "ko" || t.StartsWith("ko-")) hasKo = true;
                                if (t == "en" || t.StartsWith("en-")) hasEn = true;
                                if (t == "zh" || t.StartsWith("zh-")) hasZh = true;
                                if (t == "ja" || t.StartsWith("ja-")) hasJa = true;
                            }
                        }
                    }
                }
            }
            catch { }
        }

        /// Evaluate whether the user's selected UI language already has its primary Windows OCR engine ready.
        /// IMPORTANT: On Korean/Chinese/Japanese Windows PCs, `ko-KR`/`zh-CN`/`ja-JP` OCR ALREADY recognizes
        /// ASCII English & digits and `pa-vision` falls back automatically — so NEVER falsely flag missing `en-US`!
        public static void EvaluateOcrForLanguage(
            string lang,
            bool hasKo,
            bool hasEn,
            bool hasZh,
            bool hasJa,
            out bool primaryReady,
            out string primaryTag,
            out string readySummary)
        {
            string l = I18n.NormalizeLang(lang);
            List<string> ready = new List<string>();
            if (hasKo) ready.Add("ko-KR");
            if (hasEn) ready.Add("en-US");
            if (hasZh) ready.Add("zh-CN");
            if (hasJa) ready.Add("ja-JP");
            readySummary = string.Join(" · ", ready.ToArray());

            if (l == "ko") { primaryReady = hasKo; primaryTag = "ko-KR"; }
            else if (l == "zh") { primaryReady = hasZh; primaryTag = "zh-CN"; }
            else if (l == "ja") { primaryReady = hasJa; primaryTag = "ja-JP"; }
            else { primaryReady = hasEn || hasKo || hasZh || hasJa; primaryTag = "en-US"; }
        }

        public static float ComputeSafeDpiScale(int baseW, int baseH, float rawDpi, int workW, int workH)
        {
            float s = rawDpi / 96.0f;
            if (s < 1.0f) s = 1.0f;
            if (s > 2.25f) s = 2.25f;
            if (workW > 400 && baseW > 0)
            {
                float maxW = (workW - 36.0f) / (float)baseW;
                if (maxW >= 0.85f && s > maxW) s = maxW;
            }
            if (workH > 400 && baseH > 0)
            {
                float maxH = (workH - 56.0f) / (float)baseH;
                if (maxH >= 0.85f && s > maxH) s = maxH;
            }
            return s;
        }

        public static bool DetectAppBrowser(string lang, out string browserLabel)
        {
            string[] candidates = new string[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Google\Chrome\Application\chrome.exe")
            };
            foreach (string c in candidates)
            {
                if (!string.IsNullOrEmpty(c) && File.Exists(c))
                {
                    browserLabel = c.IndexOf("msedge.exe", StringComparison.OrdinalIgnoreCase) >= 0
                        ? I18n.T(lang, "browser_edge")
                        : I18n.T(lang, "browser_chrome");
                    return true;
                }
            }
            browserLabel = I18n.T(lang, "browser_default");
            return false;
        }

        /// Non-blocking optional post-install Windows OCR capability starter.
        /// NEVER blocks Setup completion or PlayAssistant.exe launch, and NEVER uses hidden elevated PowerShell.
        public static void TryStartOptionalOcrInstallAsync(string primaryTag, string lang, Action<string> log)
        {
            string capName = "";
            if (primaryTag == "ko-KR") capName = "Language.OCR~~~ko-KR~0.0.1.0";
            else if (primaryTag == "en-US") capName = "Language.OCR~~~en-US~0.0.1.0";
            else if (primaryTag == "zh-CN") capName = "Language.OCR~~~zh-CN~0.0.1.0";
            else if (primaryTag == "ja-JP") capName = "Language.OCR~~~ja-JP~0.0.1.0";
            if (string.IsNullOrEmpty(capName)) return;

            if (log != null) log(I18n.T(lang, "st_ocr_inst"));
            try
            {
                string psCmd = "Write-Host 'Windows OCR (" + primaryTag + ") installing via Windows Update...'; " +
                               "Add-WindowsCapability -Online -Name '" + capName + "' | Out-Null";
                ProcessStartInfo psi = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -Command \"" + psCmd + "\"");
                psi.Verb = "runas";
                psi.UseShellExecute = true;
                psi.WindowStyle = ProcessWindowStyle.Normal;
                Process.Start(psi);
            }
            catch { }
        }

        public static string NormalizeDirPrefix(string dir)
        {
            string full = Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            return full + Path.DirectorySeparatorChar;
        }

        public static int RunSelfTest(string version, string releaseBuildId)
        {
            string embVer, embBid;
            Dictionary<string, ExpectedPayloadSpec> expectedSpecs;
            bool hasVerResource = ReadEmbeddedBuildMetadata(out embVer, out embBid, out expectedSpecs);

            Assembly asm = Assembly.GetExecutingAssembly();
            using (Stream s = asm.GetManifestResourceStream(PayloadResourceName))
            {
                if (s == null)
                {
                    Console.WriteLine("{\"ok\":false,\"error\":\"missing_payload_resource\"}");
                    return 2;
                }
                int count = 0;
                bool hasMainExe = false;
                bool hasUninstaller = false;
                bool payloadHashesMatch = !hasVerResource || expectedSpecs.Count >= 2;
                long totalUncompressed = 0;
                using (ZipArchive za = new ZipArchive(s, ZipArchiveMode.Read))
                {
                    foreach (ZipArchiveEntry e in za.Entries)
                    {
                        if (string.IsNullOrEmpty(e.Name)) continue;
                        count++;
                        totalUncompressed += e.Length;
                        string norm = e.FullName.Replace('\\', '/');
                        if (string.Equals(norm, "PlayAssistant.exe", StringComparison.OrdinalIgnoreCase)) hasMainExe = true;
                        if (string.Equals(norm, "Uninstall_PlayAssistant.exe", StringComparison.OrdinalIgnoreCase)) hasUninstaller = true;
                        ExpectedPayloadSpec exp;
                        if (expectedSpecs.TryGetValue(norm, out exp))
                        {
                            using (Stream es = e.Open())
                            using (SHA256 sha = SHA256.Create())
                            {
                                byte[] digest = sha.ComputeHash(es);
                                StringBuilder hsb = new StringBuilder(64);
                                for (int bi = 0; bi < digest.Length; bi++) hsb.Append(digest[bi].ToString("X2", CultureInfo.InvariantCulture));
                                if (e.Length != exp.SizeBytes || !string.Equals(hsb.ToString(), exp.Sha256Upper, StringComparison.OrdinalIgnoreCase))
                                {
                                    payloadHashesMatch = false;
                                }
                            }
                        }
                    }
                }
                InstallerOptions defOpts = new InstallerOptions();
                bool koOnlyReady;
                string koTag, koSummary;
                EvaluateOcrForLanguage("ko", true, false, false, false, out koOnlyReady, out koTag, out koSummary);
                bool koMissingNonBlocking;
                string koMissTag, koMissSummary;
                EvaluateOcrForLanguage("ko", false, false, false, false, out koMissingNonBlocking, out koMissTag, out koMissSummary);

                // Verify high-DPI layout scaling keeps [Install & Launch] button (y=550, h=42 => bottom 592 <= 624) strictly inside ClientSize (660x624) across 100%~200% & 1366x768!
                bool dpiOk = true;
                float[,] dpiCases = new float[,]
                {
                    { 96f, 1920f, 1040f },
                    { 120f, 1920f, 1040f },
                    { 144f, 2560f, 1400f },
                    { 192f, 3840f, 2100f },
                    { 144f, 1366f, 728f }
                };
                for (int c = 0; c < 5; c++)
                {
                    float sc = ComputeSafeDpiScale(660, 624, dpiCases[c, 0], (int)dpiCases[c, 1], (int)dpiCases[c, 2]);
                    int clientH = (int)Math.Round(624 * sc);
                    int btnBottom = (int)Math.Round(550 * sc) + (int)Math.Round(42 * sc);
                    if (btnBottom > clientH || clientH > (int)dpiCases[c, 2]) dpiOk = false;
                }

                // Isolated temp-folder self-test of AtomicStageVerifyAndSwap (hash mismatch, locked target, manifest write denial -> 100% rollback, 0 host touches!)
                bool atomicRollbackOk = RunIsolatedAtomicRollbackSelfTest();

                bool ok = count >= 2
                    && hasMainExe
                    && hasUninstaller
                    && payloadHashesMatch
                    && !string.IsNullOrEmpty(releaseBuildId)
                    && !defOpts.AutoInstallOcr
                    && koOnlyReady
                    && !koMissingNonBlocking
                    && dpiOk
                    && atomicRollbackOk;
                Console.WriteLine(string.Format(
                    "{{\"ok\":{0},\"version\":\"{1}\",\"release_build_id\":\"{2}\",\"port\":39421,\"languages\":[\"ko\",\"en\",\"zh\",\"ja\"],\"payload_entries\":{3},\"has_main_exe\":{4},\"has_uninstaller\":{5},\"payload_hashes_verified\":{6},\"atomic_rollback_self_test\":{7},\"auto_install_ocr_default\":{8},\"ko_without_en_ready\":{9},\"dpi_scale_bounds_ok\":{10},\"uncompressed_bytes\":{11}}}",
                    ok ? "true" : "false",
                    version,
                    releaseBuildId,
                    count,
                    hasMainExe ? "true" : "false",
                    hasUninstaller ? "true" : "false",
                    payloadHashesMatch ? "true" : "false",
                    atomicRollbackOk ? "true" : "false",
                    defOpts.AutoInstallOcr ? "true" : "false",
                    koOnlyReady ? "true" : "false",
                    dpiOk ? "true" : "false",
                    totalUncompressed
                ));
                return ok ? 0 : 1;
            }
        }

        private static bool RunIsolatedAtomicRollbackSelfTest()
        {
            string sbRoot = Path.Combine(Path.GetTempPath(), "pa_atomic_selftest_" + Guid.NewGuid().ToString("N"));
            try
            {
                Directory.CreateDirectory(sbRoot);
                string instDir = Path.Combine(sbRoot, "app");
                Directory.CreateDirectory(instDir);
                string oldExe = Path.Combine(instDir, "PlayAssistant.exe");
                byte[] oldBytes = Encoding.UTF8.GetBytes("OLD_BINARY_4_8_28_PAYLOAD");
                File.WriteAllBytes(oldExe, oldBytes);
                string oldMf = "{\r\n  \"version\": \"4.8.28-native\",\r\n  \"release_build_id\": \"old-id\"\r\n}\r\n";
                File.WriteAllText(Path.Combine(instDir, InstallManifestFileName), oldMf, new UTF8Encoding(false));

                byte[] newExeBytes = Encoding.UTF8.GetBytes("NEW_BINARY_4_8_30_VERIFIED_PAYLOAD");
                string fakeZipPath = Path.Combine(sbRoot, "payload.zip");
                using (FileStream fs = new FileStream(fakeZipPath, FileMode.Create, FileAccess.Write))
                using (ZipArchive za = new ZipArchive(fs, ZipArchiveMode.Create))
                {
                    ZipArchiveEntry e1 = za.CreateEntry("PlayAssistant.exe");
                    using (Stream s1 = e1.Open()) s1.Write(newExeBytes, 0, newExeBytes.Length);
                }
                string newSha;
                using (SHA256 sha = SHA256.Create())
                {
                    byte[] h = sha.ComputeHash(newExeBytes);
                    StringBuilder sb = new StringBuilder(64);
                    for (int i = 0; i < h.Length; i++) sb.Append(h[i].ToString("X2", CultureInfo.InvariantCulture));
                    newSha = sb.ToString();
                }

                // Case A: Expected SHA mismatch -> throws before touching oldExe
                Dictionary<string, ExpectedPayloadSpec> badSpecs = new Dictionary<string, ExpectedPayloadSpec>(StringComparer.OrdinalIgnoreCase);
                ExpectedPayloadSpec bs = new ExpectedPayloadSpec();
                bs.RelPath = "PlayAssistant.exe";
                bs.SizeBytes = newExeBytes.Length;
                bs.Sha256Upper = new string('0', 64);
                badSpecs["PlayAssistant.exe"] = bs;
                bool threwMismatch = false;
                try
                {
                    using (FileStream pfs = new FileStream(fakeZipPath, FileMode.Open, FileAccess.Read))
                    {
                        List<string> rf;
                        long tb;
                        string esha;
                        AtomicStageVerifyAndSwap(pfs, instDir, "4.8.30-native", "new-id", badSpecs, "ko", null, null, out rf, out tb, out esha);
                    }
                }
                catch { threwMismatch = true; }
                if (!threwMismatch) return false;
                if (Encoding.UTF8.GetString(File.ReadAllBytes(oldExe)) != "OLD_BINARY_4_8_28_PAYLOAD") return false;

                // Case B: Manifest write denial (INSTALL_MANIFEST.json locked exclusively) -> rolls back PlayAssistant.exe to OLD_BINARY!
                Dictionary<string, ExpectedPayloadSpec> goodSpecs = new Dictionary<string, ExpectedPayloadSpec>(StringComparer.OrdinalIgnoreCase);
                ExpectedPayloadSpec gs = new ExpectedPayloadSpec();
                gs.RelPath = "PlayAssistant.exe";
                gs.SizeBytes = newExeBytes.Length;
                gs.Sha256Upper = newSha;
                goodSpecs["PlayAssistant.exe"] = gs;

                bool threwManifestLock = false;
                using (FileStream lockMf = new FileStream(Path.Combine(instDir, InstallManifestFileName), FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                {
                    try
                    {
                        using (FileStream pfs = new FileStream(fakeZipPath, FileMode.Open, FileAccess.Read))
                        {
                            List<string> rf;
                            long tb;
                            string esha;
                            AtomicStageVerifyAndSwap(pfs, instDir, "4.8.30-native", "new-id", goodSpecs, "ko", null, null, out rf, out tb, out esha);
                        }
                    }
                    catch { threwManifestLock = true; }
                }
                if (!threwManifestLock) return false;
                if (Encoding.UTF8.GetString(File.ReadAllBytes(oldExe)) != "OLD_BINARY_4_8_28_PAYLOAD") return false;

                // Case C: Normal atomic install -> swaps binary, re-verifies SHA on disk, writes INSTALL_MANIFEST.json with release_build_id!
                using (FileStream pfs = new FileStream(fakeZipPath, FileMode.Open, FileAccess.Read))
                {
                    List<string> rf;
                    long tb;
                    string esha;
                    AtomicStageVerifyAndSwap(pfs, instDir, "4.8.30-native", "new-id-ok", goodSpecs, "ko", null, null, out rf, out tb, out esha);
                    if (esha != newSha) return false;
                }
                if (Encoding.UTF8.GetString(File.ReadAllBytes(oldExe)) != "NEW_BINARY_4_8_30_VERIFIED_PAYLOAD") return false;
                string exVer, exBid;
                if (!TryReadExistingManifestMeta(instDir, out exVer, out exBid)) return false;
                return exVer == "4.8.30-native" && exBid == "new-id-ok";
            }
            catch
            {
                return false;
            }
            finally
            {
                try { if (Directory.Exists(sbRoot)) Directory.Delete(sbRoot, true); } catch { }
            }
        }

        public static void CreateShortcut(string lnkPath, string targetExe, string workDir, string description)
        {
            string parent = Path.GetDirectoryName(lnkPath);
            if (!string.IsNullOrEmpty(parent) && !Directory.Exists(parent))
            {
                Directory.CreateDirectory(parent);
            }
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null) throw new InvalidOperationException("WScript.Shell COM unavailable.");
            object shell = Activator.CreateInstance(shellType);
            object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
            Type scType = sc.GetType();
            scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, sc, new object[] { targetExe });
            scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, sc, new object[] { workDir });
            scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, sc, new object[] { targetExe + ",0" });
            scType.InvokeMember("Description", BindingFlags.SetProperty, null, sc, new object[] { description });
            scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, sc, null);
        }

        public static void RemoveShortcutIfTargetingDir(string lnkPath, string installDir)
        {
            try
            {
                if (!File.Exists(lnkPath)) return;
                string prefix = NormalizeDirPrefix(installDir);
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                if (shellType == null) return;
                object shell = Activator.CreateInstance(shellType);
                object sc = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
                Type scType = sc.GetType();
                string target = Convert.ToString(scType.InvokeMember("TargetPath", BindingFlags.GetProperty, null, sc, null) ?? "");
                if (!string.IsNullOrEmpty(target))
                {
                    string fullTarget = Path.GetFullPath(target);
                    if (fullTarget.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
                    {
                        File.Delete(lnkPath);
                    }
                }
            }
            catch { }
        }

        public static void RegisterUninstallerRegistry(string installDir, string mainExe, string uninstallerExe, string version, string releaseBuildId, long sizeBytes)
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallRegSubKey))
            {
                if (key == null) throw new InvalidOperationException("Unable to open HKCU Uninstall registry key.");
                key.SetValue("DisplayName", "Play Assistant");
                key.SetValue("DisplayVersion", version);
                if (!string.IsNullOrEmpty(releaseBuildId))
                {
                    key.SetValue("Comments", "release_build_id=" + releaseBuildId);
                }
                key.SetValue("Publisher", "HUNGER Play Assistant");
                key.SetValue("DisplayIcon", mainExe + ",0");
                key.SetValue("InstallLocation", Path.GetFullPath(installDir));
                key.SetValue("UninstallString", "\"" + uninstallerExe + "\" --uninstall");
                key.SetValue("QuietUninstallString", "\"" + uninstallerExe + "\" --uninstall --silent");
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                int estimatedKb = (int)Math.Max(1024L, sizeBytes / 1024L);
                key.SetValue("EstimatedSize", estimatedKb, RegistryValueKind.DWord);
            }
        }

        private static Dictionary<string, object> CaptureUninstallRegistrySnapshot(out bool existed)
        {
            existed = false;
            Dictionary<string, object> snap = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallRegSubKey, false))
                {
                    if (key == null) return snap;
                    existed = true;
                    foreach (string name in key.GetValueNames())
                    {
                        snap[name] = key.GetValue(name);
                    }
                }
            }
            catch { }
            return snap;
        }

        private static void RestoreUninstallRegistrySnapshot(bool existed, Dictionary<string, object> snap)
        {
            try
            {
                if (!existed)
                {
                    Registry.CurrentUser.DeleteSubKeyTree(UninstallRegSubKey, false);
                    return;
                }
                using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallRegSubKey))
                {
                    if (key == null) return;
                    foreach (string existing in key.GetValueNames())
                    {
                        if (!snap.ContainsKey(existing))
                        {
                            try { key.DeleteValue(existing, false); } catch { }
                        }
                    }
                    foreach (KeyValuePair<string, object> kv in snap)
                    {
                        if (kv.Value is int) key.SetValue(kv.Key, kv.Value, RegistryValueKind.DWord);
                        else if (kv.Value != null) key.SetValue(kv.Key, kv.Value.ToString(), RegistryValueKind.String);
                    }
                }
            }
            catch { }
        }

        /// Atomic same-volume stage -> expected size/SHA-256 verification -> backup -> swap -> disk re-verification -> manifest commit,
        /// with full automatic rollback on any failure so partial/mixed installs cannot occur.
        public static void AtomicStageVerifyAndSwap(
            Stream payloadStream,
            string installDir,
            string appVersion,
            string releaseBuildId,
            Dictionary<string, ExpectedPayloadSpec> expectedSpecs,
            string lang,
            Action<int, string> progress,
            Action postSwapCommitHook,
            out List<string> installedRelFiles,
            out long totalExtractedBytes,
            out string mainExeSha256)
        {
            Directory.CreateDirectory(installDir);
            string tag = Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture) + "_" + DateTime.UtcNow.Ticks.ToString(CultureInfo.InvariantCulture);
            string stageDir = Path.Combine(installDir, ".pa_stage_" + tag);
            string backupDir = Path.Combine(installDir, ".pa_backup_" + tag);
            Directory.CreateDirectory(stageDir);
            string stagePrefix = NormalizeDirPrefix(stageDir);

            installedRelFiles = new List<string>();
            totalExtractedBytes = 0;
            mainExeSha256 = "";

            string manifestPath = Path.Combine(installDir, InstallManifestFileName);
            bool hadOldManifest = File.Exists(manifestPath);
            byte[] oldManifestBytes = hadOldManifest ? File.ReadAllBytes(manifestPath) : null;
            List<string> backedUpRels = new List<string>();
            List<string> placedNewRels = new List<string>();

            try
            {
                // 1) Extract all entries to same-volume stageDir and verify expected sizes & SHA-256s BEFORE touching live files
                using (ZipArchive archive = new ZipArchive(payloadStream, ZipArchiveMode.Read))
                {
                    int totalEntries = Math.Max(1, archive.Entries.Count);
                    int idx = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        idx++;
                        string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                        string stagedPath = Path.GetFullPath(Path.Combine(stageDir, rel));
                        if (!stagedPath.StartsWith(stagePrefix, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidOperationException("Blocked unsafe zip entry path: " + entry.FullName);
                        }
                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            Directory.CreateDirectory(stagedPath);
                            continue;
                        }
                        string parent = Path.GetDirectoryName(stagedPath);
                        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);

                        using (Stream inStream = entry.Open())
                        using (FileStream outStream = new FileStream(stagedPath, FileMode.Create, FileAccess.Write, FileShare.None))
                        {
                            inStream.CopyTo(outStream);
                        }
                        string relNorm = rel.Replace(Path.DirectorySeparatorChar, '/');
                        installedRelFiles.Add(relNorm);
                        totalExtractedBytes += entry.Length;

                        if (progress != null && (idx % 12 == 0 || idx == totalEntries))
                        {
                            int pct = 15 + (int)((idx * 60.0) / totalEntries);
                            progress(pct, string.Format(I18n.T(lang, "st_extracting"), idx, totalEntries, entry.Name));
                        }
                    }
                }

                if (expectedSpecs != null && expectedSpecs.Count > 0)
                {
                    foreach (KeyValuePair<string, ExpectedPayloadSpec> kv in expectedSpecs)
                    {
                        string stagedFile = Path.Combine(stageDir, kv.Value.RelPath.Replace('/', Path.DirectorySeparatorChar));
                        if (!File.Exists(stagedFile))
                        {
                            throw new FileNotFoundException("Expected payload file missing in staged archive: " + kv.Value.RelPath);
                        }
                        long actualLen = new FileInfo(stagedFile).Length;
                        string actualSha = ComputeFileSha256Upper(stagedFile);
                        if (actualLen != kv.Value.SizeBytes || !string.Equals(actualSha, kv.Value.Sha256Upper, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidDataException("Payload integrity mismatch for " + kv.Value.RelPath + " (expected SHA " + kv.Value.Sha256Upper + ", got " + actualSha + ").");
                        }
                    }
                }

                string stagedMain = Path.Combine(stageDir, "PlayAssistant.exe");
                if (!File.Exists(stagedMain))
                {
                    throw new FileNotFoundException("PlayAssistant.exe missing in staged payload.", stagedMain);
                }
                mainExeSha256 = ComputeFileSha256Upper(stagedMain);

                // 2) Move existing target files to same-volume backupDir (immediately catches any file lock before partial overwrite!)
                Directory.CreateDirectory(backupDir);
                for (int i = 0; i < installedRelFiles.Count; i++)
                {
                    string relOs = installedRelFiles[i].Replace('/', Path.DirectorySeparatorChar);
                    string targetFile = Path.Combine(installDir, relOs);
                    if (File.Exists(targetFile))
                    {
                        string bkFile = Path.Combine(backupDir, relOs);
                        string bkParent = Path.GetDirectoryName(bkFile);
                        if (!string.IsNullOrEmpty(bkParent)) Directory.CreateDirectory(bkParent);
                        File.Move(targetFile, bkFile);
                        backedUpRels.Add(installedRelFiles[i]);
                    }
                }

                // 3) Move verified staged files into installDir
                for (int i = 0; i < installedRelFiles.Count; i++)
                {
                    string relOs = installedRelFiles[i].Replace('/', Path.DirectorySeparatorChar);
                    string stagedFile = Path.Combine(stageDir, relOs);
                    string targetFile = Path.Combine(installDir, relOs);
                    string tgtParent = Path.GetDirectoryName(targetFile);
                    if (!string.IsNullOrEmpty(tgtParent)) Directory.CreateDirectory(tgtParent);
                    File.Move(stagedFile, targetFile);
                    placedNewRels.Add(installedRelFiles[i]);
                }

                // 4) Re-verify deployed files on disk
                string liveMain = Path.Combine(installDir, "PlayAssistant.exe");
                string liveSha = ComputeFileSha256Upper(liveMain);
                if (!string.Equals(liveSha, mainExeSha256, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidDataException("Post-install disk SHA-256 verification failed for PlayAssistant.exe.");
                }
                if (expectedSpecs != null)
                {
                    foreach (KeyValuePair<string, ExpectedPayloadSpec> kv in expectedSpecs)
                    {
                        string livePath = Path.Combine(installDir, kv.Value.RelPath.Replace('/', Path.DirectorySeparatorChar));
                        long liveLen = new FileInfo(livePath).Length;
                        string diskSha = ComputeFileSha256Upper(livePath);
                        if (liveLen != kv.Value.SizeBytes || !string.Equals(diskSha, kv.Value.Sha256Upper, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidDataException("Post-install disk verification failed for " + kv.Value.RelPath);
                        }
                    }
                }

                // 5) Write and verify INSTALL_MANIFEST.json (throwing on write denial so rollback triggers!)
                WriteInstallManifestStrict(installDir, appVersion, releaseBuildId, mainExeSha256, installedRelFiles);

                // 6) Run optional registry/shortcut commit hook inside the atomic rollback boundary
                if (postSwapCommitHook != null) postSwapCommitHook();
            }
            catch
            {
                // Rollback: remove newly placed files, restore backed-up files, restore old INSTALL_MANIFEST.json
                for (int i = 0; i < placedNewRels.Count; i++)
                {
                    try
                    {
                        string p = Path.Combine(installDir, placedNewRels[i].Replace('/', Path.DirectorySeparatorChar));
                        if (File.Exists(p)) File.Delete(p);
                    }
                    catch { }
                }
                for (int i = 0; i < backedUpRels.Count; i++)
                {
                    try
                    {
                        string relOs = backedUpRels[i].Replace('/', Path.DirectorySeparatorChar);
                        string bk = Path.Combine(backupDir, relOs);
                        string dst = Path.Combine(installDir, relOs);
                        if (File.Exists(bk))
                        {
                            if (File.Exists(dst)) File.Delete(dst);
                            File.Move(bk, dst);
                        }
                    }
                    catch { }
                }
                try
                {
                    if (hadOldManifest && oldManifestBytes != null)
                    {
                        File.WriteAllBytes(manifestPath, oldManifestBytes);
                    }
                    else if (!hadOldManifest && File.Exists(manifestPath))
                    {
                        File.Delete(manifestPath);
                    }
                }
                catch { }
                throw;
            }
            finally
            {
                try { if (Directory.Exists(stageDir)) Directory.Delete(stageDir, true); } catch { }
                try { if (Directory.Exists(backupDir)) Directory.Delete(backupDir, true); } catch { }
            }
        }

        public static void PerformInstall(InstallerOptions opts, Action<int, string> progress)
        {
            string embVer, embBid;
            Dictionary<string, ExpectedPayloadSpec> expectedSpecs;
            ReadEmbeddedBuildMetadata(out embVer, out embBid, out expectedSpecs);
            if (string.IsNullOrEmpty(opts.AppVersion)) opts.AppVersion = embVer;
            if (string.IsNullOrEmpty(opts.ReleaseBuildId)) opts.ReleaseBuildId = embBid;

            string lang = I18n.NormalizeLang(string.IsNullOrEmpty(opts.UiLanguage) ? I18n.DetectSystemLanguage() : opts.UiLanguage);
            string installDir = string.IsNullOrEmpty(opts.InstallDir) ? DefaultInstallDir() : Path.GetFullPath(opts.InstallDir);

            // Distinguish clean/upgrade/repair vs downgrade
            string existingVer, existingBid;
            bool hadExistingInstall = TryReadExistingManifestMeta(installDir, out existingVer, out existingBid);
            if (hadExistingInstall && CompareSemver(opts.AppVersion, existingVer) < 0 && !opts.AllowDowngrade)
            {
                throw new InvalidOperationException(
                    "Downgrade blocked: installed version (" + existingVer + ") is newer than installer (" + opts.AppVersion + "). Pass --allow-downgrade to force downgrade.");
            }

            // Preserve prior user desktop-shortcut choice on upgrades/repairs when silent CLI didn't explicitly specify shortcut flag
            string deskLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Play Assistant.lnk");
            bool effectiveCreateDesktop = opts.CreateDesktopShortcut;
            if (opts.Silent && hadExistingInstall && !opts.ExplicitDesktopShortcutFlag)
            {
                effectiveCreateDesktop = File.Exists(deskLnk);
            }

            if (progress != null) progress(4, I18n.T(lang, "st_checking"));
            RequestGracefulShutdown(opts.Port, opts.LegacyPort, installDir, lang, delegate(string m) { if (progress != null) progress(8, m); });

            bool hadRegSnap = false;
            Dictionary<string, object> regSnap = opts.CreateStartMenuAndRegistry
                ? CaptureUninstallRegistrySnapshot(out hadRegSnap)
                : null;

            Assembly asm = Assembly.GetExecutingAssembly();
            List<string> installedRelFiles;
            long totalExtractedBytes = 0;
            string mainExeSha = "";
            string mainExe = Path.Combine(installDir, "PlayAssistant.exe");
            string uninstallerExe = Path.Combine(installDir, "Uninstall_PlayAssistant.exe");

            using (Stream payloadStream = asm.GetManifestResourceStream(PayloadResourceName))
            {
                if (payloadStream == null)
                {
                    throw new InvalidOperationException("Missing embedded PlayAssistantPayload.zip resource.");
                }
                try
                {
                    AtomicStageVerifyAndSwap(
                        payloadStream,
                        installDir,
                        opts.AppVersion,
                        opts.ReleaseBuildId,
                        expectedSpecs,
                        lang,
                        progress,
                        delegate()
                        {
                            if (opts.CreateStartMenuAndRegistry)
                            {
                                if (progress != null) progress(94, I18n.T(lang, "st_start"));
                                RegisterUninstallerRegistry(
                                    installDir,
                                    mainExe,
                                    File.Exists(uninstallerExe) ? uninstallerExe : mainExe,
                                    opts.AppVersion,
                                    opts.ReleaseBuildId,
                                    Math.Max(1024L, new FileInfo(mainExe).Length));
                            }
                        },
                        out installedRelFiles,
                        out totalExtractedBytes,
                        out mainExeSha);
                }
                catch
                {
                    if (opts.CreateStartMenuAndRegistry)
                    {
                        RestoreUninstallRegistrySnapshot(hadRegSnap, regSnap);
                    }
                    throw;
                }
            }

            if (progress != null) progress(87, I18n.T(lang, "st_config"));
            SaveLauncherLanguageAndPort(lang, opts.Port);

            if (effectiveCreateDesktop)
            {
                if (progress != null) progress(91, I18n.T(lang, "st_desktop"));
                CreateShortcut(deskLnk, mainExe, installDir, "HUNGER / Play Assistant — Local Companion");
            }

            if (opts.CreateStartMenuAndRegistry)
            {
                if (progress != null) progress(96, I18n.T(lang, "st_start"));
                string programsDir = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                string startLnk = Path.Combine(programsDir, "Play Assistant.lnk");
                CreateShortcut(startLnk, mainExe, installDir, "HUNGER / Play Assistant — Local Companion");
                if (File.Exists(uninstallerExe))
                {
                    string uninstLnk = Path.Combine(programsDir, "Play Assistant Uninstall.lnk");
                    CreateShortcut(uninstLnk, uninstallerExe, installDir, "Uninstall Play Assistant");
                }
            }

            // Optional post-install OCR capability starter (runs ONLY if user explicitly checked _chkOcr,
            // ONLY if the primary language OCR is genuinely missing, and NEVER blocks finish/launch!)
            if (!opts.Silent && opts.AutoInstallOcr)
            {
                bool ok, hasKo, hasEn, hasZh, hasJa;
                string tags;
                CheckWindowsOcr(out ok, out hasKo, out hasEn, out hasZh, out hasJa, out tags);
                bool primaryReady;
                string primaryTag, readySummary;
                EvaluateOcrForLanguage(lang, hasKo, hasEn, hasZh, hasJa, out primaryReady, out primaryTag, out readySummary);
                if (!primaryReady)
                {
                    TryStartOptionalOcrInstallAsync(primaryTag, lang, delegate(string m) { if (progress != null) progress(98, m); });
                }
            }

            if (progress != null) progress(100, I18n.T(lang, "st_done"));

            if (opts.LaunchAfterInstall)
            {
                ProcessStartInfo launchPsi = new ProcessStartInfo(mainExe, "--lang " + lang);
                launchPsi.WorkingDirectory = installDir;
                launchPsi.UseShellExecute = true;
                Process.Start(launchPsi);
            }
        }

        public static void WriteInstallManifestStrict(
            string installDir,
            string appVersion,
            string releaseBuildId,
            string exeSha256,
            List<string> relFiles)
        {
            List<string> unique = new List<string>();
            foreach (string f in relFiles)
            {
                string clean = (f ?? "").Trim().Replace('\\', '/');
                if (!string.IsNullOrEmpty(clean) && !unique.Contains(clean)) unique.Add(clean);
            }
            if (!unique.Contains(InstallManifestFileName)) unique.Add(InstallManifestFileName);
            StringBuilder sb = new StringBuilder();
            sb.Append("{\r\n");
            sb.Append("  \"managed_by\": \"PlayAssistant_Native_Setup\",\r\n");
            sb.Append("  \"version\": \"").Append((appVersion ?? "").Replace("\"", "")).Append("\",\r\n");
            sb.Append("  \"release_build_id\": \"").Append((releaseBuildId ?? "").Replace("\"", "")).Append("\",\r\n");
            sb.Append("  \"exe_sha256\": \"").Append((exeSha256 ?? "").Replace("\"", "")).Append("\",\r\n");
            sb.Append("  \"installed_at_utc\": \"").Append(DateTime.UtcNow.ToString("o", CultureInfo.InvariantCulture)).Append("\",\r\n");
            sb.Append("  \"install_dir\": \"").Append(Path.GetFullPath(installDir).Replace("\\", "\\\\")).Append("\",\r\n");
            sb.Append("  \"owned_files\": [");
            for (int i = 0; i < unique.Count; i++)
            {
                if (i > 0) sb.Append(", ");
                sb.Append("\"").Append(unique[i].Replace("\"", "")).Append("\"");
            }
            sb.Append("]\r\n}\r\n");

            string mfPath = Path.Combine(installDir, InstallManifestFileName);
            string tmpMf = mfPath + ".tmp." + Process.GetCurrentProcess().Id.ToString(CultureInfo.InvariantCulture);
            byte[] payload = new UTF8Encoding(false).GetBytes(sb.ToString());
            using (FileStream fs = new FileStream(tmpMf, FileMode.Create, FileAccess.Write, FileShare.None))
            {
                fs.Write(payload, 0, payload.Length);
                fs.Flush(true);
            }
            if (File.Exists(mfPath))
            {
                File.Delete(mfPath);
            }
            File.Move(tmpMf, mfPath);
            string verifyVer, verifyBid;
            if (!TryReadExistingManifestMeta(installDir, out verifyVer, out verifyBid) || verifyVer != (appVersion ?? ""))
            {
                throw new IOException("INSTALL_MANIFEST.json read-back verification failed.");
            }
        }

        public static bool IsProtectedUserOrSystemDir(string dir)
        {
            if (string.IsNullOrEmpty(dir)) return true;
            string full;
            try { full = Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar); }
            catch { return true; }
            if (full.Length <= 3) return true; // Drive root like C:\

            string root = Path.GetPathRoot(full);
            if (!string.IsNullOrEmpty(root) && string.Equals(full, root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar), StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }

            List<string> forbiddenExact = new List<string>();
            string userProf = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            if (!string.IsNullOrEmpty(userProf))
            {
                forbiddenExact.Add(userProf);
                forbiddenExact.Add(Path.Combine(userProf, "Downloads"));
                forbiddenExact.Add(Path.Combine(userProf, "Desktop"));
                forbiddenExact.Add(Path.Combine(userProf, "Documents"));
                forbiddenExact.Add(Path.Combine(userProf, "OneDrive"));
                forbiddenExact.Add(Path.Combine(userProf, "OneDrive", "Desktop"));
                forbiddenExact.Add(Path.Combine(userProf, "OneDrive", "Documents"));
            }
            Environment.SpecialFolder[] sfs = new Environment.SpecialFolder[]
            {
                Environment.SpecialFolder.DesktopDirectory,
                Environment.SpecialFolder.MyDocuments,
                Environment.SpecialFolder.MyPictures,
                Environment.SpecialFolder.MyVideos,
                Environment.SpecialFolder.MyMusic,
                Environment.SpecialFolder.ApplicationData,
                Environment.SpecialFolder.LocalApplicationData,
                Environment.SpecialFolder.ProgramFiles,
                Environment.SpecialFolder.ProgramFilesX86,
                Environment.SpecialFolder.Windows,
                Environment.SpecialFolder.System,
                Environment.SpecialFolder.Programs
            };
            foreach (Environment.SpecialFolder sf in sfs)
            {
                try
                {
                    string p = Environment.GetFolderPath(sf);
                    if (!string.IsNullOrEmpty(p)) forbiddenExact.Add(p);
                }
                catch { }
            }
            try
            {
                string tmp = Path.GetTempPath();
                if (!string.IsNullOrEmpty(tmp)) forbiddenExact.Add(tmp);
            }
            catch { }

            foreach (string fb in forbiddenExact)
            {
                try
                {
                    string fbNorm = Path.GetFullPath(fb).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
                    if (string.Equals(full, fbNorm, StringComparison.OrdinalIgnoreCase)) return true;
                }
                catch { }
            }
            return false;
        }

        public static bool TryReadValidInstallManifest(string dir, out List<string> ownedRelFiles, out string manifestError)
        {
            ownedRelFiles = new List<string>();
            manifestError = "";
            try
            {
                string mfPath = Path.Combine(dir, InstallManifestFileName);
                if (!File.Exists(mfPath))
                {
                    manifestError = "manifest_not_found";
                    return false;
                }
                string raw = File.ReadAllText(mfPath, Encoding.UTF8);
                if (raw.IndexOf("\"PlayAssistant_Native_Setup\"", StringComparison.Ordinal) < 0)
                {
                    manifestError = "manifest_unrecognized_manager";
                    return false;
                }

                // 1) Strictly verify `install_dir` inside manifest matches `dir` (blocks moved/copied manifests!)
                Match mDir = Regex.Match(raw, "\"install_dir\"\\s*:\\s*\"((?:\\\\.|[^\"])*)\"");
                if (!mDir.Success)
                {
                    manifestError = "manifest_missing_install_dir";
                    return false;
                }
                string rawDir = mDir.Groups[1].Value.Replace("\\\\", "\\").Replace("\\/", "/").Trim();
                if (string.IsNullOrEmpty(rawDir))
                {
                    manifestError = "manifest_empty_install_dir";
                    return false;
                }
                string mfPrefix = NormalizeDirPrefix(rawDir);
                string candPrefix = NormalizeDirPrefix(dir);
                if (!string.Equals(mfPrefix, candPrefix, StringComparison.OrdinalIgnoreCase))
                {
                    manifestError = "manifest_install_dir_mismatch";
                    return false;
                }

                // 2) Require explicit `owned_files` array containing at least 1 core binary (`PlayAssistant.exe` / `Uninstall_PlayAssistant.exe`)
                Match mArr = Regex.Match(raw, "\"owned_files\"\\s*:\\s*\\[(.*?)\\]", RegexOptions.Singleline);
                if (!mArr.Success)
                {
                    manifestError = "manifest_missing_owned_files";
                    return false;
                }
                bool hasCoreExe = false;
                MatchCollection items = Regex.Matches(mArr.Groups[1].Value, "\"([^\"]+)\"");
                foreach (Match it in items)
                {
                    string rel = it.Groups[1].Value.Trim().Replace('\\', '/');
                    if (!string.IsNullOrEmpty(rel)
                        && rel.IndexOf("..", StringComparison.Ordinal) < 0
                        && !Path.IsPathRooted(rel))
                    {
                        if (!ownedRelFiles.Contains(rel)) ownedRelFiles.Add(rel);
                        if (string.Equals(rel, "PlayAssistant.exe", StringComparison.OrdinalIgnoreCase)
                            || string.Equals(rel, "Uninstall_PlayAssistant.exe", StringComparison.OrdinalIgnoreCase))
                        {
                            hasCoreExe = true;
                        }
                    }
                }
                if (!hasCoreExe)
                {
                    ownedRelFiles.Clear();
                    manifestError = "manifest_empty_owned_files";
                    return false;
                }
                if (!ownedRelFiles.Contains(InstallManifestFileName)) ownedRelFiles.Add(InstallManifestFileName);
                return true;
            }
            catch
            {
                ownedRelFiles.Clear();
                manifestError = "manifest_parse_error";
                return false;
            }
        }

        public static string ReadRegisteredInstallLocation()
        {
            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallRegSubKey))
                {
                    if (key != null)
                    {
                        string v = Convert.ToString(key.GetValue("InstallLocation") ?? "").Trim();
                        if (!string.IsNullOrEmpty(v)) return Path.GetFullPath(v);
                    }
                }
            }
            catch { }
            return "";
        }

        /// Resolve verified managed installation directory & strictly bounded installer-owned file deletion list.
        /// NEVER falls back to an unverified portable ZIP folder just because PlayAssistant.exe sits next to it!
        public static bool PlanSafeUninstall(InstallerOptions opts, out string resolvedDir, out List<string> filesToDelete, out string rejectReason)
        {
            resolvedDir = "";
            filesToDelete = new List<string>();
            rejectReason = "";

            string regLoc = ReadRegisteredInstallLocation();
            string selfDir = "";
            try { selfDir = Path.GetDirectoryName(Path.GetFullPath(Application.ExecutablePath)); } catch { }

            List<string> manifestFiles = new List<string>();
            string mfErr = "";
            bool hasValidManifest = false;
            bool verified = false;

            if (!string.IsNullOrEmpty(opts.InstallDir))
            {
                string cand = Path.GetFullPath(opts.InstallDir);
                bool mfExistsOnDisk = File.Exists(Path.Combine(cand, InstallManifestFileName));
                if (mfExistsOnDisk)
                {
                    if (!TryReadValidInstallManifest(cand, out manifestFiles, out mfErr))
                    {
                        resolvedDir = cand;
                        rejectReason = mfErr;
                        return false;
                    }
                    hasValidManifest = true;
                    resolvedDir = cand;
                    verified = true;
                }
                else
                {
                    bool matchesReg = !string.IsNullOrEmpty(regLoc) &&
                        string.Equals(NormalizeDirPrefix(cand), NormalizeDirPrefix(regLoc), StringComparison.OrdinalIgnoreCase);
                    if (matchesReg)
                    {
                        resolvedDir = cand;
                        verified = true;
                    }
                    else
                    {
                        resolvedDir = cand;
                        rejectReason = "unverified_install_dir_missing_manifest_and_registry";
                        return false;
                    }
                }
            }
            else
            {
                // 1) If selfDir has INSTALL_MANIFEST.json on disk, validate it strictly (never fall through on corrupt/moved manifest!)
                if (!string.IsNullOrEmpty(selfDir) && File.Exists(Path.Combine(selfDir, InstallManifestFileName)))
                {
                    if (!TryReadValidInstallManifest(selfDir, out manifestFiles, out mfErr))
                    {
                        resolvedDir = selfDir;
                        rejectReason = mfErr;
                        return false;
                    }
                    hasValidManifest = true;
                    resolvedDir = selfDir;
                    verified = true;
                }
                // 2) Otherwise check Windows Registry InstallLocation (registered by Setup)
                else if (!string.IsNullOrEmpty(regLoc) && Directory.Exists(regLoc))
                {
                    if (File.Exists(Path.Combine(regLoc, InstallManifestFileName)))
                    {
                        if (!TryReadValidInstallManifest(regLoc, out manifestFiles, out mfErr))
                        {
                            resolvedDir = regLoc;
                            rejectReason = mfErr;
                            return false;
                        }
                        hasValidManifest = true;
                    }
                    resolvedDir = regLoc;
                    verified = true;
                }
                // 3) Legacy pre-4.8.9 default install path ONLY (`%LOCALAPPDATA%\Programs\PlayAssistant`)
                else
                {
                    string defDir = Path.GetFullPath(DefaultInstallDir());
                    if (Directory.Exists(defDir) && File.Exists(Path.Combine(defDir, "Uninstall_PlayAssistant.exe")))
                    {
                        if (File.Exists(Path.Combine(defDir, InstallManifestFileName)))
                        {
                            if (!TryReadValidInstallManifest(defDir, out manifestFiles, out mfErr))
                            {
                                resolvedDir = defDir;
                                rejectReason = mfErr;
                                return false;
                            }
                            hasValidManifest = true;
                        }
                        resolvedDir = defDir;
                        verified = true;
                    }
                }
            }

            if (!verified || string.IsNullOrEmpty(resolvedDir))
            {
                rejectReason = "no_verified_installation_found";
                return false;
            }
            if (IsProtectedUserOrSystemDir(resolvedDir))
            {
                rejectReason = "blocked_protected_user_or_system_directory";
                return false;
            }
            if (!Directory.Exists(resolvedDir))
            {
                rejectReason = "install_dir_does_not_exist";
                return false;
            }

            string prefix = NormalizeDirPrefix(resolvedDir);
            // Strictly delete ONLY `manifestFiles` when manifest-backed (NEVER merge unrelated VERSION.txt / .ico / BUILD_TRUST_MANIFEST.json!).
            // Legacy pre-4.8.9 installs without any manifest delete ONLY the 2 core binaries (`PlayAssistant.exe`, `Uninstall_PlayAssistant.exe`).
            List<string> allowedRel = hasValidManifest
                ? new List<string>(manifestFiles)
                : new List<string>(LegacyOnlyBinaryNames);
            foreach (string rel in allowedRel)
            {
                string cleanRel = rel.Replace('/', Path.DirectorySeparatorChar);
                string fullFile = Path.GetFullPath(Path.Combine(resolvedDir, cleanRel));
                if (fullFile.StartsWith(prefix, StringComparison.OrdinalIgnoreCase) && File.Exists(fullFile))
                {
                    bool exists = false;
                    foreach (string ef in filesToDelete)
                    {
                        if (string.Equals(ef, fullFile, StringComparison.OrdinalIgnoreCase)) { exists = true; break; }
                    }
                    if (!exists) filesToDelete.Add(fullFile);
                }
            }
            return true;
        }

        public static int PerformUninstall(InstallerOptions opts)
        {
            string lang = I18n.NormalizeLang(string.IsNullOrEmpty(opts.UiLanguage) ? I18n.DetectSystemLanguage() : opts.UiLanguage);
            string installDir;
            List<string> filesToDelete;
            string rejectReason;
            bool planOk = PlanSafeUninstall(opts, out installDir, out filesToDelete, out rejectReason);

            if (opts.UninstallDryRun)
            {
                StringBuilder sb = new StringBuilder();
                sb.Append("{\"ok\":").Append(planOk ? "true" : "false");
                sb.Append(",\"resolved_dir\":\"").Append((installDir ?? "").Replace("\\", "\\\\")).Append("\"");
                sb.Append(",\"reject_reason\":\"").Append((rejectReason ?? "").Replace("\"", "'")).Append("\"");
                sb.Append(",\"files_to_delete\":[");
                for (int i = 0; i < filesToDelete.Count; i++)
                {
                    if (i > 0) sb.Append(",");
                    sb.Append("\"").Append(filesToDelete[i].Replace("\\", "\\\\")).Append("\"");
                }
                sb.Append("]}");
                Console.WriteLine(sb.ToString());
                return planOk ? 0 : 2;
            }

            if (!planOk)
            {
                string msg = "검증된 설치 경로를 찾지 못해 제거를 중단했습니다 (무설치 휴대용 버전은 풀어 둔 PlayAssistant.exe 파일만 직접 삭제해 주세요). [" + rejectReason + "]";
                if (!opts.Silent)
                {
                    MessageBox.Show(msg, I18n.T(lang, "uninst_title"), MessageBoxButtons.OK, MessageBoxIcon.Warning);
                }
                else
                {
                    Console.WriteLine("{\"ok\":false,\"error\":\"" + rejectReason + "\"}");
                }
                return 2;
            }

            if (!opts.Silent)
            {
                DialogResult dr = MessageBox.Show(
                    string.Format(I18n.T(lang, "uninst_confirm"), installDir),
                    I18n.T(lang, "uninst_title"),
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question
                );
                if (dr != DialogResult.Yes) return 0;
            }

            RequestGracefulShutdown(opts.Port, opts.LegacyPort, installDir, lang, null);

            string deskLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Play Assistant.lnk");
            string startLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Play Assistant.lnk");
            string uninstLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Play Assistant Uninstall.lnk");
            RemoveShortcutIfTargetingDir(deskLnk, installDir);
            RemoveShortcutIfTargetingDir(startLnk, installDir);
            RemoveShortcutIfTargetingDir(uninstLnk, installDir);

            string selfExe = Path.GetFullPath(Application.ExecutablePath);
            string mainExePath = Path.GetFullPath(Path.Combine(installDir, "PlayAssistant.exe"));
            List<string> delayedFiles = new List<string>();
            bool nonSelfLockedRemains = false;
            foreach (string f in filesToDelete)
            {
                if (string.Equals(f, selfExe, StringComparison.OrdinalIgnoreCase))
                {
                    delayedFiles.Add(f);
                    continue;
                }
                bool deletedSync = false;
                for (int attempt = 0; attempt < 4; attempt++)
                {
                    try
                    {
                        if (!File.Exists(f))
                        {
                            deletedSync = true;
                            break;
                        }
                        File.Delete(f);
                        deletedSync = !File.Exists(f);
                        if (deletedSync) break;
                    }
                    catch
                    {
                        if (attempt < 3) Thread.Sleep(150);
                    }
                }
                if (!deletedSync)
                {
                    delayedFiles.Add(f);
                    nonSelfLockedRemains = true;
                }
            }

            bool regMatchesInstallDir = false;
            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallRegSubKey))
                {
                    if (key != null)
                    {
                        string regLoc = Convert.ToString(key.GetValue("InstallLocation") ?? "");
                        if (!string.IsNullOrEmpty(regLoc) &&
                            string.Equals(NormalizeDirPrefix(regLoc), NormalizeDirPrefix(installDir), StringComparison.OrdinalIgnoreCase))
                        {
                            regMatchesInstallDir = true;
                        }
                    }
                }
            }
            catch { }

            // Delete Uninstall registry key synchronously ONLY when all non-self files were already deleted;
            // if a core binary is still locked, defer registry removal until delayed cleanup deletes `PlayAssistant.exe`.
            if (regMatchesInstallDir && !nonSelfLockedRemains)
            {
                try { Registry.CurrentUser.DeleteSubKeyTree(UninstallRegSubKey, false); } catch { }
            }

            // Prune any now-empty parent subdirectories of manifest-owned files (deepest-first, non-recursive!)
            CleanupEmptyOwnedParentDirs(filesToDelete, installDir);

            // ONLY remove installDir if it is completely empty (NEVER recursive delete — preserves 100% of any user files!)
            if (delayedFiles.Count == 0)
            {
                TryRemoveDirIfEmpty(installDir);
            }
            else
            {
                List<string> ownedSubDirs = CollectOwnedParentDirsDeepestFirst(filesToDelete, installDir);
                ScheduleDelayedOwnedFileAndEmptyDirCleanup(
                    delayedFiles,
                    ownedSubDirs,
                    installDir,
                    regMatchesInstallDir && nonSelfLockedRemains,
                    mainExePath
                );
            }

            if (!opts.Silent)
            {
                MessageBox.Show(I18n.T(lang, "uninst_done"), I18n.T(lang, "uninst_title"), MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            else
            {
                Console.WriteLine(string.Format("{{\"ok\":true,\"uninstalled_dir\":\"{0}\",\"deleted_files\":{1}}}",
                    installDir.Replace("\\", "\\\\"), filesToDelete.Count));
            }
            return 0;
        }

        private static List<string> CollectOwnedParentDirsDeepestFirst(List<string> ownedFiles, string installDir)
        {
            List<string> candidateDirs = new List<string>();
            try
            {
                string rootPrefix = NormalizeDirPrefix(installDir);
                foreach (string f in ownedFiles)
                {
                    string cur = Path.GetDirectoryName(Path.GetFullPath(f));
                    while (!string.IsNullOrEmpty(cur) &&
                           cur.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase))
                    {
                        bool seen = false;
                        foreach (string existing in candidateDirs)
                        {
                            if (string.Equals(existing, cur, StringComparison.OrdinalIgnoreCase))
                            {
                                seen = true;
                                break;
                            }
                        }
                        if (!seen) candidateDirs.Add(cur);
                        cur = Path.GetDirectoryName(cur);
                    }
                }
                candidateDirs.Sort(delegate(string a, string b) { return b.Length.CompareTo(a.Length); });
            }
            catch { }
            return candidateDirs;
        }

        private static void CleanupEmptyOwnedParentDirs(List<string> ownedFiles, string installDir)
        {
            try
            {
                List<string> candidateDirs = CollectOwnedParentDirsDeepestFirst(ownedFiles, installDir);
                foreach (string subDir in candidateDirs)
                {
                    TryRemoveDirIfEmpty(subDir);
                }
            }
            catch { }
        }

        private static void TryRemoveDirIfEmpty(string dir)
        {
            try
            {
                if (Directory.Exists(dir) &&
                    Directory.GetFiles(dir).Length == 0 &&
                    Directory.GetDirectories(dir).Length == 0)
                {
                    Directory.Delete(dir, false);
                }
            }
            catch { }
        }

        private static void ScheduleDelayedOwnedFileAndEmptyDirCleanup(
            List<string> ownedFiles,
            List<string> ownedSubDirsDeepestFirst,
            string dir,
            bool deleteRegAfterMainGone,
            string mainExePath
        )
        {
            try
            {
                // 5-pass retry loop (~5s total) handles transient OS/AV/shutdown locks on `PlayAssistant.exe` & `selfExe`
                StringBuilder cmd = new StringBuilder("/c for /L %i in (1,1,5) do @(ping 127.0.0.1 -n 2 >nul");
                foreach (string f in ownedFiles)
                {
                    cmd.Append(" & if exist \"").Append(f).Append("\" del /f /q \"").Append(f).Append("\" >nul 2>nul");
                }
                cmd.Append(")");
                if (ownedSubDirsDeepestFirst != null)
                {
                    foreach (string sub in ownedSubDirsDeepestFirst)
                    {
                        cmd.Append(" & rmdir \"").Append(sub).Append("\" >nul 2>nul");
                    }
                }
                // `rmdir` WITHOUT `/s` strictly refuses to delete non-empty directories!
                cmd.Append(" & rmdir \"").Append(dir).Append("\" >nul 2>nul");
                if (deleteRegAfterMainGone && !string.IsNullOrEmpty(mainExePath))
                {
                    cmd.Append(" & if not exist \"").Append(mainExePath).Append("\" reg delete \"HKCU\\")
                       .Append(UninstallRegSubKey).Append("\" /f >nul 2>nul");
                }
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe", cmd.ToString());
                psi.CreateNoWindow = true;
                psi.UseShellExecute = false;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                Process.Start(psi);
            }
            catch { }
        }
    }

#if !UNINSTALLER_ONLY
    internal sealed class SetupWizardForm : Form
    {
        private readonly InstallerOptions _opts;
        private readonly Label _lblKicker;
        private readonly Label _lblTitle;
        private readonly Label _lblSub;
        private readonly Label _lblLangCaption;
        private readonly Label _lblPreTitle;
        private readonly Label _lblCore;
        private readonly Label _lblDirCaption;
        private readonly TextBox _dirBox;
        private readonly CheckBox _chkDesktop;
        private readonly CheckBox _chkStartMenu;
        private readonly CheckBox _chkOcr;
        private readonly CheckBox _chkLaunch;
        private readonly Label _lblOcrStatus;
        private readonly Label _lblBrowserStatus;
        private readonly Label _lblUpgradeStatus;
        private readonly Label _lblProgress;
        private readonly ProgressBar _progressBar;
        private readonly Button _btnInstall;
        private readonly Button _btnCancel;
        private readonly Button _btnBrowse;
        private readonly Dictionary<string, Button> _langButtons = new Dictionary<string, Button>();
        private bool _installing;

        // Cached probe results so language switching re-renders prerequisite labels live!
        private bool _probeDone;
        private bool _probeHasBrowser;
        private bool _probeRunning;
        private bool _probeOcrChecked;
        private bool _probeHasKo;
        private bool _probeHasEn;
        private bool _probeHasZh;
        private bool _probeHasJa;

        private readonly Color _panelBg = Color.FromArgb(21, 34, 41);
        private readonly Color _borderCol = Color.FromArgb(40, 62, 74);
        private readonly Color _fg = Color.FromArgb(234, 242, 246);
        private readonly Color _muted = Color.FromArgb(152, 174, 186);
        private readonly Color _accent = Color.FromArgb(83, 242, 145);
        private const int BaseCanvasWidth = 660;
        private const int BaseCanvasHeight = 624;
        private readonly float _dpiScale;
        private readonly float _fontPtRatio;

        private int S(int v)
        {
            return (int)Math.Round(v * _dpiScale);
        }

        private Point Pt(int x, int y)
        {
            return new Point(S(x), S(y));
        }

        private Size Sz(int w, int h)
        {
            return new Size(S(w), S(h));
        }

        private Font MakeFont(string family, float basePt, FontStyle style)
        {
            float pt = Math.Max(7.5f, basePt * _fontPtRatio);
            return new Font(family, pt, style);
        }

        public SetupWizardForm(InstallerOptions opts)
        {
            _opts = opts;
            if (string.IsNullOrEmpty(_opts.UiLanguage))
            {
                _opts.UiLanguage = I18n.DetectSystemLanguage();
            }
            else
            {
                _opts.UiLanguage = I18n.NormalizeLang(_opts.UiLanguage);
            }

            float rawDpi = 96.0f;
            try
            {
                using (Graphics g = Graphics.FromHwnd(IntPtr.Zero))
                {
                    if (g.DpiX > 48.0f) rawDpi = g.DpiX;
                }
            }
            catch { }
            Rectangle workArea = Screen.PrimaryScreen != null ? Screen.PrimaryScreen.WorkingArea : new Rectangle(0, 0, 1920, 1040);
            try { workArea = Screen.FromPoint(Cursor.Position).WorkingArea; } catch { }
            _dpiScale = InstallerCore.ComputeSafeDpiScale(BaseCanvasWidth, BaseCanvasHeight, rawDpi, workArea.Width, workArea.Height);
            _fontPtRatio = (rawDpi > 48.0f) ? Math.Min(1.0f, (_dpiScale * 96.0f) / rawDpi) : 1.0f;

            Color bg = Color.FromArgb(14, 22, 27);

            SuspendLayout();
            AutoScaleMode = AutoScaleMode.None;
            Font = MakeFont("Segoe UI", 9.0f, FontStyle.Regular);
            ClientSize = Sz(BaseCanvasWidth, BaseCanvasHeight);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = bg;
            ForeColor = _fg;

            try
            {
                Icon selfIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (selfIcon != null) Icon = selfIcon;
            }
            catch { }

            _lblKicker = new Label();
            _lblKicker.ForeColor = _accent;
            _lblKicker.Font = MakeFont("Consolas", 8.5f, FontStyle.Bold);
            _lblKicker.Location = Pt(24, 16);
            _lblKicker.AutoSize = true;
            Controls.Add(_lblKicker);

            _lblTitle = new Label();
            _lblTitle.Font = MakeFont("Segoe UI", 14.0f, FontStyle.Bold);
            _lblTitle.ForeColor = _fg;
            _lblTitle.Location = Pt(22, 36);
            _lblTitle.AutoSize = true;
            Controls.Add(_lblTitle);

            _lblSub = new Label();
            _lblSub.ForeColor = _muted;
            _lblSub.Location = Pt(24, 70);
            _lblSub.Size = Sz(612, 24);
            Controls.Add(_lblSub);

            // 4-Language Selector Row (KO / EN / ZH-CN / JA)
            _lblLangCaption = new Label();
            _lblLangCaption.ForeColor = _muted;
            _lblLangCaption.Location = Pt(24, 102);
            _lblLangCaption.Size = Sz(150, 30);
            _lblLangCaption.TextAlign = ContentAlignment.MiddleLeft;
            Controls.Add(_lblLangCaption);

            string[,] langDefs = new string[,]
            {
                { "ko", "한국어" },
                { "en", "English" },
                { "zh", "简体中文" },
                { "ja", "日本語" }
            };
            int lx = 180;
            for (int i = 0; i < 4; i++)
            {
                string code = langDefs[i, 0];
                string lbl = langDefs[i, 1];
                Button lb = new Button();
                lb.Text = lbl;
                lb.Tag = code;
                lb.FlatStyle = FlatStyle.Flat;
                lb.Location = Pt(lx, 102);
                lb.Size = Sz(108, 30);
                lb.Click += delegate(object s, EventArgs ev)
                {
                    if (_installing) return;
                    _opts.UiLanguage = code;
                    ApplyLanguage();
                };
                Controls.Add(lb);
                _langButtons[code] = lb;
                lx += 116;
            }

            // Prerequisite panel
            Panel prePanel = new Panel();
            prePanel.BackColor = _panelBg;
            prePanel.Location = Pt(24, 142);
            prePanel.Size = Sz(612, 138);
            prePanel.BorderStyle = BorderStyle.FixedSingle;
            Controls.Add(prePanel);

            _lblPreTitle = new Label();
            _lblPreTitle.Font = MakeFont("Segoe UI", 9.25f, FontStyle.Bold);
            _lblPreTitle.ForeColor = _fg;
            _lblPreTitle.Location = Pt(14, 9);
            _lblPreTitle.AutoSize = true;
            prePanel.Controls.Add(_lblPreTitle);

            _lblCore = new Label();
            _lblCore.ForeColor = _accent;
            _lblCore.Location = Pt(14, 35);
            _lblCore.Size = Sz(582, 23);
            prePanel.Controls.Add(_lblCore);

            _lblOcrStatus = new Label();
            _lblOcrStatus.ForeColor = _muted;
            _lblOcrStatus.Location = Pt(14, 60);
            _lblOcrStatus.Size = Sz(582, 23);
            prePanel.Controls.Add(_lblOcrStatus);

            _lblBrowserStatus = new Label();
            _lblBrowserStatus.ForeColor = _muted;
            _lblBrowserStatus.Location = Pt(14, 85);
            _lblBrowserStatus.Size = Sz(582, 23);
            prePanel.Controls.Add(_lblBrowserStatus);

            _lblUpgradeStatus = new Label();
            _lblUpgradeStatus.ForeColor = _muted;
            _lblUpgradeStatus.Location = Pt(14, 110);
            _lblUpgradeStatus.Size = Sz(582, 23);
            prePanel.Controls.Add(_lblUpgradeStatus);

            // Install Path
            _lblDirCaption = new Label();
            _lblDirCaption.ForeColor = _muted;
            _lblDirCaption.Location = Pt(24, 292);
            _lblDirCaption.Size = Sz(612, 22);
            Controls.Add(_lblDirCaption);

            _dirBox = new TextBox();
            _dirBox.Text = string.IsNullOrEmpty(opts.InstallDir) ? InstallerCore.DefaultInstallDir() : opts.InstallDir;
            _dirBox.BackColor = _panelBg;
            _dirBox.ForeColor = _fg;
            _dirBox.BorderStyle = BorderStyle.FixedSingle;
            _dirBox.Location = Pt(24, 317);
            _dirBox.Size = Sz(510, 28);
            Controls.Add(_dirBox);

            _btnBrowse = new Button();
            _btnBrowse.FlatStyle = FlatStyle.Flat;
            _btnBrowse.BackColor = _panelBg;
            _btnBrowse.ForeColor = _fg;
            _btnBrowse.FlatAppearance.BorderColor = _borderCol;
            _btnBrowse.Location = Pt(542, 315);
            _btnBrowse.Size = Sz(94, 30);
            _btnBrowse.Click += OnBrowseClick;
            Controls.Add(_btnBrowse);

            // Options checkboxes (AutoInstallOcr defaults to FALSE!)
            _chkDesktop = MakeCheck(opts.CreateDesktopShortcut, 356);
            _chkStartMenu = MakeCheck(opts.CreateStartMenuAndRegistry, 387);
            _chkOcr = MakeCheck(opts.AutoInstallOcr, 418);
            _chkLaunch = MakeCheck(opts.LaunchAfterInstall, 449);

            _lblProgress = new Label();
            _lblProgress.ForeColor = _muted;
            _lblProgress.Location = Pt(24, 488);
            _lblProgress.Size = Sz(612, 22);
            Controls.Add(_lblProgress);

            _progressBar = new ProgressBar();
            _progressBar.Location = Pt(24, 514);
            _progressBar.Size = Sz(612, 18);
            _progressBar.Minimum = 0;
            _progressBar.Maximum = 100;
            _progressBar.Value = 0;
            Controls.Add(_progressBar);

            _btnInstall = new Button();
            _btnInstall.Font = MakeFont("Segoe UI", 9.5f, FontStyle.Bold);
            _btnInstall.FlatStyle = FlatStyle.Flat;
            _btnInstall.BackColor = Color.FromArgb(24, 128, 76);
            _btnInstall.ForeColor = Color.White;
            _btnInstall.FlatAppearance.BorderColor = _accent;
            _btnInstall.Location = Pt(354, 550);
            _btnInstall.Size = Sz(180, 42);
            _btnInstall.Click += OnInstallClick;
            Controls.Add(_btnInstall);

            _btnCancel = new Button();
            _btnCancel.FlatStyle = FlatStyle.Flat;
            _btnCancel.BackColor = _panelBg;
            _btnCancel.ForeColor = _fg;
            _btnCancel.FlatAppearance.BorderColor = _borderCol;
            _btnCancel.Location = Pt(542, 550);
            _btnCancel.Size = Sz(94, 42);
            _btnCancel.Click += delegate { if (!_installing) Close(); };
            Controls.Add(_btnCancel);

            ResumeLayout(false);
            AcceptButton = _btnInstall;
            ApplyLanguage();
            Shown += delegate { BeginPrerequisiteProbe(); };
        }

        private CheckBox MakeCheck(bool isChecked, int y)
        {
            CheckBox cb = new CheckBox();
            cb.Checked = isChecked;
            cb.Location = Pt(26, y);
            cb.Size = Sz(610, 28);
            Controls.Add(cb);
            return cb;
        }

        private void ApplyLanguage()
        {
            string l = _opts.UiLanguage;
            Text = string.Format(I18n.T(l, "win_title"), _opts.AppVersion);
            _lblKicker.Text = I18n.T(l, "kicker");
            _lblTitle.Text = string.Format(I18n.T(l, "header_title"), _opts.AppVersion);
            _lblSub.Text = I18n.T(l, "header_sub");
            _lblLangCaption.Text = I18n.T(l, "lang_label");
            _lblPreTitle.Text = I18n.T(l, "pre_title");
            _lblCore.Text = I18n.T(l, "pre_core");
            _lblDirCaption.Text = I18n.T(l, "dir_label");
            _btnBrowse.Text = I18n.T(l, "btn_browse");
            _chkDesktop.Text = I18n.T(l, "chk_desktop");
            _chkStartMenu.Text = I18n.T(l, "chk_start");
            _chkOcr.Text = I18n.T(l, "chk_ocr");
            _chkLaunch.Text = I18n.T(l, "chk_launch");
            if (!_installing) _lblProgress.Text = I18n.T(l, "prog_ready");
            _btnInstall.Text = I18n.T(l, "btn_install");
            _btnCancel.Text = I18n.T(l, "btn_cancel");

            foreach (KeyValuePair<string, Button> kv in _langButtons)
            {
                bool active = (kv.Key == l);
                kv.Value.BackColor = active ? Color.FromArgb(20, 88, 56) : _panelBg;
                kv.Value.ForeColor = active ? Color.White : _fg;
                kv.Value.FlatAppearance.BorderColor = active ? _accent : _borderCol;
            }

            if (_probeDone)
            {
                RenderProbeStatus();
            }
            else
            {
                _lblOcrStatus.Text = I18n.T(l, "pre_ocr_checking");
                _lblBrowserStatus.Text = I18n.T(l, "pre_browser_checking");
                _lblUpgradeStatus.Text = I18n.T(l, "pre_upgrade_checking");
            }
        }

        private void RenderProbeStatus()
        {
            string l = _opts.UiLanguage;
            string bDesc;
            InstallerCore.DetectAppBrowser(l, out bDesc);
            _lblBrowserStatus.Text = (_probeHasBrowser ? I18n.T(l, "browser_prefix_ok") : I18n.T(l, "browser_prefix_info")) + bDesc;
            _lblBrowserStatus.ForeColor = _probeHasBrowser ? _accent : _muted;

            bool existsDir = Directory.Exists(_dirBox.Text) && File.Exists(Path.Combine(_dirBox.Text, "PlayAssistant.exe"));
            if (_probeRunning)
            {
                _lblUpgradeStatus.Text = I18n.T(l, "upg_running");
                _lblUpgradeStatus.ForeColor = Color.FromArgb(56, 189, 248);
            }
            else if (existsDir)
            {
                _lblUpgradeStatus.Text = I18n.T(l, "upg_exists");
                _lblUpgradeStatus.ForeColor = Color.FromArgb(56, 189, 248);
            }
            else
            {
                _lblUpgradeStatus.Text = I18n.T(l, "upg_clean");
                _lblUpgradeStatus.ForeColor = _accent;
            }

            if (!_probeOcrChecked)
            {
                _lblOcrStatus.Text = I18n.T(l, "ocr_skip");
                _lblOcrStatus.ForeColor = _muted;
                return;
            }

            bool primaryReady;
            string primaryTag, readySummary;
            InstallerCore.EvaluateOcrForLanguage(l, _probeHasKo, _probeHasEn, _probeHasZh, _probeHasJa, out primaryReady, out primaryTag, out readySummary);

            if (primaryReady)
            {
                string disp = string.IsNullOrEmpty(readySummary) ? primaryTag : readySummary;
                _lblOcrStatus.Text = string.Format(I18n.T(l, "ocr_ok"), disp);
                _lblOcrStatus.ForeColor = _accent;
                if (!_installing)
                {
                    _chkOcr.Checked = false;
                    _chkOcr.Enabled = false;
                    _chkOcr.Text = I18n.T(l, "chk_ocr_ready");
                }
            }
            else
            {
                _lblOcrStatus.Text = string.Format(I18n.T(l, "ocr_optional_info"), primaryTag);
                _lblOcrStatus.ForeColor = Color.FromArgb(56, 189, 248);
                if (!_installing)
                {
                    _chkOcr.Enabled = true;
                    _chkOcr.Text = I18n.T(l, "chk_ocr");
                }
            }
        }

        private void OnBrowseClick(object sender, EventArgs e)
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog())
            {
                fbd.Description = I18n.T(_opts.UiLanguage, "browse_desc");
                fbd.SelectedPath = _dirBox.Text;
                if (fbd.ShowDialog(this) == DialogResult.OK && !string.IsNullOrEmpty(fbd.SelectedPath))
                {
                    _dirBox.Text = fbd.SelectedPath;
                }
            }
        }

        private void BeginPrerequisiteProbe()
        {
            ThreadPool.QueueUserWorkItem(delegate
            {
                string browserDesc;
                bool hasAppBrowser = InstallerCore.DetectAppBrowser(_opts.UiLanguage, out browserDesc);
                bool running = InstallerCore.CheckRunningCompanion(_opts.Port) || InstallerCore.CheckRunningCompanion(_opts.LegacyPort);
                bool ocrChecked, hasKo, hasEn, hasZh, hasJa;
                string tags;
                InstallerCore.CheckWindowsOcr(out ocrChecked, out hasKo, out hasEn, out hasZh, out hasJa, out tags);

                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _probeDone = true;
                        _probeHasBrowser = hasAppBrowser;
                        _probeRunning = running;
                        _probeOcrChecked = ocrChecked;
                        _probeHasKo = hasKo;
                        _probeHasEn = hasEn;
                        _probeHasZh = hasZh;
                        _probeHasJa = hasJa;
                        RenderProbeStatus();
                    });
                }
                catch { }
            });
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            if (_installing) return;
            string l = _opts.UiLanguage;
            string chosenDir = (_dirBox.Text ?? "").Trim();
            if (string.IsNullOrEmpty(chosenDir))
            {
                MessageBox.Show(this, I18n.T(l, "err_dir_msg"), I18n.T(l, "err_dir_title"), MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            _installing = true;
            _btnInstall.Enabled = false;
            _btnCancel.Enabled = false;
            _btnBrowse.Enabled = false;
            _dirBox.ReadOnly = true;
            _chkDesktop.Enabled = false;
            _chkStartMenu.Enabled = false;
            _chkOcr.Enabled = false;
            _chkLaunch.Enabled = false;
            foreach (Button lb in _langButtons.Values) lb.Enabled = false;

            _opts.InstallDir = chosenDir;
            _opts.CreateDesktopShortcut = _chkDesktop.Checked;
            _opts.CreateStartMenuAndRegistry = _chkStartMenu.Checked;
            _opts.AutoInstallOcr = _chkOcr.Checked;
            _opts.LaunchAfterInstall = _chkLaunch.Checked;

            Thread worker = new Thread(delegate()
            {
                try
                {
                    InstallerCore.PerformInstall(_opts, delegate(int pct, string status)
                    {
                        try
                        {
                            BeginInvoke((MethodInvoker)delegate
                            {
                                _progressBar.Value = Math.Max(0, Math.Min(100, pct));
                                _lblProgress.Text = status;
                            });
                        }
                        catch { }
                    });
                    try
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            if (!_opts.LaunchAfterInstall)
                            {
                                MessageBox.Show(this, string.Format(I18n.T(l, "done_msg"), _opts.InstallDir), I18n.T(l, "done_title"), MessageBoxButtons.OK, MessageBoxIcon.Information);
                            }
                            Close();
                        });
                    }
                    catch { }
                }
                catch (Exception ex)
                {
                    try
                    {
                        BeginInvoke((MethodInvoker)delegate
                        {
                            _installing = false;
                            _btnInstall.Enabled = true;
                            _btnCancel.Enabled = true;
                            _btnBrowse.Enabled = true;
                            _dirBox.ReadOnly = false;
                            foreach (Button lb in _langButtons.Values) lb.Enabled = true;
                            _lblProgress.Text = I18n.T(l, "err_title") + ": " + ex.Message;
                            MessageBox.Show(this, string.Format(I18n.T(l, "err_msg"), ex.Message), I18n.T(l, "err_title"), MessageBoxButtons.OK, MessageBoxIcon.Error);
                        });
                    }
                    catch { }
                }
            });
            worker.IsBackground = true;
            worker.Start();
        }
    }
#endif

    internal static class Program
    {
        [STAThread]
        public static int Main(string[] args)
        {
            try { InstallerCore.SetProcessDPIAware(); } catch { }

            InstallerOptions opts = new InstallerOptions();
            string embVer, embBid;
            Dictionary<string, ExpectedPayloadSpec> embExpected;
            InstallerCore.ReadEmbeddedBuildMetadata(out embVer, out embBid, out embExpected);
            opts.AppVersion = embVer;
            opts.ReleaseBuildId = embBid;
#if UNINSTALLER_ONLY
            opts.Uninstall = true;
#endif
            for (int i = 0; i < args.Length; i++)
            {
                string a = (args[i] ?? "").Trim();
                string low = a.ToLowerInvariant();
                if (low == "--silent" || low == "/s" || low == "/quiet")
                {
                    opts.Silent = true;
                }
                else if (low == "--self-test")
                {
                    opts.SelfTest = true;
                }
                else if (low == "--allow-downgrade")
                {
                    opts.AllowDowngrade = true;
                }
                else if (low == "--uninstall" || low == "/uninstall")
                {
                    opts.Uninstall = true;
                }
                else if (low == "--uninstall-dry-run")
                {
                    opts.Uninstall = true;
                    opts.UninstallDryRun = true;
                    opts.Silent = true;
                }
                else if (low == "--no-desktop-shortcut")
                {
                    opts.CreateDesktopShortcut = false;
                    opts.ExplicitDesktopShortcutFlag = true;
                }
                else if (low == "--desktop-shortcut")
                {
                    opts.CreateDesktopShortcut = true;
                    opts.ExplicitDesktopShortcutFlag = true;
                }
                else if (low == "--no-start-menu" || low == "--no-registry")
                {
                    opts.CreateStartMenuAndRegistry = false;
                }
                else if (low == "--skip-ocr-install")
                {
                    opts.AutoInstallOcr = false;
                }
                else if (low == "--no-launch")
                {
                    opts.LaunchAfterInstall = false;
                }
                else if (low == "--install-dir" && i + 1 < args.Length)
                {
                    opts.InstallDir = args[++i];
                }
                else if (low.StartsWith("--install-dir="))
                {
                    opts.InstallDir = a.Substring("--install-dir=".Length).Trim('"');
                }
                else if (low == "--lang" && i + 1 < args.Length)
                {
                    opts.UiLanguage = I18n.NormalizeLang(args[++i]);
                }
                else if (low.StartsWith("--lang="))
                {
                    opts.UiLanguage = I18n.NormalizeLang(a.Substring("--lang=".Length).Trim('"'));
                }
            }

            if (opts.SelfTest)
            {
                return InstallerCore.RunSelfTest(opts.AppVersion, opts.ReleaseBuildId);
            }

            if (opts.Uninstall)
            {
                return InstallerCore.PerformUninstall(opts);
            }

#if UNINSTALLER_ONLY
            return InstallerCore.PerformUninstall(opts);
#else
            if (opts.Silent)
            {
                try
                {
                    InstallerCore.PerformInstall(opts, null);
                    string finalDir = string.IsNullOrEmpty(opts.InstallDir) ? InstallerCore.DefaultInstallDir() : Path.GetFullPath(opts.InstallDir);
                    Console.WriteLine(string.Format("{{\"ok\":true,\"version\":\"{0}\",\"lang\":\"{1}\",\"port\":{2},\"installed_dir\":\"{3}\"}}",
                        opts.AppVersion,
                        I18n.NormalizeLang(string.IsNullOrEmpty(opts.UiLanguage) ? I18n.DetectSystemLanguage() : opts.UiLanguage),
                        opts.Port,
                        finalDir.Replace("\\", "\\\\")));
                    return 0;
                }
                catch (Exception ex)
                {
                    Console.Error.WriteLine("{\"ok\":false,\"error\":\"" + ex.Message.Replace("\"", "'") + "\"}");
                    return 1;
                }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new SetupWizardForm(opts));
            return 0;
#endif
        }
    }
}
