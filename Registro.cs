using System;
using System.IO;
using System.Text;

// Registro de falhas do painel nativo em %LOCALAPPDATA%\SkydiveFreefall\logs\app.log.
// O servidor Python registra o restante em server.log, na mesma pasta.
static class Registro
{
    static readonly object Trava = new();

    public static string Caminho { get; } = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "SkydiveFreefall", "logs", "app.log");

    public static void Erro(string contexto, object? erro)
    {
        try {
            lock (Trava) {
                Directory.CreateDirectory(Path.GetDirectoryName(Caminho)!);
                // Evita crescimento sem limite: acima de 1 MB o arquivo recomeca.
                var info = new FileInfo(Caminho);
                if (info.Exists && info.Length > 1_000_000) File.Delete(Caminho);
                File.AppendAllText(Caminho,
                    $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {contexto}: {erro}{Environment.NewLine}",
                    new UTF8Encoding(false));
            }
        } catch {
            // O registro nunca deve derrubar o aplicativo.
        }
    }
}
