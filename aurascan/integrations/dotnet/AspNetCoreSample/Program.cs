// ASP.NET Core 8: "Sign in with AuraScan" using the built-in OpenID Connect handler.
// Register in AuraScan → Developers / API → Single sign-on with redirect URL: https://YOUR-APP/signin-faceid
using System.Security.Claims;
using Microsoft.AspNetCore.Authentication;
using Microsoft.AspNetCore.Authentication.Cookies;
using Microsoft.AspNetCore.Authentication.OpenIdConnect;

var builder = WebApplication.CreateBuilder(args);
var cfg = builder.Configuration.GetSection("FaceId");   // appsettings.json → "FaceId": { "Url", "ClientId", "ClientSecret", "SecretKey" }
var dev = builder.Environment.IsDevelopment();

builder.Services.AddAuthentication(o =>
    {
        o.DefaultScheme = CookieAuthenticationDefaults.AuthenticationScheme;
        o.DefaultChallengeScheme = "AuraScan";
    })
    .AddCookie(o =>
    {
        o.AccessDeniedPath = "/verify-face";            // signed in with a password but the page needs a face → step up
        if (dev) o.Cookie.SecurePolicy = CookieSecurePolicy.SameAsRequest;
    })
    .AddOpenIdConnect("AuraScan", o =>
    {
        o.Authority = cfg["Url"];                        // reads /.well-known/openid-configuration
        o.ClientId = cfg["ClientId"];
        o.ClientSecret = cfg["ClientSecret"];
        o.ResponseType = "code";
        o.UsePkce = true;
        o.CallbackPath = "/signin-faceid";
        o.Scope.Clear();
        foreach (var s in new[] { "openid", "profile", "email" }) o.Scope.Add(s);
        o.MapInboundClaims = false;                      // keep AuraScan claim names: sub, email, external_id, amr ...
        o.TokenValidationParameters.NameClaimType = "name";
        o.TokenValidationParameters.RoleClaimType = "role";
        o.GetClaimsFromUserInfoEndpoint = true;
        foreach (var c in new[] { "external_id", "person_code", "role", "group", "preferred_username" }) o.ClaimActions.MapUniqueJsonKey(c, c);
        o.RequireHttpsMetadata = !dev;                   // always HTTPS in production
        if (dev)
        {
            o.CorrelationCookie.SecurePolicy = CookieSecurePolicy.SameAsRequest; o.CorrelationCookie.SameSite = SameSiteMode.Lax;
            o.NonceCookie.SecurePolicy = CookieSecurePolicy.SameAsRequest; o.NonceCookie.SameSite = SameSiteMode.Lax;
        }
        o.Events.OnRedirectToIdentityProvider = ctx =>
        {
            if (ctx.Properties.Items.ContainsKey("face_step_up")) ctx.ProtocolMessage.AcrValues = "face";   // force a live face scan
            return Task.CompletedTask;
        };
        o.Events.OnRemoteFailure = ctx =>
        {
            // cancelled, expired or forged sign-in → back to your login page with a message instead of an error page
            var cancelled = ctx.Failure?.Message.Contains("access_denied") == true;
            var msg = cancelled ? "Sign-in was cancelled." : "Your sign-in session expired. Please try again.";
            ctx.Response.Redirect("/?faceid_error=" + Uri.EscapeDataString(msg));
            ctx.HandleResponse();
            return Task.CompletedTask;
        };
        o.Events.OnTokenValidated = ctx =>
        {
            // Map the AuraScan identity to YOUR user here, e.g. look up ctx.Principal.FindFirst("external_id") in your database
            // and reject unknown people:  ctx.Fail("No linked account");
            return Task.CompletedTask;
        };
    });

// Pages that need a live face scan (not just a password)
builder.Services.AddAuthorization(o => o.AddPolicy("FaceVerified", p => p.RequireAuthenticatedUser().RequireClaim("amr", "face")));
builder.Services.AddHttpClient();

var app = builder.Build();
app.UseAuthentication();
app.UseAuthorization();

app.MapGet("/", (string? faceid_error) => Results.Content(
    (faceid_error is null ? "" : $"<p style='color:#b91c1c'>{System.Net.WebUtility.HtmlEncode(faceid_error)}</p>") +
    "<a href='/login'>Sign in with AuraScan</a>", "text/html"));
app.MapGet("/login", () => Results.Challenge(new AuthenticationProperties { RedirectUri = "/me" }, new[] { "AuraScan" }));
app.MapGet("/me", (ClaimsPrincipal u) =>
    $"dotnet user: {u.Identity?.Name} | email={u.FindFirst("email")?.Value} | external_id={u.FindFirst("external_id")?.Value} | amr={string.Join(",", u.FindAll("amr").Select(c => c.Value))}")
   .RequireAuthorization();
app.MapGet("/verify-face", (string? ReturnUrl) => Results.Challenge(
    new AuthenticationProperties(new Dictionary<string, string?> { ["face_step_up"] = "1" })
    { RedirectUri = ReturnUrl is { } r && r.StartsWith('/') && !r.StartsWith("//") ? r : "/" }, new[] { "AuraScan" }));
app.MapGet("/payroll", () => "DOTNET PAYROLL OK").RequireAuthorization("FaceVerified");
app.MapGet("/logout", async (HttpContext ctx) => { await ctx.SignOutAsync(CookieAuthenticationDefaults.AuthenticationScheme); return Results.Redirect("/"); });

// Server-side API calls with the secret key (e.g. member lookup for staff)
app.MapGet("/lookup/{id}", async (string id, IHttpClientFactory f) =>
{
    var faceid = new FaceId.FaceIdClient(f.CreateClient(), cfg["Url"]!, cfg["SecretKey"]!);
    return Results.Json(await faceid.LookupAsync(id));
}).RequireAuthorization();

app.Run();
