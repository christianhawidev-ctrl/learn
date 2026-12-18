using System.Net;
using System.Net.Http.Json;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace FaceId;

/// <summary>
/// AuraScan API client for .NET 6+ (ASP.NET Core, Blazor server, WinForms/WPF back-ends, school &amp; HR systems).
/// For "Sign in with AuraScan" use ASP.NET Core's built-in OpenID Connect handler (see AspNetCoreSample/Program.cs).
/// <code>
/// var faceid = new FaceIdClient(new HttpClient(), "https://faceid.myorg.ac.ke", Environment.GetEnvironmentVariable("FACEID_SECRET_KEY")!);
/// var r = await faceid.VerifyTokenAsync(tokenFromBrowser);
/// if (r.Valid) { var externalId = r.Payload!["external_id"]?.ToString(); }
/// </code>
/// </summary>
public sealed class FaceIdClient
{
    private readonly HttpClient _http;
    private readonly string _api;

    public FaceIdClient(HttpClient http, string url, string secretKey)
    {
        _http = http;
        _api = url.TrimEnd('/') + "/api/v1";
        _http.DefaultRequestHeaders.Remove("X-API-Key");
        _http.DefaultRequestHeaders.Add("X-API-Key", secretKey);
    }

    public sealed record TokenResult(bool Valid, string? Reason, JsonObject? Payload);

    public sealed class FaceIdException : Exception
    {
        public HttpStatusCode Status { get; }
        public FaceIdException(string message, HttpStatusCode status) : base(message) => Status = status;
    }

    /// <summary>Verify the one-time sign-in token from the browser SDK (expires after 5 minutes, single use).</summary>
    public async Task<TokenResult> VerifyTokenAsync(string token, bool consume = true, CancellationToken ct = default)
    {
        var j = await SendAsync(HttpMethod.Post, "/token/verify", new { token, consume }, ct);
        return new TokenResult(j?["valid"]?.GetValue<bool>() ?? false, j?["reason"]?.ToString(), j?["payload"] as JsonObject);
    }

    /// <summary>Link a passed LIVE face scan (challenge_id from fa.scan() in the browser) to one of your users.</summary>
    public Task<JsonObject?> LinkFaceAsync(string challengeId, string name, string externalId, string? email = null, CancellationToken ct = default)
        => SendAsync(HttpMethod.Post, "/signup", new { challenge_id = challengeId, name, external_id = externalId, email = email ?? "" }, ct);

    public async Task<JsonObject?> LookupAsync(string identifier, CancellationToken ct = default)
    {
        try { return (await SendAsync(HttpMethod.Get, "/persons/lookup?identifier=" + Uri.EscapeDataString(identifier), null, ct))?["person"] as JsonObject; }
        catch (FaceIdException e) when (e.Status == HttpStatusCode.NotFound) { return null; }
    }

    /// <summary>Identify people in a picture (data URL). The reason is stored in AuraScan's audit log.</summary>
    public Task<JsonObject?> SearchImageAsync(string imageDataUrl, string reason, int topK = 5, CancellationToken ct = default)
        => SendAsync(HttpMethod.Post, "/search", new { image = imageDataUrl, reason, top_k = topK }, ct);

    public Task<JsonObject?> SetPasswordAsync(object personId, string password, CancellationToken ct = default)
        => SendAsync(HttpMethod.Put, $"/persons/{personId}/password", new { password }, ct);

    /// <summary>Delete a person and all their face data (offboarding / right to erasure).</summary>
    public Task<JsonObject?> DeletePersonAsync(object personId, CancellationToken ct = default)
        => SendAsync(HttpMethod.Delete, $"/persons/{personId}", null, ct);

    private async Task<JsonObject?> SendAsync(HttpMethod method, string path, object? body, CancellationToken ct)
    {
        using var req = new HttpRequestMessage(method, _api + path);
        if (body != null) req.Content = JsonContent.Create(body);
        using var res = await _http.SendAsync(req, ct);
        var text = await res.Content.ReadAsStringAsync(ct);
        var node = string.IsNullOrWhiteSpace(text) ? new JsonObject() : JsonNode.Parse(text) as JsonObject;
        if (!res.IsSuccessStatusCode)
        {
            var d = node?["detail"];
            var msg = d is JsonObject o ? o["message"]?.ToString() ?? o.ToJsonString() : d?.ToString() ?? text;
            throw new FaceIdException(msg, res.StatusCode);
        }
        return node;
    }
}
