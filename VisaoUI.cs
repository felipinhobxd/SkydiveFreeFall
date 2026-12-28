using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Windows.Automation;

// Modo --uia do mesmo executável. A consulta de acessibilidade pode depender de
// outro aplicativo lento. Mantê-la fora da janela protege o painel e o Esc.
static class VisaoUI
{
    [StructLayout(LayoutKind.Sequential)] struct Ponto { public int x, y; }
    [StructLayout(LayoutKind.Sequential)] struct Retangulo { public int l, t, r, b; }
    readonly record struct Alvo(long hwnd, string nome, string tipo, int[] rect);
    [DllImport("user32.dll")] static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(nint janela, out uint pid);
    [DllImport("user32.dll")] static extern bool GetWindowRect(nint janela, out Retangulo area);
    [DllImport("user32.dll")] static extern nint WindowFromPoint(Ponto ponto);
    [DllImport("user32.dll")] static extern nint GetAncestor(nint janela, uint modo);
    [DllImport("user32.dll")] static extern bool IsIconic(nint janela);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(nint janela);

    // Não solicitar valores, padrões de texto, senhas, campos de edição ou
    // conteúdo de documentos. Só controles acionáveis oferecem alvos extras.
    static (CacheRequest, Condition) Filtro()
    {
        ControlType[] tipos = {
            ControlType.Button, ControlType.SplitButton, ControlType.MenuItem,
            ControlType.CheckBox, ControlType.RadioButton, ControlType.Hyperlink,
            ControlType.TabItem, ControlType.ListItem, ControlType.TreeItem
        };
        var controles = Array.ConvertAll<ControlType, Condition>(tipos,
            t => new PropertyCondition(AutomationElement.ControlTypeProperty, t));
        var filtro = new AndCondition(new OrCondition(controles),
            new PropertyCondition(AutomationElement.IsPasswordProperty, false),
            new PropertyCondition(AutomationElement.IsEnabledProperty, true),
            new PropertyCondition(AutomationElement.IsOffscreenProperty, false));
        // Um lote por janela, sem chamadas entre processos por propriedade.
        var pedido = new CacheRequest {
            AutomationElementMode = AutomationElementMode.None,
            TreeScope = TreeScope.Element
        };
        pedido.Add(AutomationElement.NameProperty);
        pedido.Add(AutomationElement.ControlTypeProperty);
        pedido.Add(AutomationElement.BoundingRectangleProperty);
        return (pedido, filtro);
    }

    static string Consultar(nint janela, uint painel, CacheRequest pedido, Condition filtro)
    {
        if (janela == 0 || janela != GetForegroundWindow() || IsIconic(janela)
            || !IsWindowVisible(janela) || !GetWindowRect(janela, out var area)
            || GetWindowThreadProcessId(janela, out var pid) == 0 || pid == painel) return "[]";
        var raiz = AutomationElement.FromHandle(janela);
        AutomationElementCollection itens;
        using (pedido.Activate()) itens = raiz.FindAll(TreeScope.Descendants, filtro);
        if (GetForegroundWindow() != janela) return "[]";
        var saida = new List<Alvo>();
        var vistos = new HashSet<(int, int)>();
        for (int i = 0; i < Math.Min(itens.Count, 512) && saida.Count < 80; i++) {
            var item = itens[i].Cached;
            var pos = item.BoundingRectangle;
            if (pos.IsEmpty || !double.IsFinite(pos.X + pos.Y + pos.Width + pos.Height)) continue;
            int l = (int)Math.Floor(pos.Left), t = (int)Math.Floor(pos.Top);
            int r = (int)Math.Ceiling(pos.Right), b = (int)Math.Ceiling(pos.Bottom);
            if (r-l < 5 || b-t < 5 || r-l > 1600 || b-t > 360
                || l < area.l || t < area.t || r > area.r || b > area.b) continue;
            int x = l+(r-l)/2, y = t+(b-t)/2;
            // O retângulo do UIA pode corresponder a um controle coberto.
            // Aceitar o ponto somente quando o Windows o atribui à mesma raiz.
            if (GetAncestor(WindowFromPoint(new Ponto{x=x, y=y}), 2) != janela) continue;
            string nome = item.Name;
            if (string.IsNullOrWhiteSpace(nome) || nome.Length > 80 || !vistos.Add((x,y))) continue;
            nome = string.Join(' ', nome.Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries));
            string tipo = item.ControlType.ProgrammaticName.Replace("ControlType.", "");
            saida.Add(new Alvo(janela.ToInt64(), nome, tipo, new [] { l, t, r, b }));
        }
        return GetForegroundWindow() == janela ? JsonSerializer.Serialize(saida) : "[]";
    }

    public static void Executar()
    {
        string[] args = Environment.GetCommandLineArgs();
        if (args.Length != 3 || !uint.TryParse(args[2], out var painel)) return;
        var leitor = new Thread(() => {
            try {
                using var entrada = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
                using var saida = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false)) { AutoFlush = true };
                var (pedido, filtro) = Filtro();
                // Criar os metadados do serializador na inicialização, sem ler janelas.
                _ = JsonSerializer.Serialize(new List<Alvo> { new(0,"","",Array.Empty<int>()) });
                saida.WriteLine("pronto");
                while (entrada.ReadLine() is { } linha) {
                    string dados = "[]";
                    if (long.TryParse(linha, out var alvo)) {
                        try { dados = Consultar((nint)alvo, painel, pedido, filtro); }
                        catch (Exception) { /* O aplicativo mudou de janela ou o provedor ficou inacessível. */ }
                    }
                    saida.WriteLine(dados);
                }
            } catch (IOException) { /* O servidor já encerrou o pipe. */ }
        });
        leitor.SetApartmentState(ApartmentState.MTA);
        leitor.Start();
        leitor.Join();
    }
}
