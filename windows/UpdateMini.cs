// Compiled at build time. Runs outside PyInstaller so the old EXE can exit.
using System;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Threading;
using System.Windows.Forms;

class UpdateMini {
    static string Hash(string path) {
        using (var file = File.OpenRead(path))
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "").ToLowerInvariant();
    }

    static void Open(string app) {
        var start = new ProcessStartInfo(app) {
            WorkingDirectory = Path.GetDirectoryName(app), UseShellExecute = false
        };
        start.EnvironmentVariables["PYINSTALLER_RESET_ENVIRONMENT"] = "1";
        start.EnvironmentVariables["MINISKYDIVE_UPDATE_DIR"] = AppDomain.CurrentDomain.BaseDirectory;
        Process.Start(start);
    }

    static int Main(string[] args) {
        if (args.Length != 5) return 2;
        string folder = AppDomain.CurrentDomain.BaseDirectory;
        if (args[2] != "exe") return 2;
        string payload = Path.Combine(folder, "new.exe");
        string backup = Path.Combine(folder, "previous.exe");
        string app = args[3];
        bool stopped = false, replaced = false;
        try {
            using (var ui = Process.GetProcessById(int.Parse(args[0])))
            using (var brain = Process.GetProcessById(int.Parse(args[1]))) {
                if (!String.Equals(ui.MainModule.FileName, app, StringComparison.OrdinalIgnoreCase)
                    || !String.Equals(brain.MainModule.FileName, app, StringComparison.OrdinalIgnoreCase))
                    return 3;
                File.WriteAllText(Path.Combine(folder, "ready"), "1");
                for (int i=0; i<300 && !File.Exists(Path.Combine(folder, "apply")); i++) {
                    if (File.Exists(Path.Combine(folder, "cancel"))) return 4;
                    Thread.Sleep(100);
                }
                if (!File.Exists(Path.Combine(folder, "apply"))) return 4;
                if (!ui.WaitForExit(30000)) throw new IOException("Mini chưa đóng.");
                stopped = true;
                if (!brain.WaitForExit(30000)) throw new IOException("Dịch vụ chưa đóng.");
            }
            if (Hash(payload) != args[4]) throw new IOException("Gói cập nhật đã thay đổi.");
            File.Replace(payload, app, backup);
            replaced = true;
            Open(app);
            if (replaced) { try { File.Delete(backup); } catch { } }
            return 0;
        } catch (Exception e) {
            try {
                if (replaced && File.Exists(backup)) File.Replace(backup, app, null);
                if (stopped && File.Exists(app)) Open(app);
            } catch { }
            MessageBox.Show("Không thể hoàn tất cập nhật. " + e.Message, "MiniSkydive VN");
            return 1;
        } finally {
            try { File.Delete(payload); } catch { }
        }
    }
}
