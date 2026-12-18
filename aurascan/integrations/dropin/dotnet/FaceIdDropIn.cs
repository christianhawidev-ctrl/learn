// AuraScan drop-in for an EXISTING ASP.NET Core app (.NET 6, 7, 8+): MVC, Razor Pages, Blazor Server, minimal APIs.
// Nothing in your app or database changes. The kit only READS your users table.
//
//  1. Copy this file into your project.
//  2. One line in Program.cs, after app.UseAuthentication():
//
//     // A) Cookie authentication + your own users table (any ADO.NET provider: SqlClient, MySqlConnector, Npgsql, Sqlite)
//     app.MapFaceIdDropIn(o => {
//         o.FaceIdUrl = "https://faceid.myorg.ac.ke";
//         o.SecretKey = builder.Configuration["FaceId:SecretKey"]!;
//         o.Connection = () => new SqlConnection(builder.Configuration.GetConnectionString("Default"));
//         o.UsersTable = "Users"; o.MatchColumn = "StaffNo";        // value the admin types into AuraScan "External ID"
//         o.Claims = new() { [ClaimTypes.NameIdentifier] = "Id", [ClaimTypes.Name] = "UserName", [ClaimTypes.Role] = "Role" };
//         o.AfterLogin = "/Home/Index";
//     });
//
//     // B) ASP.NET Core Identity: signs in through SignInManager (same cookie, same claims as a password login)
//     app.MapFaceIdDropIn(o => { o.FaceIdUrl = "..."; o.SecretKey = "..."; o.UseIdentity<ApplicationUser>(u => u.StaffNo); });
//
//     // C) Anything else: o.SignIn = async (ctx, externalId) => { ...your own sign-in...; return true; };
//
//  3. One line on your login page:
//     <script src="https://faceid.myorg.ac.ke/static/faceid-button.js" data-key="pk_..." data-login="/faceid/login"></script>

using System.Data.Common;
using System.Linq.Expressions;
using System.Net.Http.Json;
using System.Security.Claims;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Microsoft.AspNetCore.Identity;
using Microsoft.AspNetCore.Routing;
using Microsoft.Extensions.DependencyInjection;

namespace FaceId.DropIn;

public sealed class FaceIdDropInOptions
{
    public string FaceIdUrl { get; set; } = "";
    public string SecretKey { get; set; } = "";
    public string Prefix { get; set; } = "/faceid";
    public string AfterLogin { get; set; } = "/";

    // A) table lookup (read-only)
    public Func<DbConnection>? Connection { get; set; }
    public string UsersTable { get; set; } = "Users";
    public string MatchColumn { get; set; } = "Id";
    /// <summary>Claim type -> column. Copy what your password login puts in its ClaimsIdentity.</summary>
    public Dictionary<string, string> Claims { get; set; } = new() { [ClaimTypes.NameIdentifier] = "Id" };
    /// <summary>Cookie scheme to sign in with (null = your default scheme).</summary>
    public string? Scheme { get; set; }
    /// <summary>Optional self-service: the column that your NameIdentifier claim holds.</summary>
    public string CurrentUserColumn { get; set; } = "Id";
    public string NameColumn { get; set; } = "Name";
    public string EmailColumn { get; set; } = "Email";

    // B / C) custom sign-in: return false if no such user. For self-service also set CurrentUserExternalId.
    public Func<HttpContext, string, Task<bool>>? SignIn { get; set; }
    public Func<HttpContext, Task<(string ExternalId, string Name, string Email)?>>? CurrentUserExternalId { get; set; }

    /// <summary>ASP.NET Core Identity: match the AuraScan External ID against a property of your user class.</summary>
    public void UseIdentity<TUser>(Expression<Func<TUser, string?>> externalIdOf) where TUser : class
    {
        var read = externalIdOf.Compile();
        SignIn = async (ctx, ext) =>
        {
            var users = ctx.RequestServices.GetRequiredService<UserManager<TUser>>();
            var match = Expression.Lambda<Func<TUser, bool>>(
                Expression.Equal(externalIdOf.Body, Expression.Constant(ext, typeof(string))), externalIdOf.Parameters);
            var user = users.Users.Where(match).FirstOrDefault();      // translated to SQL by EF Core
            if (user is null) return false;
            await ctx.RequestServices.GetRequiredService<SignInManager<TUser>>().SignInAsync(user, isPersistent: false, authenticationMethod: "face");
            return true;
        };
        CurrentUserExternalId = async ctx =>
        {
            var users = ctx.RequestServices.GetRequiredService<UserManager<TUser>>();
            var user = await users.GetUserAsync(ctx.User);
            if (user is null || read(user) is not { Length: > 0 } ext) return null;
            return (ext, await users.GetUserNameAsync(user) ?? ext, await users.GetEmailAsync(user) ?? "");
        };
    }
}

public static class FaceIdDropInExtensions
{
    private static readonly HttpClient Http = new() { Timeout = TimeSpan.FromSeconds(15) };

    public static IEndpointRouteBuilder MapFaceIdDropIn(this IEndpointRouteBuilder app, Action<FaceIdDropInOptions> configure)
    {
        var o = new FaceIdDropInOptions();
        configure(o);
        if (string.IsNullOrEmpty(o.FaceIdUrl) || string.IsNullOrEmpty(o.SecretKey) || (o.Connection is null && o.SignIn is null))
            throw new InvalidOperationException("AuraScan drop-in: set FaceIdUrl, SecretKey and Connection (or SignIn / UseIdentity).");
        var p = o.Prefix.TrimEnd('/');

        app.MapPost(p + "/login", async (HttpContext ctx) =>
        {
            var token = (await ReadJson(ctx))?["token"]?.ToString() ?? "";
            JsonObject? r;
            try { r = await Api(o, HttpMethod.Post, "/token/verify", new { token }); }
            catch (FaceIdError) { return Json(502, new { error = "Could not reach the AuraScan server. Please use your password." }); }
            catch (HttpRequestException) { return Json(502, new { error = "Could not reach the AuraScan server. Please use your password." }); }
            if (r?["valid"]?.GetValue<bool>() != true)
                return Json(401, new { error = $"Face sign-in failed: {r?["reason"]?.ToString() ?? "not verified"}. Please try again." });
            var ext = r["payload"]?["external_id"]?.ToString()?.Trim() ?? "";
            var ok = ext.Length > 0 && (o.SignIn is not null ? await o.SignIn(ctx, ext) : await SignInFromTable(o, ctx, ext));
            if (!ok) return Json(403, new { error = "Your face is recognised, but it is not linked to an account here yet. Please contact the administrator." });
            return Json(200, new { ok = true, redirect = o.AfterLogin });
        }).AllowAnonymous();

        app.MapMethods(p + "/enable", new[] { "GET", "POST", "DELETE" }, async (HttpContext ctx) =>
        {
            var me = await CurrentUser(o, ctx);
            if (me is null) return Json(401, new { error = "Please sign in with your password first." });
            var (ext, name, email) = me.Value;                         // from YOUR database / identity, never from the browser
            try
            {
                var existing = await Lookup(o, ext);
                if (HttpMethods.IsGet(ctx.Request.Method)) return Json(200, new { enabled = existing is not null });
                if (HttpMethods.IsDelete(ctx.Request.Method))
                {
                    if (existing is not null) await Api(o, HttpMethod.Delete, $"/persons/{existing["id"]}", null);
                    return Json(200, new { ok = true, message = "Face sign-in turned off and your face data deleted." });
                }
                var ch = (await ReadJson(ctx))?["challenge_id"]?.ToString();
                if (string.IsNullOrEmpty(ch)) return Json(400, new { error = "Missing face scan" });
                if (existing is not null) await Api(o, HttpMethod.Post, $"/persons/{existing["id"]}/faces", new { challenge_id = ch });
                else await Api(o, HttpMethod.Post, "/signup", new { challenge_id = ch, external_id = ext, person_code = ext, name, email });
                return Json(200, new { ok = true, message = "Face sign-in is now enabled for your account." });
            }
            catch (FaceIdError e) { return Json((int)e.Status < 500 ? 400 : 502, new { error = e.Message }); }
        });

        return app;
    }

    // ---------------------------------------------------------------- your database (read-only)
    private static string Ident(string n) =>
        Regex.IsMatch(n, "^[A-Za-z0-9_.]+$") ? n : throw new InvalidOperationException($"Invalid table/column name: {n}");

    private static async Task<Dictionary<string, object?>?> FindRow(FaceIdDropInOptions o, string column, string value)
    {
        await using var conn = o.Connection!();
        await conn.OpenAsync();
        await using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT * FROM {Ident(o.UsersTable)} WHERE {Ident(column)} = @v";
        var prm = cmd.CreateParameter(); prm.ParameterName = "@v"; prm.Value = value; cmd.Parameters.Add(prm);
        await using var rd = await cmd.ExecuteReaderAsync();
        if (!await rd.ReadAsync()) return null;
        var row = new Dictionary<string, object?>(StringComparer.OrdinalIgnoreCase);
        for (var i = 0; i < rd.FieldCount; i++) row[rd.GetName(i)] = rd.IsDBNull(i) ? null : rd.GetValue(i);
        return row;
    }

    private static async Task<bool> SignInFromTable(FaceIdDropInOptions o, HttpContext ctx, string ext)
    {
        var row = await FindRow(o, o.MatchColumn, ext);
        if (row is null) return false;
        var claims = o.Claims.Where(kv => row.TryGetValue(kv.Value, out var v) && v is not null)
                             .Select(kv => new Claim(kv.Key, Convert.ToString(row[kv.Value])!)).ToList();
        claims.Add(new Claim("amr", "face"));
        var scheme = o.Scheme ?? (await ctx.RequestServices.GetRequiredService<IAuthenticationSchemeProvider>().GetDefaultSignInSchemeAsync())?.Name
                     ?? "Cookies";
        await ctx.SignInAsync(scheme, new ClaimsPrincipal(new ClaimsIdentity(claims, scheme, ClaimTypes.Name, ClaimTypes.Role)));
        return true;
    }

    private static async Task<(string, string, string)?> CurrentUser(FaceIdDropInOptions o, HttpContext ctx)
    {
        if (o.CurrentUserExternalId is not null) return await o.CurrentUserExternalId(ctx);
        if (o.Connection is null || ctx.User.Identity?.IsAuthenticated != true) return null;
        var id = ctx.User.FindFirstValue(ClaimTypes.NameIdentifier);
        if (string.IsNullOrEmpty(id)) return null;
        var row = await FindRow(o, o.CurrentUserColumn, id);
        if (row is null || row.GetValueOrDefault(o.MatchColumn) is not { } ext) return null;
        var s = Convert.ToString(ext)!;
        return (s, Convert.ToString(row.GetValueOrDefault(o.NameColumn)) ?? s, Convert.ToString(row.GetValueOrDefault(o.EmailColumn)) ?? "");
    }

    // ---------------------------------------------------------------- AuraScan API (secret key)
    private sealed class FaceIdError : Exception
    {
        public System.Net.HttpStatusCode Status { get; }
        public FaceIdError(string m, System.Net.HttpStatusCode s) : base(m) => Status = s;
    }

    private static async Task<JsonObject?> Api(FaceIdDropInOptions o, HttpMethod method, string path, object? body)
    {
        using var req = new HttpRequestMessage(method, o.FaceIdUrl.TrimEnd('/') + "/api/v1" + path);
        req.Headers.Add("X-API-Key", o.SecretKey);
        if (body is not null) req.Content = JsonContent.Create(body);
        using var res = await Http.SendAsync(req);
        var text = await res.Content.ReadAsStringAsync();
        var node = string.IsNullOrWhiteSpace(text) ? new JsonObject() : JsonNode.Parse(text) as JsonObject;
        if (!res.IsSuccessStatusCode)
        {
            var d = node?["detail"];
            throw new FaceIdError(d is JsonObject j ? j["message"]?.ToString() ?? j.ToJsonString() : d?.ToString() ?? text, res.StatusCode);
        }
        return node;
    }

    private static async Task<JsonObject?> Lookup(FaceIdDropInOptions o, string ext)
    {
        try
        {
            var p = (await Api(o, HttpMethod.Get, "/persons/lookup?identifier=" + Uri.EscapeDataString(ext), null))?["person"] as JsonObject;
            return p?["external_id"]?.ToString() == ext ? p : null;
        }
        catch (FaceIdError e) when (e.Status == System.Net.HttpStatusCode.NotFound) { return null; }
    }

    private static async Task<JsonNode?> ReadJson(HttpContext ctx)
    {
        try { return await JsonNode.ParseAsync(ctx.Request.Body); } catch { return null; }
    }

    private static IResult Json(int status, object body) => new NoStoreJson(status, body);

    private sealed class NoStoreJson : IResult
    {
        private readonly int _status; private readonly object _body;
        public NoStoreJson(int status, object body) { _status = status; _body = body; }
        public Task ExecuteAsync(HttpContext ctx)
        {
            ctx.Response.Headers["Cache-Control"] = "no-store";
            return Results.Json(_body, statusCode: _status).ExecuteAsync(ctx);
        }
    }

}
