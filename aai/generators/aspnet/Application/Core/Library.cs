using System.Text.Json;

namespace Application.Core;

/// <summary>The manuals and training videos in the folder help beside the program. library.json says what there is; the files come only to people who have signed in.</summary>
public static class Library
{
    private static readonly string Folder = Path.Combine(AppContext.BaseDirectory, "help");

    private static readonly Dictionary<string, string> Kinds = new() { [".pdf"] = "application/pdf", [".mp4"] = "video/mp4", [".webm"] = "video/webm", [".vtt"] = "text/vtt; charset=utf-8", [".jpg"] = "image/jpeg", [".png"] = "image/png" };

    public static bool On => Definition.All.Library == true && File.Exists(Path.Combine(Folder, "library.json"));

    public static JsonElement Contents() => On ? JsonSerializer.Deserialize<JsonElement>(File.ReadAllText(Path.Combine(Folder, "library.json"))) : throw ApiError.NotFound();

    /// <summary>The file and its kind. Only a plain name inside the folder is accepted.</summary>
    public static (string Path, string Kind) Of(string name)
    {
        if (!On || name.Length > 120 || name.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('-' or '_' or '.')) || name.StartsWith('.') || Kinds.GetValueOrDefault(Path.GetExtension(name)) is not { } kind) throw ApiError.NotFound();
        var path = Path.Combine(Folder, name);
        return File.Exists(path) ? (path, kind) : throw ApiError.NotFound();
    }
}
