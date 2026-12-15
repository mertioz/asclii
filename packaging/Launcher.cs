// Relais stable du PATH. Ne dépend ni de Python ni du dossier de travail courant.
using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

internal static class Launcher
{
    // Échappement de la ligne de commande Windows, sans passer par cmd.exe.
    private static string Quote(string value)
    {
        var result = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value) {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') result.Append('\\', slashes * 2 + 1);
            else result.Append('\\', slashes);
            result.Append(c);
            slashes = 0;
        }
        return result.Append('\\', slashes * 2).Append('"').ToString();
    }

    private static int Main(string[] args)
    {
        try {
            string root = Path.GetFullPath(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, ".."));
            string version = File.ReadAllText(Path.Combine(root, "current.txt")).Trim();
            if (!Regex.IsMatch(version, @"\A[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}\z"))
                throw new InvalidDataException("Version ASCLII incorrecte.");
            string executable = Path.Combine(root, "versions", version, "asclii.exe");
            var config = new ProcessStartInfo(executable, String.Join(" ", Array.ConvertAll(args, Quote))) {
                UseShellExecute = false,
                WorkingDirectory = Environment.CurrentDirectory
            };
            // Le CLI reçoit Ctrl+C directement et choisit entre interruption et détachement.
            Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) { e.Cancel = true; };
            using (var child = Process.Start(config)) {
                child.WaitForExit();
                return child.ExitCode;
            }
        }
        catch (Exception error) {
            Console.Error.WriteLine("ASCLII : " + error.Message);
            return 1;
        }
    }
}
