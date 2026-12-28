using System;
using System.Text;
using System.Text.Json;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows;
using Microsoft.Web.WebView2.Core;

sealed partial class Painel
{
    string modo = "icone";
    int alturaBarra = 60, alturaMenu = 330;
    bool atalhoMic, atalhoTexto;
    const int Mic = 0x5191, Texto = 0x5192;

    [StructLayout(LayoutKind.Sequential)]
    struct Area { public int X, Y, Direita, Base; }

    [DllImport("user32.dll")] static extern bool IsWindow(nint hwnd);
    [DllImport("user32.dll")] static extern bool IsIconic(nint hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(nint hwnd, int cmd);
    [DllImport("user32.dll")] static extern bool BringWindowToTop(nint hwnd);
    [DllImport("user32.dll")] static extern nint GetAncestor(nint hwnd, uint flags);
    [DllImport("user32.dll")] static extern nint GetTopWindow(nint hwnd);
    [DllImport("user32.dll")] static extern nint GetWindow(nint hwnd, uint cmd);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(nint hwnd, out uint pid);
    [DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW")] static extern nint GetWindowLongPtr(nint hwnd, int indice);
    [DllImport("user32.dll")] static extern bool GetWindowRect(nint hwnd, out Area area);
    [DllImport("user32.dll")] static extern bool SwitchToThisWindow(nint hwnd, bool alt);
    [DllImport("user32.dll")] static extern bool GetClassNameW(nint hwnd, StringBuilder nome, int max);
    [DllImport("user32.dll")] static extern void keybd_event(byte vk, byte scan, uint flags, uint extra);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(nint hwnd, int atributo, out int valor, int tamanho);
    static readonly string[] ClassesShell = {
        "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow", "ForegroundStaging", "MultitaskingViewFrame"
    };
    [DllImport("user32.dll")] static extern bool SystemParametersInfoW(uint acao, uint arg, out Area area, uint flags);
    [DllImport("gdi32.dll")] static extern nint CreateRoundRectRgn(int x, int y, int direita, int baixo, int dx, int dy);
    [DllImport("gdi32.dll")] static extern bool DeleteObject(nint obj);
    [DllImport("user32.dll")] static extern int SetWindowRgn(nint hwnd, nint regiao, bool desenhar);
    [DllImport("user32.dll")] static extern bool RegisterHotKey(nint hwnd, int id, uint mods, uint tecla);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(nint hwnd, int id);

    // Uma única janela física. O Windows encaminha cliques nos cantos
    // arredondados e fora da barra diretamente ao aplicativo de baixo.
    void Posicionar()
    {
        var (w,h,r) = modo switch {
            "barra"   => (422, alturaBarra, 30),
            "aviso"   => (382, 54, 27),
            "menu"    => (286, alturaMenu, 22),
            "painel"  => (466, 516, 26),
            "ajustes" => (440, 652, 26),
            "conexao" => (354, 236, 24),
            _         => (54, 54, 27)
        };
        if (!SystemParametersInfoW(0x30,0,out var area,0))
            area = new Area { Direita=GetSystemMetrics(0), Base=GetSystemMetrics(1) };
        w = Math.Min(w, Math.Max(1,area.Direita-area.X));
        h = Math.Min(h, Math.Max(1,area.Base-area.Y-10));
        int x = area.X + (area.Direita-area.X-w)/2, y = area.Y+10;
        // HWND_TOPMOST e SWP_NOACTIVATE. A mudança de tamanho nunca pede foco.
        SetWindowPos(janela, -1, x, y, w, h, 0x0010);
        nint forma = CreateRoundRectRgn(0,0,w+1,h+1,r*2,r*2);
        // Em caso de sucesso o sistema passa a ser dono do identificador.
        if (forma != 0 && SetWindowRgn(janela,forma,true)==0) DeleteObject(forma);
    }

    void TrocarVista(string pedido)
    {
        var partes = pedido.Split(':');
        if (partes.Length < 2 || partes[1] is not ("icone" or "aviso" or "menu" or "barra" or "painel" or "ajustes" or "conexao")) return;
        bool abrir = modo != partes[1];
        modo = partes[1];
        if (partes.Length == 3 && int.TryParse(partes[2],out var h)) {
            if (modo == "barra") alturaBarra = Math.Clamp(h,60,160);
            if (modo == "menu") alturaMenu = Math.Clamp(h,180,540);
        }
        Posicionar();
        if (abrir && modo == "barra") {
            // O clique ou o atalho de digitação autorizou o foco no WebView.
            navegador.Focus();
            Avisar("digitar");
        }
    }

    static string ClasseJanela(nint h)
    {
        var nome = new StringBuilder(64);
        GetClassNameW(h, nome, nome.Capacity);
        return nome.ToString();
    }

    // Janela de outro processo que pode receber o foco: existe, esta visivel,
    // nao esta oculta pelo DWM (apps suspensos) e nao pertence a este painel.
    bool JanelaValida(nint h)
    {
        if (h == 0) return false;
        nint raiz = GetAncestor(h, 2); // GA_ROOT
        if (raiz != 0) h = raiz;
        if (h == janela || !IsWindow(h) || !IsWindowVisible(h)) return false;
        if (DwmGetWindowAttribute(h, 14, out int oculta, sizeof(int)) == 0 && oculta != 0) return false;
        GetWindowThreadProcessId(h, out uint pid);
        return pid != 0 && pid != Environment.ProcessId;
    }

    // Ultimo recurso quando o handle guardado em `anterior` fechou ou virou
    // invalido: pega a primeira janela de aplicativo visivel na ordem Z.
    nint ProcurarJanela()
    {
        for (nint h = GetTopWindow(0); h != 0; h = GetWindow(h, 2)) { // GW_HWNDNEXT
            if (h == janela || GetWindow(h, 4) != 0) continue; // GW_OWNER
            if (!JanelaValida(h)) continue;
            if (Array.IndexOf(ClassesShell, ClasseJanela(h)) >= 0) continue;
            if (GetWindowRect(h, out var r) && (r.Direita - r.X < 160 || r.Base - r.Y < 90)) continue;
            long ex = GetWindowLongPtr(h, -20).ToInt64();
            if ((ex & 0x00000080L) != 0) continue; // WS_EX_TOOLWINDOW
            return h;
        }
        return 0;
    }

    async Task<bool> RestaurarFoco()
    {
        nint atual = GetForegroundWindow();
        // Se o usuario ja esta em outra janela valida, nao roubar o foco de volta.
        if (JanelaValida(atual)) return true;
        nint alvo = (anterior != 0 && JanelaValida(anterior)) ? GetAncestor(anterior, 2) : 0;
        if (alvo == 0) alvo = ProcurarJanela();
        if (alvo == 0) {
            Registro.Erro("foco: nenhuma janela de destino valida", $"anterior=0x{anterior:X}");
            return false;
        }
        anterior = alvo;
        nint fg = atual;
        for (int tentativa = 0; tentativa < 10; tentativa++) {
            if (JanelaValida(fg)) return true;
            if (IsIconic(alvo)) ShowWindowAsync(alvo, 9); // SW_RESTORE
            if (tentativa >= 4) {
                // Um toque de Alt destrava o bloqueio de primeiro plano do Windows
                // quando o painel perdeu o direito de trocar a janela ativa.
                keybd_event(0x12, 0, 0, 0);
                keybd_event(0x12, 0, 2, 0);
            }
            SetForegroundWindow(alvo);
            if (tentativa >= 2) BringWindowToTop(alvo);
            if (tentativa >= 6) SwitchToThisWindow(alvo, true);
            await Task.Delay(tentativa < 2 ? 12 : 30);
            fg = GetForegroundWindow();
            if (fg == alvo) return true;
        }
        if (JanelaValida(fg)) return true;
        Registro.Erro("foco: nao consegui devolver o foco",
            $"alvo=0x{alvo:X} classe={ClasseJanela(alvo)} atual=0x{fg:X} classe={ClasseJanela(fg)}");
        return false;
    }

    // Devolve o foco antes de avisar o painel. O servidor so captura a tela
    // depois desse aviso, entao a janela de destino ja precisa estar na frente.
    async Task DevolverFocoAsync(CoreWebView2? web = null)
    {
        bool ok = false;
        try { ok = await RestaurarFoco(); }
        catch (Exception erro) { Registro.Erro("foco: falha ao restaurar", erro); }
        if (web == null) return;
        try {
            web.PostWebMessageAsJson(ok ? "{\"pronto\":true}" : "{\"pronto\":true,\"foco\":false}");
        } catch (Exception erro) {
            Registro.Erro("foco: avisar painel", erro);
        }
    }

    void RegistrarAtalhos()
    {
        // Ctrl+Alt e MOD_NOREPEAT. Ctrl+M continua restrito ao próprio app.
        atalhoMic = RegisterHotKey(janela,Mic,0x4003,0x4D);
        atalhoTexto = RegisterHotKey(janela,Texto,0x4003,0x20);
    }

    void RemoverAtalhos()
    {
        if (atalhoMic) UnregisterHotKey(janela,Mic);
        if (atalhoTexto) UnregisterHotKey(janela,Texto);
    }

    void Avisar(string acao)
    {
        if (!fechado && navegador.CoreWebView2 is { } web)
            web.PostWebMessageAsJson(JsonSerializer.Serialize(new { acao, atalhoMic, atalhoTexto }));
    }

    void Atalho(int id)
    {
        if (id == Mic && atalhoMic) Avisar("microfone");
        if (id == Texto && atalhoTexto && modo != "ajustes") {
            Activate();
            navegador.Focus();
            Avisar("atalhoTexto");
        }
    }
}
