using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

[assembly: AssemblyTitle("IVTV 2.0")]
[assembly: AssemblyDescription("IVTV 2.0 Live TV & Media Desktop Launcher")]
[assembly: AssemblyConfiguration("Release")]
[assembly: AssemblyCompany("IVTV")]
[assembly: AssemblyProduct("IVTV 2.0 Final")]
[assembly: AssemblyCopyright("Copyright (c) 2026 IVTV")]
[assembly: AssemblyTrademark("")]
[assembly: AssemblyCulture("")]
[assembly: ComVisible(false)]
[assembly: Guid("8F6A9E3C-4B21-4E5B-9C7A-2D8F1E4B6A21")]
[assembly: AssemblyVersion("2.0.142.0")]
[assembly: AssemblyFileVersion("2.0.142.0")]

namespace IvtvDesktopLauncher
{
    internal static class Program
    {
        private const string ServerBaseUrl = "http://127.0.0.1:5199";
        private const string AppBuildQuery = "v=142";

        [STAThread]
        private static int Main(string[] args)
        {
            string appDir = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\', '/');

            bool stopOnly = false;
            bool useDefaultBrowser = false;
            string modeQuery = "theater=1";

            if (args != null && args.Length > 0)
            {
                string a0 = (args[0] ?? string.Empty).Trim();
                string lower = a0.ToLowerInvariant();
                if (lower == "--stop" || lower == "/stop")
                {
                    stopOnly = true;
                }
                else if (lower == "--browser" || lower == "/browser")
                {
                    useDefaultBrowser = true;
                }
                else if (lower == "--home" || lower == "/home")
                {
                    modeQuery = "home=1";
                }
                else if (lower == "--theater" || lower == "/theater")
                {
                    modeQuery = "theater=1";
                }
                else if (a0.Length > 0 && !a0.StartsWith("-"))
                {
                    modeQuery = "play=" + Uri.EscapeDataString(a0) + "&theater=1";
                }
            }

            if (stopOnly)
            {
                RequestGracefulServerStop();
                return 0;
            }

            // Check if IVTV local server is already running with current version
            ServerStatus status = ProbeServer();
            if (status.IsListening && !status.HasModernState)
            {
                // Older server active; request clean stop if supported
                RequestGracefulServerStop();
                Thread.Sleep(350);
                status = ProbeServer();
            }

            if (!status.IsListening)
            {
                string pythonArgs;
                string pythonExe = FindPythonExecutable(appDir, out pythonArgs);
                if (string.IsNullOrEmpty(pythonExe))
                {
                    MessageBox.Show(
                        "Python 3 runtime was not found in \"" + appDir + "\\runtime\" or on this PC.\n\nPlease reinstall IVTV 2.0 Final.",
                        "IVTV 2.0",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                string serverPy = Path.Combine(appDir, "server.py");
                if (!File.Exists(serverPy))
                {
                    MessageBox.Show(
                        "Could not find server.py in:\n" + appDir,
                        "IVTV 2.0",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                    return 1;
                }

                StartLocalServer(appDir, pythonExe, pythonArgs, serverPy);

                bool ready = false;
                for (int i = 0; i < 35; i++)
                {
                    Thread.Sleep(400);
                    if (ProbeServer().IsListening)
                    {
                        ready = true;
                        break;
                    }
                }

                if (!ready)
                {
                    MessageBox.Show(
                        "IVTV local media server did not respond on " + ServerBaseUrl + ".\n\nCheck server.log in:\n" + appDir,
                        "IVTV 2.0",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Warning
                    );
                    return 1;
                }
            }

            string stamp = DateTime.UtcNow.Ticks.ToString();
            string targetUrl = ServerBaseUrl + "/?" + modeQuery + "&" + AppBuildQuery + "&t=" + stamp;

            if (!useDefaultBrowser)
            {
                string browserExe = FindChromiumBrowser();
                if (!string.IsNullOrEmpty(browserExe))
                {
                    string profileDir = Path.Combine(appDir, ".standalone_app_profile");
                    string browserArgs =
                        "--user-data-dir=\"" + profileDir + "\" " +
                        "--app=\"" + targetUrl + "\" " +
                        "--start-maximized " +
                        "--autoplay-policy=no-user-gesture-required " +
                        "--disable-features=Translate,OptimizationHints " +
                        "--no-first-run " +
                        "--no-default-browser-check " +
                        "--disk-cache-size=1";

                    ProcessStartInfo psi = new ProcessStartInfo
                    {
                        FileName = browserExe,
                        Arguments = browserArgs,
                        WorkingDirectory = appDir,
                        UseShellExecute = false
                    };
                    Process.Start(psi);
                    return 0;
                }
            }

            Process.Start(new ProcessStartInfo
            {
                FileName = targetUrl,
                UseShellExecute = true
            });
            return 0;
        }

        private struct ServerStatus
        {
            public bool IsListening;
            public bool HasModernState;
        }

        private static ServerStatus ProbeServer()
        {
            ServerStatus result = new ServerStatus();
            try
            {
                HttpWebRequest stateReq = (HttpWebRequest)WebRequest.Create(ServerBaseUrl + "/api/app-state");
                stateReq.Method = "GET";
                stateReq.Timeout = 600;
                stateReq.ReadWriteTimeout = 600;
                stateReq.Proxy = null;
                using (HttpWebResponse resp = (HttpWebResponse)stateReq.GetResponse())
                {
                    if (resp.StatusCode == HttpStatusCode.OK)
                    {
                        using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                        {
                            string body = sr.ReadToEnd();
                            if (body.IndexOf("\"appVersion\"", StringComparison.OrdinalIgnoreCase) >= 0)
                            {
                                result.IsListening = true;
                                result.HasModernState = true;
                                return result;
                            }
                        }
                    }
                }
            }
            catch
            {
            }

            try
            {
                HttpWebRequest indexReq = (HttpWebRequest)WebRequest.Create(ServerBaseUrl + "/index.html");
                indexReq.Method = "GET";
                indexReq.Timeout = 600;
                indexReq.ReadWriteTimeout = 600;
                indexReq.Proxy = null;
                using (HttpWebResponse resp = (HttpWebResponse)indexReq.GetResponse())
                {
                    if (resp.StatusCode == HttpStatusCode.OK)
                    {
                        using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                        {
                            string html = sr.ReadToEnd();
                            if (html.IndexOf("IVTV", StringComparison.OrdinalIgnoreCase) >= 0)
                            {
                                result.IsListening = true;
                                result.HasModernState = false;
                            }
                        }
                    }
                }
            }
            catch
            {
            }

            return result;
        }

        private static void RequestGracefulServerStop()
        {
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(ServerBaseUrl + "/api/server/stop");
                req.Method = "POST";
                req.ContentLength = 0;
                req.Timeout = 1000;
                req.ReadWriteTimeout = 1000;
                req.Proxy = null;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                }
            }
            catch
            {
            }
        }

        private static string FindPythonExecutable(string appDir, out string extraArgs)
        {
            extraArgs = string.Empty;

            string bundled = Path.Combine(appDir, "runtime", "pythonw.exe");
            if (File.Exists(bundled))
            {
                return bundled;
            }

            string sysRoot = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
            string pyw = Path.Combine(sysRoot, "pyw.exe");
            if (File.Exists(pyw))
            {
                extraArgs = "-3 ";
                return pyw;
            }

            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string[] candidates = new string[]
            {
                @"C:\Python313\pythonw.exe",
                @"C:\Python312\pythonw.exe",
                @"C:\Python311\pythonw.exe",
                Path.Combine(localAppData, @"Programs\Python\Python313\pythonw.exe"),
                Path.Combine(localAppData, @"Programs\Python\Python312\pythonw.exe"),
                Path.Combine(localAppData, @"Programs\Python\Python311\pythonw.exe")
            };

            foreach (string c in candidates)
            {
                if (File.Exists(c))
                {
                    return c;
                }
            }

            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? string.Empty;
            foreach (string part in pathEnv.Split(';'))
            {
                string trimmed = part.Trim().Trim('"');
                if (trimmed.Length == 0) continue;
                try
                {
                    string candidate = Path.Combine(trimmed, "pythonw.exe");
                    if (File.Exists(candidate))
                    {
                        return candidate;
                    }
                }
                catch
                {
                }
            }

            return string.Empty;
        }

        private static void StartLocalServer(string appDir, string pythonExe, string pythonArgs, string serverPy)
        {
            ProcessStartInfo psi = new ProcessStartInfo
            {
                FileName = pythonExe,
                Arguments = pythonArgs + "\"" + serverPy + "\"",
                WorkingDirectory = appDir,
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden
            };
            Process.Start(psi);
        }

        private static string FindChromiumBrowser()
        {
            string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string[] browsers = new string[]
            {
                @"C:\Program Files\Google\Chrome\Application\chrome.exe",
                @"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                Path.Combine(localAppData, @"Google\Chrome\Application\chrome.exe"),
                @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                @"C:\Program Files\Microsoft\Edge\Application\msedge.exe"
            };

            foreach (string b in browsers)
            {
                if (File.Exists(b))
                {
                    return b;
                }
            }

            return string.Empty;
        }
    }
}
