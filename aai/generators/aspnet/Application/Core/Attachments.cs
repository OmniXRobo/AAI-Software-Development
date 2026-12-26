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
    }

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
