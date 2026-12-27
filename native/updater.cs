// 單一更新程式：執行就好。自動找到 LiveSubtitle.exe → 關閉 → 備份舊檔 → 換新檔 → 重新開啟。失敗會還原。
// 用 Windows 內建的 .NET Framework 編譯，不需要安裝任何東西。測試用：/quiet /dir "資料夾"
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("即時繁中字幕 更新程式")]
[assembly: AssemblyProduct("LiveSubtitlePC")]

static class Updater
{
    const string App = "LiveSubtitle.exe", Title = "即時繁中字幕 更新程式";
    const int MinBuild = 23;
    static bool quiet;

    static int Say(string t, int code)
    {
        if (quiet) Console.WriteLine(t);
        else MessageBox.Show(t, Title, MessageBoxButtons.OK, code == 0 ? MessageBoxIcon.Information : MessageBoxIcon.Warning);
        return code;
    }

    static int Build(string dir)
    {
        try { int n; return int.TryParse(File.ReadAllText(Path.Combine(dir, @"_internal\assets\build.txt")).Trim(), out n) ? n : 0; }
        catch { return 0; }
    }

    static bool IsApp(string dir)
    {
        try { return File.Exists(Path.Combine(dir, App)) && Directory.Exists(Path.Combine(dir, "_internal")); }
        catch { return false; }
    }

    static string PathOf(Process p) { try { return p.MainModule.FileName; } catch { return ""; } }

    static void Search(string dir, int depth, List<string> hit)
    {
        if (IsApp(dir)) { hit.Add(dir); return; }
        if (depth == 0) return;
        try
        {
            foreach (string d in Directory.GetDirectories(dir))
            {
                string n = Path.GetFileName(d);
                if (n.StartsWith("$") || n.StartsWith(".") || n == "Windows" || n == "node_modules" || n == "AppData") continue;
                if ((File.GetAttributes(d) & FileAttributes.ReparsePoint) != 0 && depth < 4) continue;
                Search(d, depth - 1, hit);
            }
        }
        catch { }
    }

    static string Find()
    {
        // 1. 正在執行的那一份
        foreach (Process p in Process.GetProcessesByName("LiveSubtitle"))
        {
            string f = PathOf(p);
            if (f != "" && IsApp(Path.GetDirectoryName(f))) return Path.GetDirectoryName(f);
        }
        // 2. 上次執行的那一份（build 26 起會記錄）
        try
        {
            string d = File.ReadAllText(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"LiveSubtitlePC\install.txt"), Encoding.UTF8).Trim();
            if (IsApp(d)) return d;
        }
        catch { }
        // 3. 更新程式旁邊、下載、桌面、文件、各磁碟
        List<string> hit = new List<string>();
        string home = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        Search(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'), 3, hit);
        foreach (string d in new[] { Path.Combine(home, "Downloads"), Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments), home })
            Search(d, 4, hit);
        if (hit.Count == 0)
            foreach (DriveInfo v in DriveInfo.GetDrives())
                if (v.DriveType == DriveType.Fixed && v.IsReady) Search(v.RootDirectory.FullName, 3, hit);
        hit = hit.Distinct(StringComparer.OrdinalIgnoreCase).OrderByDescending(d => Build(d)).ThenByDescending(d => File.GetLastWriteTime(Path.Combine(d, App))).ToList();
        if (hit.Count == 1) return hit[0];
        if (hit.Count > 1) return Pick(hit);
        // 4. 找不到：自己選
        using (OpenFileDialog o = new OpenFileDialog { Title = "找不到程式，請選擇 LiveSubtitle.exe", Filter = "LiveSubtitle.exe|LiveSubtitle.exe" })
            return o.ShowDialog() == DialogResult.OK ? Path.GetDirectoryName(o.FileName) : null;
    }

    static string Pick(List<string> hit)
    {
        using (Form f = new Form { Text = Title, ClientSize = new Size(620, 260), StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog, MaximizeBox = false, MinimizeBox = false, Font = new Font("Microsoft JhengHei UI", 10) })
        {
            Label l = new Label { Text = "找到好幾份程式，請選你平常用的那一份：", Dock = DockStyle.Top, Height = 34, Padding = new Padding(8) };
            ListBox b = new ListBox { Dock = DockStyle.Fill, HorizontalScrollbar = true };
            foreach (string d in hit) b.Items.Add("build " + (Build(d) == 0 ? "舊版" : Build(d).ToString()) + "　" + d);
            b.SelectedIndex = 0;
            Button ok = new Button { Text = "更新這一份", Dock = DockStyle.Bottom, Height = 42, DialogResult = DialogResult.OK };
            f.Controls.Add(b); f.Controls.Add(l); f.Controls.Add(ok);
            f.AcceptButton = ok;
            return f.ShowDialog() == DialogResult.OK ? hit[b.SelectedIndex] : null;
        }
    }

    // 只關掉這個資料夾裡的程式（字幕、翻譯引擎、收音）
    static void CloseApp(string dir)
    {
        string root = dir.TrimEnd('\\') + "\\";
        foreach (string n in new[] { "LiveSubtitle", "llama-server", "proccap" })
            foreach (Process p in Process.GetProcessesByName(n))
                if (PathOf(p).StartsWith(root, StringComparison.OrdinalIgnoreCase))
                    try { p.Kill(); p.WaitForExit(10000); } catch { }
    }

    static void Retry(Action a)
    {
        for (int i = 0; ; i++)
            try { a(); return; }
            catch (IOException) { if (i >= 20) throw; Thread.Sleep(300); }
            catch (UnauthorizedAccessException) { if (i >= 6) throw; Thread.Sleep(300); }
    }

    [STAThread]
    static int Main(string[] args)
    {
        Application.EnableVisualStyles();
        quiet = args.Contains("/quiet");
        int k = Array.IndexOf(args, "/dir");
        string dir = k >= 0 && k + 1 < args.Length ? args[k + 1] : Find();
        if (dir == null) return 1;
        if (!IsApp(dir)) return Say("這個資料夾裡沒有完整的程式：\n" + dir, 1);
        int cur = Build(dir);
        if (cur < MinBuild)
            return Say("你的版本太舊，不能用更新檔，請下載一次完整版 LiveSubtitlePC.zip。\n\n" + dir, 2);

        using (Stream s = Assembly.GetExecutingAssembly().GetManifestResourceStream("update.zip"))
        using (ZipArchive z = new ZipArchive(s, ZipArchiveMode.Read))
        {
            string to;
            using (StreamReader r = new StreamReader(z.GetEntry("_internal/assets/build.txt").Open())) to = r.ReadToEnd().Trim();
            if (cur > int.Parse(to)) return Say("你的版本（build " + cur + "）已經比這個更新檔（build " + to + "）新，不用更新。", 0);
            if (!quiet && MessageBox.Show("要更新這一份程式嗎？\n\n" + dir + "\nbuild " + cur + " → build " + to + "\n\n會先關閉字幕程式，更新完自動打開。設定、詞庫、模型都不會變。",
                Title, MessageBoxButtons.OKCancel, MessageBoxIcon.Question) != DialogResult.OK) return 1;

            string bak = Path.Combine(dir, "_更新備份", "build" + cur + "_" + DateTime.Now.ToString("yyyyMMdd_HHmmss"));
            List<string> done = new List<string>();
            try
            {
                CloseApp(dir);
                int same = 0;
                foreach (ZipArchiveEntry e in z.Entries)
                {
                    string rel = e.FullName.Replace('/', '\\'), dst = Path.GetFullPath(Path.Combine(dir, rel)), old = Path.Combine(bak, rel);
                    if (e.Name == "" || !dst.StartsWith(Path.GetFullPath(dir).TrimEnd('\\') + "\\", StringComparison.OrdinalIgnoreCase)) continue;
                    byte[] data;
                    using (Stream i = e.Open()) using (MemoryStream m = new MemoryStream()) { i.CopyTo(m); data = m.ToArray(); }
                    if (data.Length != e.Length) throw new IOException("更新檔不完整");
                    // 內容一樣的檔案直接略過，只動有改過的
                    if (File.Exists(dst) && new FileInfo(dst).Length == data.Length && File.ReadAllBytes(dst).SequenceEqual(data)) { same++; continue; }
                    Directory.CreateDirectory(Path.GetDirectoryName(dst));
                    if (File.Exists(dst))
                    {
                        Directory.CreateDirectory(Path.GetDirectoryName(old));
                        Retry(delegate { File.Copy(dst, old, true); });
                    }
                    done.Add(rel);
                    Retry(delegate { File.WriteAllBytes(dst, data); });
                }
                if (quiet) Console.WriteLine("changed " + done.Count + " same " + same);
            }
            catch (Exception ex)
            {
                foreach (string rel in done)
                    try { string o = Path.Combine(bak, rel); if (File.Exists(o)) File.Copy(o, Path.Combine(dir, rel), true); } catch { }
                return Say("更新失敗，已還原成原本的版本。\n\n" + ex.Message + (ex is UnauthorizedAccessException ? "\n\n沒有寫入權限：請在更新檔上按右鍵 →「以系統管理員身分執行」。" : ""), 3);
            }
            if (quiet) { Console.WriteLine("OK " + cur + " -> " + to); return 0; }
            Process.Start(new ProcessStartInfo(Path.Combine(dir, App)) { WorkingDirectory = dir, UseShellExecute = true });
            return Say("更新完成（build " + to + "），程式已重新打開。", 0);
        }
    }
}
