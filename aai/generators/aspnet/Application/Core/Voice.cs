using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;

namespace Application.Core;

/// <summary>An optional service on your side that turns speech into text and text into speech, with the interface /v1/audio of OpenAI that several open programs offer too.
/// Without its address the page uses what the browser of the person can do. Nothing that is said is stored.</summary>
public static class Voice
{
    private const int Largest = 6 * 1024 * 1024;
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(40) };
    private static readonly SemaphoreSlim Turn = new(4);

    private static string Set(string name) => Environment.GetEnvironmentVariable(name) ?? "";

    private static string Address => Set("SPEECH_URL").TrimEnd('/');
    public static bool Hears => Address != "" && Set("SPEECH_TO_TEXT_MODEL") != "";
    public static bool Speaks => Address != "" && Set("TEXT_TO_SPEECH_MODEL") != "";

    private static ApiError Missing() => new(503, "voice", "The voice service does not answer. You can type instead.") { Arabic = "خدمة الصوت لا تستجيب. يمكنك الكتابة بدلاً من ذلك." };

    public static async Task<string> Hear(string sound, string kind, string language, CancellationToken stop)
    {
        if (!Hears) throw Missing();
        byte[] bytes;
        try
        {
            bytes = Convert.FromBase64String(sound);
        }
        catch (FormatException)
        {
            throw new ApiError(400, "request", "The request is not valid.");
        }
        if (bytes.Length is 0 or > Largest) throw new ApiError(422, "too_many", "The recording is empty or too long.");
        var ending = kind.Contains("mp4") ? "mp4" : kind.Contains("ogg") ? "ogg" : kind.Contains("wav") ? "wav" : "webm";
        using var form = new MultipartFormDataContent { { new ByteArrayContent(bytes), "file", $"speech.{ending}" }, { new StringContent(Set("SPEECH_TO_TEXT_MODEL")), "model" }, { new StringContent(language == "ar" ? "ar" : "en"), "language" } };
        using var answer = JsonDocument.Parse(await Ask("transcriptions", form, stop));
        return answer.RootElement.TryGetProperty("text", out var text) ? text.GetString()?.Trim() ?? "" : throw Missing();
    }

    public static async Task<byte[]> Speak(string text, string language, CancellationToken stop)
    {
        if (!Speaks) throw Missing();
        if (text.Length is 0 or > 1500) throw new ApiError(422, "validation", "The request is not valid.");
        var voice = Set(language == "ar" ? "SPEECH_VOICE_AR" : "SPEECH_VOICE_EN");
        var body = JsonSerializer.Serialize(new { model = Set("TEXT_TO_SPEECH_MODEL"), input = text, voice = voice == "" ? "onyx" : voice, response_format = "mp3" });
        return await Ask("speech", new StringContent(body, Encoding.UTF8, "application/json"), stop);
    }

    private static async Task<byte[]> Ask(string what, HttpContent content, CancellationToken stop)
    {
        await Turn.WaitAsync(stop);
        try
        {
            using var ask = new HttpRequestMessage(HttpMethod.Post, $"{Address}/v1/audio/{what}") { Content = content };
            if (Set("SPEECH_KEY") is { Length: > 0 } key) ask.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
            using var answer = await Http.SendAsync(ask, stop);
            answer.EnsureSuccessStatusCode();
            return await answer.Content.ReadAsByteArrayAsync(stop);
        }
        catch (Exception e) when (e is HttpRequestException or UriFormatException || (e is TaskCanceledException && !stop.IsCancellationRequested))
        {
            throw Missing();
        }
        finally
        {
            Turn.Release();
        }
    }
}
