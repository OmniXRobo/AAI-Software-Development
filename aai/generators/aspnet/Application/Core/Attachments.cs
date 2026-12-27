using System.Security.Cryptography;
using System.Text.RegularExpressions;

namespace Application.Core;

/// <summary>Content of attached files, outside the public addresses and named by its checksum.</summary>
public static partial class Attachments
{
    private static readonly string[] Types = [".pdf", ".png", ".jpg", ".jpeg", ".docx", ".xlsx", ".csv", ".txt"];

    [GeneratedRegex("""\A[^\x00-\x1f/\\:*?"<>|]{1,190}\z""")]
    private static partial Regex Name();

    public static void Check(string name, byte[] content)
    {
        if (!Name().IsMatch(name) || name.StartsWith('.') || !Types.Contains(Path.GetExtension(name).ToLowerInvariant()))
        {
            throw new ApiError(422, "file", $"Permitted are files of the types {string.Join(", ", Types)}.");
        }
        if (content.Length is 0 or > 10 * 1024 * 1024) throw new ApiError(422, "file", "A file has at most 10 MB and is not empty.");
        if (!Fits(Path.GetExtension(name).ToLowerInvariant(), content)) throw new ApiError(415, "file", "The content of the file does not fit its type.");
    }

    /// <summary>Whether a file begins as its type does, so a renamed program is not stored as a document.</summary>
    private static bool Fits(string type, ReadOnlySpan<byte> content) => type switch
    {
        ".pdf" => content[..Math.Min(1024, content.Length)].IndexOf("%PDF-"u8) >= 0,
        ".png" => content.StartsWith((ReadOnlySpan<byte>)[0x89, 0x50, 0x4E, 0x47]),
        ".jpg" or ".jpeg" => content.StartsWith((ReadOnlySpan<byte>)[0xFF, 0xD8, 0xFF]),
        ".docx" or ".xlsx" => content.StartsWith("PK"u8),
        _ => content.IndexOf((byte)0) < 0, // plain text
    };

    public static string Hash(byte[] data) => Convert.ToHexString(SHA256.HashData(data)).ToLowerInvariant();

    public static string Keep(Settings settings, byte[] content)
    {
        var folder = Directory.CreateDirectory(Path.Combine(settings.Storage, "files")).FullName;
        var hash = Hash(content);
        var path = Path.Combine(folder, hash);
        if (!File.Exists(path))
        {
            var part = Path.Combine(folder, Guid.NewGuid().ToString("N"));
            File.WriteAllBytes(part, content);
            File.Move(part, path, true);
        }
        return hash;
    }

    public static byte[] Read(Settings settings, string hash)
    {
        var path = Path.Combine(settings.Storage, "files", hash);
        var content = File.Exists(path) ? File.ReadAllBytes(path) : [];
        return Hash(content) == hash ? content : throw new ApiError(500, "file", "The stored file is missing or damaged.");
    }
}
