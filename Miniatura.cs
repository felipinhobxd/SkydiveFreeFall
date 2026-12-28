using System;
using System.Text.Json;
using System.Runtime.InteropServices;
using System.Windows;

sealed partial class Painel
{
    string modo = "icone";
    int alturaBarra = 60, alturaMenu = 330;
    bool atalhoMic, atalhoTexto;
    const int Mic = 0x5191, Texto = 0x5192;

    [StructLayout(LayoutKind.Sequential)]
    struct Area { public int X, Y, Direita, Base; }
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

    void DevolverFoco()
    {
        if (GetForegroundWindow() == janela && anterior != janela && IsWindowVisible(anterior))
            SetForegroundWindow(anterior);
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
