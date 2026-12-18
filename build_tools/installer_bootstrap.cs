// Native Win32/.NET Single-File Dark Tactical Setup & Prerequisite Bootstrapper (v3.0.0)
// Compiles directly with built-in Windows .NET Framework 4.x csc.exe (C# 5 compatible, zero external SDKs).

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Play Assistant Setup")]
[assembly: AssemblyDescription("Play Assistant Single-File Installer & Prerequisite Bootstrapper")]
[assembly: AssemblyCompany("Play Assistant Local Project")]
[assembly: AssemblyProduct("Play Assistant")]
[assembly: AssemblyVersion("3.1.0.0")]
[assembly: AssemblyFileVersion("3.1.0.0")]

namespace PlayAssistantInstaller
{
    internal sealed class InstallerOptions
    {
        public bool Silent;
        public bool SelfTest;
        public bool Uninstall;
        public bool CreateDesktopShortcut = true;
        public bool CreateStartMenuAndRegistry = true;
        public bool AutoInstallOcr = true;
        public bool LaunchAfterInstall = true;
        public string InstallDir = "";
        public string AppVersion = "3.1.0";
        public int Port = 4173;
    }

    internal static class InstallerCore
    {
        public const string PayloadResourceName = "PlayAssistantPayload.zip";
        public const string VersionResourceName = "PlayAssistantVersion.txt";
        public const string UninstallRegSubKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\PlayAssistant";

        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();

        public static string ReadEmbeddedVersion()
        {
            try
            {
                Assembly asm = Assembly.GetExecutingAssembly();
                using (Stream s = asm.GetManifestResourceStream(VersionResourceName))
                {
                    if (s == null) return "3.0.0";
                    using (StreamReader sr = new StreamReader(s, Encoding.UTF8))
                    {
                        string v = sr.ReadToEnd().Trim();
                        return string.IsNullOrEmpty(v) ? "3.0.0" : v;
                    }
                }
            }
            catch
            {
                return "3.0.0";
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

        public static bool CheckRunningCompanion(int port)
        {
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/health", port));
                req.Method = "GET";
                req.Timeout = 650;
                req.ReadWriteTimeout = 650;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    return resp.StatusCode == HttpStatusCode.OK;
                }
            }
            catch
            {
                return false;
            }
        }

        public static void RequestGracefulShutdown(int port, string installDir, Action<string> log)
        {
            if (CheckRunningCompanion(port))
            {
                if (log != null) log("실행 중인 이전 Play Assistant 인스턴스에 안전 종료를 요청하는 중...");
                try
                {
                    byte[] body = Encoding.UTF8.GetBytes("{\"reason\":\"installer_upgrade\"}");
                    HttpWebRequest req = (HttpWebRequest)WebRequest.Create(string.Format("http://127.0.0.1:{0}/api/system/shutdown", port));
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
                    if (!CheckRunningCompanion(port)) break;
                    Thread.Sleep(150);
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
                            if (log != null) log("잠긴 프로세스 정리 중: " + procName + " (PID " + p.Id + ")");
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

        public static void CheckWindowsOcr(out bool checkedOk, out bool hasKo, out bool hasEn, out string tagsSummary)
        {
            checkedOk = false;
            hasKo = false;
            hasEn = false;
            tagsSummary = "";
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
                    string stdout = proc.StandardOutput.ReadToEnd().Trim();
                    proc.WaitForExit(4500);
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
                        }
                    }
                }
            }
            catch { }
        }

        public static bool DetectAppBrowser(out string browserLabel)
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
                        ? "Microsoft Edge (--app 무테두리 창 지원)"
                        : "Google Chrome (--app 무테두리 창 지원)";
                    return true;
                }
            }
            browserLabel = "시스템 기본 브라우저 사용";
            return false;
        }

        public static void TryInstallMissingOcrCapabilities(bool needKo, bool needEn, Action<string> log)
        {
            if (!needKo && !needEn) return;
            List<string> cmds = new List<string>();
            if (needKo) cmds.Add("Add-WindowsCapability -Online -Name 'Language.OCR~~~ko-KR~0.0.1.0' | Out-Null");
            if (needEn) cmds.Add("Add-WindowsCapability -Online -Name 'Language.OCR~~~en-US~0.0.1.0' | Out-Null");
            string joined = string.Join("; ", cmds.ToArray());

            if (log != null) log("누락된 Windows OCR 언어 기능 설치 요청 중 (관리자 권한 승인 필요)...");
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("powershell.exe",
                    "-NoProfile -ExecutionPolicy Bypass -Command \"" + joined + "\"");
                psi.Verb = "runas";
                psi.UseShellExecute = true;
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                using (Process p = Process.Start(psi))
                {
                    if (p != null) p.WaitForExit(120000);
                }
                if (log != null) log("Windows OCR 언어 기능 설치 명령이 완료되었습니다.");
            }
            catch (Exception ex)
            {
                if (log != null) log("Windows OCR 자동 설치 건너뜀 (" + ex.Message + ") — Windows 설정 > 언어에서 수동 추가 가능.");
            }
        }

        public static string NormalizeDirPrefix(string dir)
        {
            string full = Path.GetFullPath(dir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            return full + Path.DirectorySeparatorChar;
        }

        public static int RunSelfTest(string version)
        {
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
                    }
                }
                bool ok = count >= 2 && hasMainExe && hasUninstaller;
                Console.WriteLine(string.Format(
                    "{{\"ok\":{0},\"version\":\"{1}\",\"payload_entries\":{2},\"has_main_exe\":{3},\"has_uninstaller\":{4},\"uncompressed_bytes\":{5}}}",
                    ok ? "true" : "false",
                    version,
                    count,
                    hasMainExe ? "true" : "false",
                    hasUninstaller ? "true" : "false",
                    totalUncompressed
                ));
                return ok ? 0 : 1;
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
            if (shellType == null) throw new InvalidOperationException("WScript.Shell COM을 사용할 수 없습니다.");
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

        public static void RegisterUninstallerRegistry(string installDir, string mainExe, string uninstallerExe, string version, long sizeBytes)
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(UninstallRegSubKey))
            {
                if (key == null) return;
                key.SetValue("DisplayName", "Play Assistant");
                key.SetValue("DisplayVersion", version);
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

        public static void PerformInstall(InstallerOptions opts, Action<int, string> progress)
        {
            string installDir = string.IsNullOrEmpty(opts.InstallDir) ? DefaultInstallDir() : Path.GetFullPath(opts.InstallDir);
            if (progress != null) progress(4, "실행 중인 기존 버전 확인 중...");
            RequestGracefulShutdown(opts.Port, installDir, delegate(string m) { if (progress != null) progress(8, m); });

            if (!opts.Silent && opts.AutoInstallOcr)
            {
                bool ok, hasKo, hasEn;
                string tags;
                CheckWindowsOcr(out ok, out hasKo, out hasEn, out tags);
                if (ok && (!hasKo || !hasEn))
                {
                    if (progress != null) progress(12, "누락된 Windows OCR 언어팩 설치 중...");
                    TryInstallMissingOcrCapabilities(!hasKo, !hasEn, delegate(string m) { if (progress != null) progress(14, m); });
                }
            }

            Directory.CreateDirectory(installDir);
            string rootPrefix = NormalizeDirPrefix(installDir);

            Assembly asm = Assembly.GetExecutingAssembly();
            long totalExtractedBytes = 0;
            using (Stream payloadStream = asm.GetManifestResourceStream(PayloadResourceName))
            {
                if (payloadStream == null)
                {
                    throw new InvalidOperationException("설치 패키지 내장 데이터(PlayAssistantPayload.zip)를 찾을 수 없습니다.");
                }
                using (ZipArchive archive = new ZipArchive(payloadStream, ZipArchiveMode.Read))
                {
                    int totalEntries = Math.Max(1, archive.Entries.Count);
                    int idx = 0;
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        idx++;
                        string rel = entry.FullName.Replace('/', Path.DirectorySeparatorChar);
                        string destPath = Path.GetFullPath(Path.Combine(installDir, rel));
                        if (!destPath.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidOperationException("비정상 압축 경로 차단: " + entry.FullName);
                        }
                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            Directory.CreateDirectory(destPath);
                            continue;
                        }
                        string parent = Path.GetDirectoryName(destPath);
                        if (!string.IsNullOrEmpty(parent)) Directory.CreateDirectory(parent);

                        using (Stream inStream = entry.Open())
                        using (FileStream outStream = new FileStream(destPath, FileMode.Create, FileAccess.Write, FileShare.None))
                        {
                            inStream.CopyTo(outStream);
                        }
                        totalExtractedBytes += entry.Length;

                        if (progress != null && (idx % 12 == 0 || idx == totalEntries))
                        {
                            int pct = 15 + (int)((idx * 72.0) / totalEntries);
                            progress(pct, string.Format("파일 설치 중 ({0}/{1}): {2}", idx, totalEntries, entry.Name));
                        }
                    }
                }
            }

            string mainExe = Path.Combine(installDir, "PlayAssistant.exe");
            string uninstallerExe = Path.Combine(installDir, "Uninstall_PlayAssistant.exe");
            if (!File.Exists(mainExe))
            {
                throw new FileNotFoundException("설치 후 PlayAssistant.exe를 확인할 수 없습니다.", mainExe);
            }

            if (opts.CreateDesktopShortcut)
            {
                if (progress != null) progress(90, "바탕화면 'Play Assistant' 아이콘 생성 중...");
                string deskLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Play Assistant.lnk");
                CreateShortcut(deskLnk, mainExe, installDir, "HUNGER / Play Assistant — Local Companion");
            }

            if (opts.CreateStartMenuAndRegistry)
            {
                if (progress != null) progress(95, "시작 메뉴 및 Windows 설치된 앱 등록 중...");
                string programsDir = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                string startLnk = Path.Combine(programsDir, "Play Assistant.lnk");
                CreateShortcut(startLnk, mainExe, installDir, "HUNGER / Play Assistant — Local Companion");
                RegisterUninstallerRegistry(installDir, mainExe, File.Exists(uninstallerExe) ? uninstallerExe : mainExe, opts.AppVersion, totalExtractedBytes);
            }

            if (progress != null) progress(100, "설치가 완료되었습니다!");

            if (opts.LaunchAfterInstall)
            {
                ProcessStartInfo launchPsi = new ProcessStartInfo(mainExe);
                launchPsi.WorkingDirectory = installDir;
                launchPsi.UseShellExecute = true;
                Process.Start(launchPsi);
            }
        }

        public static int PerformUninstall(InstallerOptions opts)
        {
            string installDir = opts.InstallDir;
            if (string.IsNullOrEmpty(installDir))
            {
                // If running directly from <installDir>\Uninstall_PlayAssistant.exe, use its directory; else check registry
                string selfDir = Path.GetDirectoryName(Path.GetFullPath(Application.ExecutablePath));
                if (File.Exists(Path.Combine(selfDir, "PlayAssistant.exe")))
                {
                    installDir = selfDir;
                }
                else
                {
                    try
                    {
                        using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallRegSubKey))
                        {
                            if (key != null)
                            {
                                installDir = Convert.ToString(key.GetValue("InstallLocation") ?? "");
                            }
                        }
                    }
                    catch { }
                }
            }
            if (string.IsNullOrEmpty(installDir)) installDir = DefaultInstallDir();
            installDir = Path.GetFullPath(installDir);

            if (!opts.Silent)
            {
                DialogResult dr = MessageBox.Show(
                    "Play Assistant 프로그램을 제거하시겠습니까?\n\n" +
                    "설치 폴더: " + installDir + "\n" +
                    "(개인 창고 재고·퀘스트 진행도 SQLite 데이터는 안전하게 보존됩니다.)",
                    "Play Assistant 제거",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question
                );
                if (dr != DialogResult.Yes) return 0;
            }

            RequestGracefulShutdown(opts.Port, installDir, null);

            // Safely remove Desktop & Start Menu shortcuts ONLY if they target this installDir
            string deskLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Play Assistant.lnk");
            string startLnk = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Play Assistant.lnk");
            RemoveShortcutIfTargetingDir(deskLnk, installDir);
            RemoveShortcutIfTargetingDir(startLnk, installDir);

            // Remove Uninstall registry key ONLY if InstallLocation matches this installDir
            try
            {
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(UninstallRegSubKey))
                {
                    if (key != null)
                    {
                        string regLoc = Convert.ToString(key.GetValue("InstallLocation") ?? "");
                        if (string.IsNullOrEmpty(regLoc) ||
                            string.Equals(NormalizeDirPrefix(regLoc), NormalizeDirPrefix(installDir), StringComparison.OrdinalIgnoreCase))
                        {
                            Registry.CurrentUser.DeleteSubKeyTree(UninstallRegSubKey, false);
                        }
                    }
                }
            }
            catch { }

            string selfExe = Path.GetFullPath(Application.ExecutablePath);
            bool runningInsideInstallDir = selfExe.StartsWith(NormalizeDirPrefix(installDir), StringComparison.OrdinalIgnoreCase);

            if (Directory.Exists(installDir))
            {
                if (!runningInsideInstallDir)
                {
                    try
                    {
                        Directory.Delete(installDir, true);
                    }
                    catch
                    {
                        ScheduleDelayedDirCleanup(installDir);
                    }
                }
                else
                {
                    ScheduleDelayedDirCleanup(installDir);
                }
            }

            if (!opts.Silent)
            {
                MessageBox.Show("Play Assistant 제거가 완료되었습니다.", "Play Assistant 제거", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            else
            {
                Console.WriteLine(string.Format("{{\"ok\":true,\"uninstalled_dir\":\"{0}\"}}", installDir.Replace("\\", "\\\\")));
            }
            return 0;
        }

        private static void ScheduleDelayedDirCleanup(string dir)
        {
            try
            {
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe",
                    "/c ping 127.0.0.1 -n 2 >nul & rmdir /s /q \"" + dir + "\"");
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
        private bool _installing;

        public SetupWizardForm(InstallerOptions opts)
        {
            _opts = opts;
            Color bg = Color.FromArgb(14, 22, 27);
            Color panelBg = Color.FromArgb(21, 34, 41);
            Color borderCol = Color.FromArgb(40, 62, 74);
            Color fg = Color.FromArgb(234, 242, 246);
            Color muted = Color.FromArgb(152, 174, 186);
            Color accent = Color.FromArgb(83, 242, 145);

            Text = "Play Assistant v" + opts.AppVersion + " 통합 설치 마법사";
            ClientSize = new Size(560, 490);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = bg;
            ForeColor = fg;
            Font = new Font("맑은 고딕", 9.25f, FontStyle.Regular);

            try
            {
                Icon selfIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
                if (selfIcon != null) Icon = selfIcon;
            }
            catch { }

            Label kicker = new Label();
            kicker.Text = "SINGLE-EXE INSTALLER · ZERO PYTHON REQUIRED";
            kicker.ForeColor = accent;
            kicker.Font = new Font("Consolas", 8.5f, FontStyle.Bold);
            kicker.Location = new Point(22, 18);
            kicker.AutoSize = true;
            Controls.Add(kicker);

            Label title = new Label();
            title.Text = "Play Assistant v" + opts.AppVersion + " 설치";
            title.Font = new Font("맑은 고딕", 15f, FontStyle.Bold);
            title.ForeColor = fg;
            title.Location = new Point(20, 36);
            title.AutoSize = true;
            Controls.Add(title);

            Label sub = new Label();
            sub.Text = "Python·외부 라이브러리 설치 없이 실행 엔진, 오버레이, 웹 대시보드를 한 번에 구성합니다.";
            sub.ForeColor = muted;
            sub.Location = new Point(22, 68);
            sub.Size = new Size(516, 20);
            Controls.Add(sub);

            // Prerequisite panel
            Panel prePanel = new Panel();
            prePanel.BackColor = panelBg;
            prePanel.Location = new Point(22, 96);
            prePanel.Size = new Size(516, 114);
            prePanel.BorderStyle = BorderStyle.FixedSingle;
            Controls.Add(prePanel);

            Label preTitle = new Label();
            preTitle.Text = "필수 실행 환경 자동 점검";
            preTitle.Font = new Font("맑은 고딕", 9.5f, FontStyle.Bold);
            preTitle.ForeColor = fg;
            preTitle.Location = new Point(12, 8);
            preTitle.AutoSize = true;
            prePanel.Controls.Add(preTitle);

            Label lblCore = new Label();
            lblCore.Text = "✔ 내장 런타임: Python + Tcl/Tk + Native SIMD 비전 + Win32 ARGB 오버레이 포함";
            lblCore.ForeColor = accent;
            lblCore.Location = new Point(12, 32);
            lblCore.Size = new Size(492, 18);
            prePanel.Controls.Add(lblCore);

            _lblOcrStatus = new Label();
            _lblOcrStatus.Text = "⏳ Windows OCR(한국어/영어) 언어 기능 확인 중...";
            _lblOcrStatus.ForeColor = muted;
            _lblOcrStatus.Location = new Point(12, 54);
            _lblOcrStatus.Size = new Size(492, 18);
            prePanel.Controls.Add(_lblOcrStatus);

            _lblBrowserStatus = new Label();
            _lblBrowserStatus.Text = "⏳ 웹 앱 창 호스트(Edge/Chrome) 확인 중...";
            _lblBrowserStatus.ForeColor = muted;
            _lblBrowserStatus.Location = new Point(12, 74);
            _lblBrowserStatus.Size = new Size(492, 18);
            prePanel.Controls.Add(_lblBrowserStatus);

            _lblUpgradeStatus = new Label();
            _lblUpgradeStatus.Text = "⏳ 기존 설치 및 실행 상태 확인 중...";
            _lblUpgradeStatus.ForeColor = muted;
            _lblUpgradeStatus.Location = new Point(12, 92);
            _lblUpgradeStatus.Size = new Size(492, 18);
            prePanel.Controls.Add(_lblUpgradeStatus);

            // Install Path
            Label dirLbl = new Label();
            dirLbl.Text = "설치 폴더 (관리자 권한 불필요 · 개인 데이터는 별도 폴더에 안전 보존)";
            dirLbl.ForeColor = muted;
            dirLbl.Location = new Point(22, 220);
            dirLbl.AutoSize = true;
            Controls.Add(dirLbl);

            _dirBox = new TextBox();
            _dirBox.Text = string.IsNullOrEmpty(opts.InstallDir) ? InstallerCore.DefaultInstallDir() : opts.InstallDir;
            _dirBox.BackColor = panelBg;
            _dirBox.ForeColor = fg;
            _dirBox.BorderStyle = BorderStyle.FixedSingle;
            _dirBox.Location = new Point(22, 242);
            _dirBox.Size = new Size(424, 25);
            Controls.Add(_dirBox);

            _btnBrowse = new Button();
            _btnBrowse.Text = "변경...";
            _btnBrowse.FlatStyle = FlatStyle.Flat;
            _btnBrowse.BackColor = panelBg;
            _btnBrowse.ForeColor = fg;
            _btnBrowse.FlatAppearance.BorderColor = borderCol;
            _btnBrowse.Location = new Point(454, 240);
            _btnBrowse.Size = new Size(84, 27);
            _btnBrowse.Click += OnBrowseClick;
            Controls.Add(_btnBrowse);

            // Options checkboxes
            _chkDesktop = MakeCheck("바탕화면에 'Play Assistant' 실행 아이콘 만들기", opts.CreateDesktopShortcut, 278);
            _chkStartMenu = MakeCheck("시작 메뉴 및 Windows '설치된 앱(프로그램 제거)'에 등록", opts.CreateStartMenuAndRegistry, 304);
            _chkOcr = MakeCheck("누락된 Windows OCR(한국어/영어) 언어 기능 자동 설치 (누락 시에만 실행)", opts.AutoInstallOcr, 330);
            _chkLaunch = MakeCheck("설치 완료 후 즉시 Play Assistant 실행", opts.LaunchAfterInstall, 356);

            _lblProgress = new Label();
            _lblProgress.Text = "[설치 및 시작]을 누르면 수 초 내로 설치가 완료됩니다.";
            _lblProgress.ForeColor = muted;
            _lblProgress.Location = new Point(22, 390);
            _lblProgress.Size = new Size(516, 18);
            Controls.Add(_lblProgress);

            _progressBar = new ProgressBar();
            _progressBar.Location = new Point(22, 412);
            _progressBar.Size = new Size(516, 16);
            _progressBar.Minimum = 0;
            _progressBar.Maximum = 100;
            _progressBar.Value = 0;
            Controls.Add(_progressBar);

            _btnInstall = new Button();
            _btnInstall.Text = "설치 및 시작";
            _btnInstall.Font = new Font("맑은 고딕", 9.75f, FontStyle.Bold);
            _btnInstall.FlatStyle = FlatStyle.Flat;
            _btnInstall.BackColor = Color.FromArgb(24, 128, 76);
            _btnInstall.ForeColor = Color.White;
            _btnInstall.FlatAppearance.BorderColor = accent;
            _btnInstall.Location = new Point(316, 440);
            _btnInstall.Size = new Size(132, 34);
            _btnInstall.Click += OnInstallClick;
            Controls.Add(_btnInstall);

            _btnCancel = new Button();
            _btnCancel.Text = "취소";
            _btnCancel.FlatStyle = FlatStyle.Flat;
            _btnCancel.BackColor = panelBg;
            _btnCancel.ForeColor = fg;
            _btnCancel.FlatAppearance.BorderColor = borderCol;
            _btnCancel.Location = new Point(456, 440);
            _btnCancel.Size = new Size(82, 34);
            _btnCancel.Click += delegate { if (!_installing) Close(); };
            Controls.Add(_btnCancel);

            AcceptButton = _btnInstall;
            Shown += delegate { BeginPrerequisiteProbe(); };
        }

        private CheckBox MakeCheck(string label, bool isChecked, int y)
        {
            CheckBox cb = new CheckBox();
            cb.Text = label;
            cb.Checked = isChecked;
            cb.Location = new Point(24, y);
            cb.Size = new Size(512, 22);
            Controls.Add(cb);
            return cb;
        }

        private void OnBrowseClick(object sender, EventArgs e)
        {
            using (FolderBrowserDialog fbd = new FolderBrowserDialog())
            {
                fbd.Description = "Play Assistant를 설치할 폴더를 선택하세요.";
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
                bool hasAppBrowser = InstallerCore.DetectAppBrowser(out browserDesc);
                bool running = InstallerCore.CheckRunningCompanion(_opts.Port);
                bool ocrChecked, hasKo, hasEn;
                string tags;
                InstallerCore.CheckWindowsOcr(out ocrChecked, out hasKo, out hasEn, out tags);

                try
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        _lblBrowserStatus.Text = (hasAppBrowser ? "✔ 웹 대시보드: " : "ℹ 웹 대시보드: ") + browserDesc;
                        _lblBrowserStatus.ForeColor = hasAppBrowser ? Color.FromArgb(83, 242, 145) : Color.FromArgb(152, 174, 186);

                        bool existsDir = Directory.Exists(_dirBox.Text) && File.Exists(Path.Combine(_dirBox.Text, "PlayAssistant.exe"));
                        if (running)
                        {
                            _lblUpgradeStatus.Text = "ℹ 실행 중인 이전 버전 감지됨 — 설치 시 안전 종료 후 무중단 업데이트 (데이터 보존)";
                            _lblUpgradeStatus.ForeColor = Color.FromArgb(56, 189, 248);
                        }
                        else if (existsDir)
                        {
                            _lblUpgradeStatus.Text = "ℹ 기존 설치 폴더 감지됨 — 최신 파일로 덮어쓰기 업데이트 (개인 DB 보존)";
                            _lblUpgradeStatus.ForeColor = Color.FromArgb(56, 189, 248);
                        }
                        else
                        {
                            _lblUpgradeStatus.Text = "✔ 신규 클린 설치 준비 완료";
                            _lblUpgradeStatus.ForeColor = Color.FromArgb(83, 242, 145);
                        }

                        if (!ocrChecked)
                        {
                            _lblOcrStatus.Text = "ℹ Windows OCR 사전 확인 생략 — 설치 후 환경 자가진단에서 확인 가능";
                        }
                        else if (hasKo && hasEn)
                        {
                            _lblOcrStatus.Text = "✔ Windows OCR 언어 기능: 한국어(ko) · 영어(en) 모두 준비됨";
                            _lblOcrStatus.ForeColor = Color.FromArgb(83, 242, 145);
                        }
                        else
                        {
                            string missing = (!hasKo && !hasEn) ? "한국어·영어" : (!hasKo ? "한국어(ko-KR)" : "영어(en-US)");
                            _lblOcrStatus.Text = "⚠ Windows OCR 미설치 감지: " + missing + " (아래 자동 설치 체크 시 함께 설치)";
                            _lblOcrStatus.ForeColor = Color.FromArgb(251, 191, 36);
                        }
                    });
                }
                catch { }
            });
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            if (_installing) return;
            string chosenDir = (_dirBox.Text ?? "").Trim();
            if (string.IsNullOrEmpty(chosenDir))
            {
                MessageBox.Show(this, "설치할 폴더 경로를 입력하세요.", "설치 경로 오류", MessageBoxButtons.OK, MessageBoxIcon.Warning);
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
                                MessageBox.Show(this, "Play Assistant 설치가 완료되었습니다!\n설치 경로: " + _opts.InstallDir, "설치 완료", MessageBoxButtons.OK, MessageBoxIcon.Information);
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
                            _lblProgress.Text = "설치 오류: " + ex.Message;
                            MessageBox.Show(this, "설치 중 오류가 발생했습니다:\n\n" + ex.Message, "설치 오류", MessageBoxButtons.OK, MessageBoxIcon.Error);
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
            opts.AppVersion = InstallerCore.ReadEmbeddedVersion();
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
                else if (low == "--uninstall" || low == "/uninstall")
                {
                    opts.Uninstall = true;
                }
                else if (low == "--no-desktop-shortcut")
                {
                    opts.CreateDesktopShortcut = false;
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
            }

            if (opts.SelfTest)
            {
                return InstallerCore.RunSelfTest(opts.AppVersion);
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
                    Console.WriteLine(string.Format("{{\"ok\":true,\"version\":\"{0}\",\"installed_dir\":\"{1}\"}}",
                        opts.AppVersion, finalDir.Replace("\\", "\\\\")));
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
