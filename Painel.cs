using System;
using System.IO;
using System.Diagnostics;
using System.Text.Json;
using System.Threading.Tasks;
using System.Threading;
using System.Windows;
using System.Windows.Interop;
using System.Windows.Media;
using System.Runtime.InteropServices;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

sealed partial class Painel : Window
{
    const string Origem = "http://127.0.0.1:8765/";
    const string Pagina = Origem + "?desktop=1";
    readonly WebView2 navegador = new();
    nint janela, anterior;
    bool fechado;
    Process? servidor;
    bool iniciando;
    string? conexao;

    [STAThread]
    static void Main()
    {
        if (Array.IndexOf(Environment.GetCommandLineArgs(), "--uia") >= 0) {
            VisaoUI.Executar();
            return;
        }
        AppDomain.CurrentDomain.UnhandledException += (_, e) => Registro.Erro("exceção não tratada", e.ExceptionObject);
        using var instancia = new Mutex(true, @"Local\SkydiveFreefallWPF", out bool nova);
        if (!nova) return;
        var app = new Application();
        app.DispatcherUnhandledException += (_, e) => Registro.Erro("erro na interface", e.Exception);
        app.Run(new Painel());
    }

    Painel()
    {
        // Título distinto para o controlador do Chrome não reposicionar o painel.
        Title = "Skydive Freefall · Windows";
        WindowStyle = WindowStyle.None;
        ResizeMode = ResizeMode.NoResize;
        ShowActivated = false;
        Topmost = true;
        UseLayoutRounding = true;
        Width = Height = 54;
        WindowStartupLocation = WindowStartupLocation.Manual;
        Background = new SolidColorBrush(Color.FromRgb(25, 25, 53));
        Content = navegador;
        SourceInitialized += (_, _) => {
            janela = new WindowInteropHelper(this).Handle;
            anterior = GetForegroundWindow();
            HwndSource.FromHwnd(janela).AddHook(Filtrar);
            Posicionar();
            RegistrarAtalhos();
        };
        StateChanged += (_, _) => {
            if (WindowState == WindowState.Minimized) {
                WindowState = WindowState.Normal;
                Posicionar();
            }
        };
        Deactivated += (_, _) => {
            // Guarda para onde o foco realmente foi; o WM_ACTIVATE nem sempre
            // traz um lParam utilizavel (pode vir 0 ou uma janela ja fechada).
            nint fg = GetForegroundWindow();
            if (JanelaValida(fg)) anterior = GetAncestor(fg, 2);
            if (modo is "menu" or "barra" or "conexao") Avisar("fora");
        };
        Loaded += Abrir;
        Closed += (_, _) => {
            fechado = true;
            RemoverAtalhos();
            navegador.Dispose();
            if (servidor is { HasExited:false }) servidor.StandardInput.Close();
        };
    }

    nint Filtrar(nint hwnd, int msg, nint tecla, nint dados, ref bool tratado)
    {
        // Bloqueia WM_SYSCOMMAND / SC_MINIMIZE.
        if (msg == 0x112 && (tecla.ToInt64() & 0xfff0) == 0xf020) tratado = true;
        // WM_ACTIVATE informa qual janela perdeu o foco quando o usuário veio digitar.
        if (msg == 6 && (tecla.ToInt64() & 0xffff) != 0 && dados != 0 && dados != janela) {
            nint raiz = GetAncestor(dados, 2);
            if (JanelaValida(raiz)) anterior = raiz;
        }
        if (msg == 0x312) { Atalho((int)tecla); tratado = true; }
        if (msg == 0x7e) Dispatcher.InvokeAsync(() => Posicionar()); // WM_DISPLAYCHANGE
        return 0;
    }

    [DllImport("user32.dll")] static extern int GetSystemMetrics(int indice);
    [DllImport("user32.dll")] static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(nint hwnd);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(nint hwnd);
    [DllImport("user32.dll")] static extern bool SetWindowDisplayAffinity(nint hwnd, uint modo);
    [DllImport("user32.dll")] static extern bool SetWindowPos(nint hwnd, nint depois,
        int x, int y, int largura, int altura, uint flags);

    async void Abrir(object sender, RoutedEventArgs args)
    {
        try {
            var perfil = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "SkydiveFreefall", "WebView2");
            var ambiente = await CoreWebView2Environment.CreateAsync(null, perfil);
            if (fechado) return;
            await navegador.EnsureCoreWebView2Async(ambiente);
            if (fechado) return;
            Posicionar();
            navegador.ZoomFactor = 1 / VisualTreeHelper.GetDpi(this).DpiScaleX;
            var web = navegador.CoreWebView2;
            web.Settings.IsZoomControlEnabled = false;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.AreBrowserAcceleratorKeysEnabled = false;
            web.Settings.AreDefaultContextMenusEnabled = false;
            web.Settings.IsStatusBarEnabled = false;
            web.Settings.IsPinchZoomEnabled = false;
            web.NewWindowRequested += (_, e) => e.Handled = true;
            web.NavigationStarting += (_, e) => e.Cancel = e.Uri != Pagina;
            web.WindowCloseRequested += (_, _) => Dispatcher.InvokeAsync(Close);
            web.WebMessageReceived += (_, e) => {
                if (e.Source != Pagina) return;
                if (e.WebMessageAsJson.StartsWith("\"vista:", StringComparison.Ordinal)) {
                    TrocarVista(e.TryGetWebMessageAsString());
                    return;
                }
                switch (e.WebMessageAsJson) {
                    case "\"devolver\"": _ = DevolverFocoAsync(); break;
                    case "\"active\"":
                        // Evita interpretar a animação do próprio painel como uma reação ao clique.
                        if (OperatingSystem.IsWindowsVersionAtLeast(10,0,19041))
                            SetWindowDisplayAffinity(janela,0x11);
                        _ = DevolverFocoAsync(web);
                        break;
                    case "\"idle\"":
                        SetWindowDisplayAffinity(janela,0);
                        if (modo == "icone") Posicionar();
                        break;
                    case "\"close\"": Dispatcher.InvokeAsync(Close); break;
                    case "\"connect\"": _ = Conectar(web); break;
                }
            };
            web.NavigationCompleted += (_, _) => Avisar("atalhos");
            ConfigurarArquivos(web, ambiente);
            web.Navigate(Pagina);
        } catch (Exception erro) {
            Registro.Erro("abrir WebView2", erro);
            if (!fechado) {
                MessageBox.Show("Falha ao abrir o WebView2. " + erro.Message, Title);
                Close();
            }
        }
    }

    async Task Conectar(CoreWebView2 web)
    {
        if (iniciando || fechado) return;
        if (servidor is { HasExited:false } && conexao != null) {
            web.PostWebMessageAsJson(conexao);
            return;
        }
        iniciando = true;
        conexao = null;
        try {
            var python = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                @"Freefall\brain\python\python.exe");
            if (!File.Exists(python)) throw new FileNotFoundException("Instale o Freefall para Windows.");
            var pasta = Path.Combine(AppContext.BaseDirectory,"bridge");
            var inicio = new ProcessStartInfo(python) {
                WorkingDirectory = pasta, UseShellExecute = false, CreateNoWindow = true,
                RedirectStandardInput = true, RedirectStandardOutput = true,
                ArgumentList = { "-B", "-X", "utf8", Path.Combine(pasta,"servidor.py"), "--port", "8765" }
            };
            // A chave efêmera vem pelo pipe privado, sem persistência ou parâmetro de URL.
            inicio.Environment["SKYDIVE_PANEL"] = janela.ToInt64().ToString();
            var processo = Process.Start(inicio) ?? throw new IOException();
            servidor = processo;
            var linha = await processo.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(30));
            if (fechado) return;
            using var dados = JsonDocument.Parse(linha ?? "{}");
            var porta = dados.RootElement.GetProperty("porta").GetInt32();
            var sessao = dados.RootElement.GetProperty("sessao").GetString();
            conexao = JsonSerializer.Serialize(new {porta, sessao});
            web.PostWebMessageAsJson(conexao);
            _ = Monitorar(web, processo);
        } catch (Exception erro) {
            Registro.Erro("iniciar serviço local", erro);
            if (servidor is { HasExited:false }) servidor.StandardInput.Close();
            if (!fechado) web.PostWebMessageAsJson(JsonSerializer.Serialize(new {
                falha = erro is FileNotFoundException ? erro.Message : "Falha ao iniciar o Freefall. Verifique os logs do aplicativo."
            }));
        } finally {
            iniciando = false;
        }
    }

    async Task Monitorar(CoreWebView2 web, Process processo)
    {
        await processo.WaitForExitAsync();
        if (servidor == processo) {
            servidor = null;
            conexao = null;
            if (!fechado) web.PostWebMessageAsJson(JsonSerializer.Serialize(new {
                falha = "O serviço local foi encerrado."
            }));
        }
        processo.Dispose();
    }

    static void ConfigurarArquivos(CoreWebView2 web, CoreWebView2Environment ambiente)
    {
        // A UI usa sempre a mesma origem local para manter histórico e preferências.
        var pasta = Path.Combine(AppContext.BaseDirectory, "static");
        var arquivos = new System.Collections.Generic.Dictionary<string,string>();
        foreach (var nome in Directory.EnumerateFiles(pasta, "*", SearchOption.AllDirectories))
            arquivos["/static/" + Path.GetRelativePath(pasta,nome).Replace('\\','/')] = nome;
        arquivos["/"] = Path.Combine(pasta,"index.html");
        web.AddWebResourceRequestedFilter(Origem + "*", CoreWebView2WebResourceContext.All);
        web.WebResourceRequested += (_, e) => {
            if (e.Request.Method != "GET" ||
                !arquivos.TryGetValue(new Uri(e.Request.Uri).AbsolutePath, out var nome)) return;
            string tipo = Path.GetExtension(nome) switch {
                ".html" => "text/html; charset=utf-8", ".css" => "text/css; charset=utf-8",
                ".js" => "text/javascript; charset=utf-8", ".jpg" => "image/jpeg",
                ".png" => "image/png", ".ico" => "image/x-icon", ".wav" => "audio/wav",
                _ => "application/octet-stream"
            };
            e.Response = ambiente.CreateWebResourceResponse(new MemoryStream(File.ReadAllBytes(nome)),
                200, "OK", "Content-Type: " + tipo + "\r\nCache-Control: no-store");
        };
    }
}

