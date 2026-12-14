// "PDF-Unleashed-Setup.exe": unpacks the program it carries and lets the program install itself
// (pdfunleashed.infrastructure.setup). For this user only, so no administrator is needed.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("PDF Unleashed Setup")]
[assembly: AssemblyProduct("PDF Unleashed")]
[assembly: AssemblyCopyright("AGPL-3.0")]
[assembly: AssemblyVersion("@VERSION@")]
[assembly: AssemblyFileVersion("@VERSION@")]
[assembly: AssemblyInformationalVersion("@VERSION@")]

// The options of the command line (docs/installation.md). Windows setup programs know many
// spellings of the same thing; these are the usual ones, with / or -, in any case.
class Options
{
    public bool Quiet, Passive, AllUsers, NoMenu, NoAssoc, NoUpdates, NoAi, Close, Launch, Help, DryRun;
    public bool? Desktop;
    public string Dir, Lang, Models, ModelSource, Log, Sandbox, Error;

    public static Options Parse(string[] args)
    {
        var o = new Options();
        string last = null;
        // /dir="C:\Ordner\" reaches us as one argument «C:\Ordner" /next …»: Windows took the
        // backslash for an escape. Cut it apart again.
        var parts = new System.Collections.Generic.List<string>();
        foreach (string arg in args)
        {
            int quote = arg.IndexOf('"');
            if (quote < 0) { parts.Add(arg); continue; }
            parts.Add(arg.Substring(0, quote).TrimEnd());
            foreach (string rest in arg.Substring(quote + 1).Split(new[] { ' ' }, StringSplitOptions.RemoveEmptyEntries))
                parts.Add(rest);
        }
        foreach (string arg in parts)
        {
            string text = arg.Trim();
            bool flag = text.StartsWith("/") || text.StartsWith("-");
            text = text.TrimStart('/', '-');
            int cut = text.IndexOfAny(new[] { '=', ':' });
            if (!flag && last == "dir" && o.Dir != null) { o.Dir += " " + arg; continue; } // NSIS: /D=C:\Program Files\X
            last = null;
            if (!flag && cut < 0) { o.Error = arg; continue; }
            string key = (cut < 0 ? text : text.Substring(0, cut)).ToLowerInvariant();
            string value = cut < 0 ? null : text.Substring(cut + 1).Trim('"');
            switch (key)
            {
                case "quiet": case "q": case "qn": case "s": case "silent": case "verysilent": o.Quiet = true; break;
                case "passive": case "qb": o.Passive = true; break;
                case "dir": case "d": case "installdir": case "targetdir": case "installlocation": o.Dir = value; last = "dir"; break;
                case "allusers": o.AllUsers = value != "0" && value != "2"; break;
                case "currentuser": o.AllUsers = false; break;
                case "desktop": o.Desktop = value != "0"; break;
                case "nodesktop": o.Desktop = false; break;
                case "nostartmenu": case "nomenu": o.NoMenu = true; break;
                case "noassoc": case "noassociation": o.NoAssoc = true; break;
                case "noupdates": case "noautoupdate": o.NoUpdates = true; break;
                case "noai": o.NoAi = true; break;
                case "lang": case "language": o.Lang = value; break;
                case "models": o.Models = value; break;
                case "modelsource": o.ModelSource = value; break;
                case "log": o.Log = value; break;
                case "closeapps": case "closeapplications": case "forcecloseapplications": o.Close = true; break;
                case "launch": case "run": o.Launch = true; break;
                case "norestart": case "suppressmsgboxes": case "sp-": break; // nothing to restart, nothing asked
                case "help": case "?": case "h": o.Help = true; break;
                case "dryrun": o.DryRun = true; break;
                case "sandbox": o.Sandbox = value; break; // the build tries the setup out here
                default: o.Error = arg; break;
            }
            if (value == null && (key == "dir" || key == "d" || key == "installdir" || key == "targetdir"
                || key == "lang" || key == "language" || key == "models" || key == "modelsource" || key == "log"))
                o.Error = arg;
        }
        if (o.Lang != null && Array.IndexOf(new[] { "de", "fr", "it", "en" }, o.Lang.ToLowerInvariant()) < 0) o.Error = "/lang=" + o.Lang;
        return o;
    }

    // What the program's own installer (pdfunleashed.app --install) understands.
    public string ToProgram(bool desktop)
    {
        string line = "";
        if (Dir != null) line += " --target " + Work.Quote(Path.GetFullPath(Dir));
        if (AllUsers) line += " --allusers";
        if (desktop) line += " --desktop";
        if (NoMenu) line += " --no-menu";
        if (NoAssoc) line += " --no-assoc";
        if (NoUpdates) line += " --no-updates";
        if (NoAi) line += " --no-ai";
        if (Close) line += " --close";
        if (Lang != null) line += " --language " + Lang.ToLowerInvariant();
        if (Models != null) line += " --models " + Work.Quote(Models.ToLowerInvariant());
        if (ModelSource != null) line += " --model-source " + Work.Quote(Path.GetFullPath(ModelSource));
        if (Log != null) line += " --log " + Work.Quote(Path.GetFullPath(Log));
        if (Sandbox != null) line += " --sandbox " + Work.Quote(Path.GetFullPath(Sandbox));
        return line;
    }

    public string Target()
    {
        if (Dir != null) return Path.GetFullPath(Dir);
        if (Sandbox != null) return Path.Combine(Path.GetFullPath(Sandbox), "PDF Unleashed");
        return AllUsers
            ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), "PDF Unleashed")
            : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Programs\PDF Unleashed");
    }

    public const string Usage =
        "PDF-Unleashed-Setup.exe [Optionen]\n\n"
        + "/quiet  Ohne Fenster und Fragen (auch /S, /silent, /verysilent, /qn)\n"
        + "/passive  Nur Fortschritt zeigen, nichts fragen\n"
        + "/dir=Ordner  Installationsordner (auch /D=, INSTALLDIR=)\n"
        + "/allusers  Für alle Benutzer, in «Programme» (braucht Administratorrechte)\n"
        + "/currentuser  Nur für diesen Benutzer (Standard)\n"
        + "/desktop, /nodesktop  Verknüpfung auf dem Desktop\n"
        + "/nostartmenu  Kein Eintrag im Startmenü\n"
        + "/noassoc  Nicht unter «Öffnen mit» und den Standard-Apps anbieten\n"
        + "/noupdates  Keine automatischen Updates\n"
        + "/noai  KI-Funktionen ausschalten (kein Laden von Modellen)\n"
        + "/lang=de|fr|it|en  Sprache, solange der Benutzer keine wählt\n"
        + "/models=all|meaning,personal,assistant  KI-Modelle gleich mitinstallieren\n"
        + "/modelsource=Ordner  KI-Modelle von dort statt aus dem Internet\n"
        + "/closeapps  Laufendes PDF Unleashed schliessen\n"
        + "/launch  Nach der Installation starten\n"
        + "/log=Datei  Protokoll schreiben\n"
        + "/dryrun  Nur prüfen und ins Protokoll schreiben, was geschähe\n\n"
        + "Rückgabe: 0 fertig, 87 falsche Option, 32 Programm läuft, 740 Administratorrechte nötig, "
        + "1602 abgebrochen, 1603 Fehler.\nEntfernen ohne Fragen: siehe QuietUninstallString in der Registry.";
}

static class Work
{
    public const int Done = 0, BadOption = 87, Running = 32, NoAdmin = 740, Cancelled = 1602, Failed = 1603;

    public const string StillOpen = "PDF Unleashed ist noch offen.";

    // Windows' rules: backslashes before a quote are doubled, so that "C:\Ordner\" stays a path.
    public static string Quote(string text)
    {
        int tail = text.Length - text.TrimEnd('\\').Length;
        return "\"" + text + new string('\\', tail) + "\"";
    }

    public static void Log(string path, string text)
    {
        if (path == null) return;
        try { File.AppendAllText(Path.GetFullPath(path), DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + text + "\r\n"); }
        catch (Exception) { }
    }

    public static bool IsAdmin()
    {
        var principal = new System.Security.Principal.WindowsPrincipal(System.Security.Principal.WindowsIdentity.GetCurrent());
        return principal.IsInRole(System.Security.Principal.WindowsBuiltInRole.Administrator);
    }

    public static string Explain(int code)
    {
        switch (code)
        {
            case Done: return null;
            case Running: return StillOpen;
            case BadOption: return "Der gewählte Ordner enthält schon andere Dateien. Bitte einen leeren oder neuen Ordner wählen.";
            case NoAdmin: return "Für alle Benutzer braucht es Administratorrechte.";
            default: return "Die Installation war nicht möglich (Code " + code + ").";
        }
    }

    // Returns the exit code of the installation.
    public static int Install(string options, string log, Action<int> progress)
    {
        string folder = Path.Combine(Path.GetTempPath(), "PDFUnleashed-" + Guid.NewGuid().ToString("N").Substring(0, 8));
        try
        {
            Unpack(folder, progress);
            string root = Path.Combine(folder, "PDFUnleashed");
            var start = new ProcessStartInfo(
                Path.Combine(root, @"runtime\pythonw.exe"), "-m pdfunleashed.app --install" + options);
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.GetTempPath();
            using (Process process = Process.Start(start))
            {
                process.WaitForExit();
                return process.ExitCode == 2 ? Failed : process.ExitCode;
            }
        }
        catch (Exception error)
        {
            Log(log, "Installation nicht möglich: " + error.Message);
            return Failed;
        }
        finally
        {
            try { Directory.Delete(folder, true); } catch (Exception) { }
        }
    }

    static void Unpack(string folder, Action<int> progress)
    {
        string top = Path.GetFullPath(folder) + Path.DirectorySeparatorChar;
        using (Stream data = Assembly.GetExecutingAssembly().GetManifestResourceStream("program.zip"))
        using (var zip = new ZipArchive(data, ZipArchiveMode.Read))
        {
            long total = 0, done = 0;
            foreach (ZipArchiveEntry entry in zip.Entries) total += entry.Length;
            foreach (ZipArchiveEntry entry in zip.Entries)
            {
                string name = entry.FullName.Replace('/', '\\');
                string path = Path.GetFullPath(Path.Combine(folder, name));
                if (!path.StartsWith(top, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException(name);
                if (name.EndsWith("\\")) { Directory.CreateDirectory(path); continue; }
                Directory.CreateDirectory(Path.GetDirectoryName(path));
                entry.ExtractToFile(path, true);
                done += entry.Length;
                progress((int)(done * 80 / Math.Max(1, total)));
            }
        }
    }

    public static void Start(string target)
    {
        Process.Start(Path.Combine(target, "PDF Unleashed.exe"));
    }

    // Windows lets nobody but the user choose the default; this opens the right page.
    public static void ChooseDefault()
    {
        Process.Start(new ProcessStartInfo("ms-settings:defaultapps?registeredAppUser=PDF%20Unleashed") { UseShellExecute = true });
    }

    // The same setup again, with administrator rights: Windows asks.
    public static int Elevated(string[] args)
    {
        string line = "";
        foreach (string arg in args) line += " " + Quote(arg);
        try
        {
            var start = new ProcessStartInfo(Application.ExecutablePath, line) { UseShellExecute = true, Verb = "runas" };
            using (Process process = Process.Start(start)) { process.WaitForExit(); return process.ExitCode; }
        }
        catch (System.ComponentModel.Win32Exception) { return Cancelled; } // the user said no
    }
}

class SetupWindow : Form
{
    readonly Label title = new Label(), text = new Label(), where = new Label();
    readonly LinkLabel change = new LinkLabel();
    readonly CheckBox desktop = new CheckBox(), run = new CheckBox(), standard = new CheckBox();
    readonly ProgressBar bar = new ProgressBar();
    readonly Button go = new Button(), close = new Button();
    readonly Options options;
    readonly float scale;
    bool busy, done, closeFirst;
    public int Code = Work.Cancelled;

    int S(int pixels) { return (int)Math.Round(pixels * scale); }

    void Place(Control control, int x, int y, int width, int height)
    {
        control.SetBounds(S(x), S(y), S(width), S(height));
    }

    public SetupWindow(Options options)
    {
        this.options = options;
        using (Graphics screen = Graphics.FromHwnd(IntPtr.Zero)) scale = screen.DpiX / 96F;
        SuspendLayout();
        AutoScaleMode = AutoScaleMode.None;
        Text = "PDF Unleashed installieren";
        Font = new Font("Segoe UI", 10F);
        BackColor = Color.White;
        ClientSize = new Size(S(500), S(300));
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);

        var picture = new PictureBox { Bounds = new Rectangle(S(28), S(28), S(56), S(56)), SizeMode = PictureBoxSizeMode.Zoom };
        picture.Image = new Icon(Icon, 256, 256).ToBitmap();
        Place(title, 100, 26, 380, 34);
        title.Font = new Font("Segoe UI Semibold", 16F);
        title.Text = "PDF Unleashed";
        Place(text, 102, 62, 380, 72);
        text.ForeColor = Color.FromArgb(82, 96, 122);
        text.Text = "PDFs lesen, bearbeiten und ordnen. Alles bleibt lokal.\n"
            + (options.AllUsers ? "Für alle Benutzer dieses Computers.\n" : "Administratorrechte sind nicht nötig.\n")
            + "Version @VERSION@ (@STAMP@)";
        Check(desktop, 136, "Verknüpfung auf dem &Desktop");
        desktop.Checked = options.Desktop ?? true;
        Place(where, 104, 172, 300, 24);
        where.ForeColor = Color.FromArgb(82, 96, 122);
        where.AutoEllipsis = true;
        Place(change, 404, 172, 76, 24);
        change.Text = "Ä&ndern …";
        change.TextAlign = ContentAlignment.TopRight;
        change.LinkClicked += delegate { ChooseFolder(); };
        ShowFolder();
        Check(standard, 136, "Als &Standard-App für PDF wählen");
        Check(run, 166, "PDF Unleashed s&tarten");
        standard.Visible = run.Visible = false;
        standard.Checked = !options.NoAssoc;
        Place(bar, 104, 180, 366, 8);
        bar.Visible = false;

        var foot = new Panel { Dock = DockStyle.Bottom, Height = S(64), BackColor = Color.FromArgb(245, 247, 251) };
        Place(go, 242, 15, 120, 34);
        go.Text = "&Installieren";
        go.FlatStyle = FlatStyle.Flat;
        go.BackColor = Color.FromArgb(8, 102, 219);
        go.ForeColor = Color.White;
        go.FlatAppearance.BorderSize = 0;
        Place(close, 372, 15, 108, 34);
        close.Text = "Abbrechen";
        close.BackColor = Color.White;
        foot.Controls.AddRange(new Control[] { go, close });
        Controls.AddRange(new Control[] { picture, title, text, desktop, where, change, standard, run, bar, foot });
        AcceptButton = go;
        CancelButton = close;
        go.Click += delegate { if (done) Finish(); else Begin(); };
        close.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { e.Cancel = busy; };
        if (options.Passive) Shown += delegate { Begin(); };
        ResumeLayout(false);
        PerformLayout();
    }

    void ShowFolder()
    {
        string target = options.Target();
        where.Text = "Ordner: " + target;
        new ToolTip().SetToolTip(where, target);
    }

    void ChooseFolder()
    {
        using (var dialog = new FolderBrowserDialog())
        {
            dialog.Description = "Ordner für PDF Unleashed";
            dialog.SelectedPath = options.Target();
            if (dialog.ShowDialog(this) != DialogResult.OK) return;
            string chosen = dialog.SelectedPath;
            bool ours = File.Exists(Path.Combine(chosen, @"runtime\pythonw.exe"));
            // A folder with other files gets a folder of its own inside, as setup programs do.
            if (!ours && Directory.Exists(chosen) && Directory.EnumerateFileSystemEntries(chosen).GetEnumerator().MoveNext())
                chosen = Path.Combine(chosen, "PDF Unleashed");
            options.Dir = chosen;
            ShowFolder();
        }
    }

    void Check(CheckBox box, int top, string label)
    {
        Place(box, 104, top, 370, 28);
        box.Text = label;
        box.Checked = true;
    }

    void Begin()
    {
        busy = true;
        desktop.Visible = where.Visible = change.Visible = go.Visible = close.Visible = false;
        bar.Visible = true;
        bar.Style = ProgressBarStyle.Continuous;
        bar.Value = 0;
        title.Text = "Wird installiert …";
        text.Text = closeFirst
            ? "Einen Moment bitte. Fragt PDF Unleashed nach nicht gespeicherten Änderungen, antworten Sie bitte dort."
            : "Einen Moment bitte.";
        if (closeFirst) options.Close = true;
        string line = options.ToProgram(desktop.Checked);
        new Thread(delegate()
        {
            int code = Work.Install(line, options.Log, delegate(int percent)
            {
                BeginInvoke((Action)delegate
                {
                    bar.Value = percent;
                    if (percent >= 80) bar.Style = ProgressBarStyle.Marquee;
                });
            });
            BeginInvoke((Action)delegate { End(code); });
        }) { IsBackground = true }.Start();
    }

    void End(int code)
    {
        busy = false;
        bar.Visible = false;
        go.Visible = close.Visible = true;
        Code = code;
        string problem = Work.Explain(code);
        if (problem != null)
        {
            title.Text = "Nicht installiert";
            closeFirst = code == Work.Running;
            text.Text = !closeFirst ? problem : problem + " Zum Ersetzen muss es geschlossen werden. "
                + "Bei nicht gespeicherten Änderungen fragt es zuerst nach.";
            desktop.Visible = where.Visible = change.Visible = true;
            go.Text = closeFirst ? "&Schliessen und installieren" : "&Nochmals";
            go.Left = S(closeFirst ? 152 : 242);
            go.Width = S(closeFirst ? 210 : 120);
            return;
        }
        done = true;
        if (options.Passive)
        {
            if (options.Launch) Finish(); else Close();
            return;
        }
        title.Text = "Fertig installiert";
        text.Text = "Version @VERSION@ (@STAMP@) – im Startmenü.\n"
            + "Für den Standard öffnen sich die Windows-Einstellungen: dort bei «.pdf» PDF Unleashed wählen.";
        run.Visible = true;
        standard.Visible = !options.NoAssoc;
        go.Text = "&Fertig";
        close.Visible = false;
        go.Left = close.Left;
        go.Width = close.Width;
        go.Focus();
    }

    void Finish()
    {
        try
        {
            if (run.Checked || options.Launch) Work.Start(options.Target());
            if (standard.Checked && standard.Visible) Work.ChooseDefault();
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, Text, MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        Close();
    }
}

static class Setup
{
    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();

    [STAThread]
    static int Main(string[] args)
    {
        try { return Run(args); }
        catch (Exception error)
        {
            try { File.AppendAllText(Path.Combine(Path.GetTempPath(), "PDF-Unleashed-Setup.log"), error + Environment.NewLine); }
            catch (Exception) { }
            return Work.Failed;
        }
    }

    static int Run(string[] args)
    {
        var options = Options.Parse(args);
        Work.Log(options.Log, "Setup @VERSION@: " + string.Join(" ", args));
        if (options.Error != null || options.Help)
        {
            if (options.Error != null) Work.Log(options.Log, "Unbekannte oder unvollständige Option: " + options.Error);
            if (!options.Quiet)
                MessageBox.Show((options.Error != null ? "Unbekannte Option: " + options.Error + "\n\n" : "") + Options.Usage,
                    "PDF Unleashed installieren", MessageBoxButtons.OK,
                    options.Error != null ? MessageBoxIcon.Warning : MessageBoxIcon.Information);
            return options.Error != null ? Work.BadOption : Work.Done;
        }
        if (options.DryRun)
        {
            Work.Log(options.Log, "Ordner: " + options.Target());
            Work.Log(options.Log, "Aufruf: --install" + options.ToProgram(options.Desktop ?? false));
            return Work.Done;
        }
        if (options.AllUsers && options.Sandbox == null && !Work.IsAdmin())
        {
            if (options.Quiet)
            {
                Work.Log(options.Log, "Für alle Benutzer braucht es Administratorrechte.");
                return Work.NoAdmin;
            }
            return Work.Elevated(args);
        }
        if (options.Quiet)
        {
            int code = Work.Install(options.ToProgram(options.Desktop ?? false), options.Log, delegate(int percent) { });
            if (code == Work.Done && options.Launch)
                try { Work.Start(options.Target()); } catch (Exception) { }
            Work.Log(options.Log, "Setup Ende, Code " + code);
            return code;
        }
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        var window = new SetupWindow(options);
        Application.Run(window);
        Work.Log(options.Log, "Setup Ende, Code " + window.Code);
        return window.Code;
    }
}
