// "PDF Unleashed.exe": starts the app with the signed Python next to it. Nothing else.
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("PDF Unleashed")]
[assembly: AssemblyProduct("PDF Unleashed")]
[assembly: AssemblyCopyright("AGPL-3.0")]
[assembly: AssemblyVersion("@VERSION@")]
[assembly: AssemblyFileVersion("@VERSION@")]
[assembly: AssemblyInformationalVersion("@VERSION@ (@STAMP@)")]

static class Launcher
{
    // Everything after the program name, exactly as Windows passed it.
    static string Arguments()
    {
        string line = Environment.CommandLine;
        bool quoted = false;
        for (int i = 0; i < line.Length; i++)
        {
            if (line[i] == '"') quoted = !quoted;
            else if (!quoted && char.IsWhiteSpace(line[i])) return line.Substring(i).Trim();
        }
        return "";
    }

    [STAThread]
    static int Main(string[] args)
    {
        string python = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"runtime\pythonw.exe");
        string problem = null;
        if (!File.Exists(python))
            problem = "Der Ordner «runtime» fehlt.\n\nBitte entpacken Sie zuerst die ganze ZIP-Datei"
                + " und starten Sie «PDF Unleashed» aus dem entpackten Ordner.";
        else
        {
            try
            {
                var start = new ProcessStartInfo(python, "-m pdfunleashed.app " + Arguments());
                start.UseShellExecute = false;
                Process app = Process.Start(start);
                if (Array.IndexOf(args, "--smoke-test") < 0) return 0;
                app.WaitForExit();
                return app.ExitCode;
            }
            catch (Exception error)
            {
                problem = "PDF Unleashed konnte nicht starten.\n\n" + error.Message;
            }
        }
        MessageBox.Show(problem, "PDF Unleashed", MessageBoxButtons.OK, MessageBoxIcon.Error);
        return 1;
    }
}
