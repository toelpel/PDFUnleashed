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
[assembly: AssemblyInformationalVersion("@VERSION@ (@STAMP@)")]

static class Work
{
    const int Running = 3; // what the program answers when its files are in use

    public const string StillOpen = "PDF Unleashed ist noch offen.";

    static string Quote(string text) { return "\"" + text + "\""; }

    // Returns what went wrong, or null.
    public static string Install(string options, Action<int> progress)
    {
        string folder = Path.Combine(Path.GetTempPath(), "PDFUnleashed-" + Guid.NewGuid().ToString("N").Substring(0, 8));
        try
        {
            Unpack(folder, progress);
            string root = Path.Combine(folder, "PDFUnleashed");
            var start = new ProcessStartInfo(
                Path.Combine(root, @"runtime\pythonw.exe"), "-m pdfunleashed.app --install " + options);
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.GetTempPath();
            using (Process process = Process.Start(start))
            {
                process.WaitForExit();
                if (process.ExitCode == Running)
                    return StillOpen;
                if (process.ExitCode != 0)
                    return "Die Installation war nicht möglich (Code " + process.ExitCode + ").";
            }
            return null;
        }
        catch (Exception error)
        {
            return "Die Installation war nicht möglich.\n" + error.Message;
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

    public static string Program()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            @"Programs\PDF Unleashed\PDF Unleashed.exe");
    }

    // Windows lets nobody but the user choose the default; this opens the right page.
    public static void ChooseDefault()
    {
        Process.Start(new ProcessStartInfo("ms-settings:defaultapps?registeredAppUser=PDF%20Unleashed") { UseShellExecute = true });
    }

    public static string Join(string[] args)
    {
        string line = "";
        foreach (string arg in args) if (arg != "/quiet") line += " " + Quote(arg);
        return line;
    }
}

class SetupWindow : Form
{
    readonly Label title = new Label(), text = new Label();
    readonly CheckBox desktop = new CheckBox(), run = new CheckBox(), standard = new CheckBox();
    readonly ProgressBar bar = new ProgressBar();
    readonly Button go = new Button(), close = new Button();
    readonly string extra;
    readonly float scale;
    bool busy, done, closeFirst;

    int S(int pixels) { return (int)Math.Round(pixels * scale); }

    void Place(Control control, int x, int y, int width, int height)
    {
        control.SetBounds(S(x), S(y), S(width), S(height));
    }

    public SetupWindow(string extra)
    {
        this.extra = extra;
        using (Graphics screen = Graphics.FromHwnd(IntPtr.Zero)) scale = screen.DpiX / 96F;
        SuspendLayout();
        AutoScaleMode = AutoScaleMode.None;
        Text = "PDF Unleashed installieren";
        Font = new Font("Segoe UI", 10F);
        BackColor = Color.White;
        ClientSize = new Size(S(500), S(290));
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
            + "Administratorrechte sind nicht nötig.\nVersion @VERSION@ (@STAMP@)";
        Check(desktop, 136, "Verknüpfung auf dem &Desktop");
        Check(standard, 136, "Als &Standard-App für PDF wählen");
        Check(run, 166, "PDF Unleashed s&tarten");
        standard.Visible = run.Visible = false;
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
        Controls.AddRange(new Control[] { picture, title, text, desktop, standard, run, bar, foot });
        AcceptButton = go;
        CancelButton = close;
        go.Click += delegate { if (done) Finish(); else Begin(); };
        close.Click += delegate { Close(); };
        FormClosing += delegate(object sender, FormClosingEventArgs e) { e.Cancel = busy; };
        ResumeLayout(false);
        PerformLayout();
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
        desktop.Visible = go.Visible = close.Visible = false;
        bar.Visible = true;
        bar.Style = ProgressBarStyle.Continuous;
        bar.Value = 0;
        title.Text = "Wird installiert …";
        text.Text = closeFirst
            ? "Einen Moment bitte. Fragt PDF Unleashed nach nicht gespeicherten Änderungen, antworten Sie bitte dort."
            : "Einen Moment bitte.";
        string options = (desktop.Checked ? "--desktop" : "") + (closeFirst ? " --close" : "") + extra;
        new Thread(delegate()
        {
            string problem = Work.Install(options, delegate(int percent)
            {
                BeginInvoke((Action)delegate
                {
                    bar.Value = percent;
                    if (percent >= 80) bar.Style = ProgressBarStyle.Marquee;
                });
            });
            BeginInvoke((Action)delegate { End(problem); });
        }) { IsBackground = true }.Start();
    }

    void End(string problem)
    {
        busy = false;
        bar.Visible = false;
        go.Visible = close.Visible = true;
        if (problem != null)
        {
            title.Text = "Nicht installiert";
            closeFirst = problem == Work.StillOpen;
            text.Text = !closeFirst ? problem : problem + " Zum Ersetzen muss es geschlossen werden. "
                + "Bei nicht gespeicherten Änderungen fragt es zuerst nach.";
            desktop.Visible = true;
            go.Text = closeFirst ? "&Schliessen und installieren" : "&Nochmals";
            go.Left = S(closeFirst ? 152 : 242);
            go.Width = S(closeFirst ? 210 : 120);
            return;
        }
        done = true;
        title.Text = "Fertig installiert";
        text.Text = "Version @VERSION@ (@STAMP@) – im Startmenü.\n"
            + "Für den Standard öffnen sich die Windows-Einstellungen: dort bei «.pdf» PDF Unleashed wählen.";
        standard.Visible = run.Visible = true;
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
            if (run.Checked) Process.Start(Work.Program());
            if (standard.Checked) Work.ChooseDefault();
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
        if (Array.IndexOf(args, "/quiet") >= 0)
            return Work.Install(Work.Join(args), delegate(int percent) { }) == null ? 0 : 1;
        SetProcessDPIAware();
        Application.EnableVisualStyles();
        Application.SetCompatibleTextRenderingDefault(false);
        Application.Run(new SetupWindow(Work.Join(args)));
        return 0;
    }
}
