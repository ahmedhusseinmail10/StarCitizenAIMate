using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

internal static class Launcher
{
    [STAThread]
    private static int Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(root, @".venv\Scripts\pythonw.exe");
        string script = Path.Combine(root, @"scripts\aimate_boarding_runtime.py");
        try
        {
            if (!File.Exists(python) || !File.Exists(script))
                throw new FileNotFoundException("Place AIMate.exe in the AIMate checkout with its existing .venv and scripts folders.");
            using (Process child = Process.Start(new ProcessStartInfo {
                FileName = python, Arguments = "-B \"" + script + "\"",
                WorkingDirectory = root, UseShellExecute = false
            })) { }
            return 0;
        }
        catch (Exception error)
        {
            MessageBox.Show(error.Message, "AIMate startup", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
