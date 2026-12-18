# AuraScan for .NET (ASP.NET Core 6 – 8)

## Sign in with AuraScan
ASP.NET Core's built-in OpenID Connect handler does the work. See **`AspNetCoreSample/Program.cs`** (tested end to end).
```bash
dotnet add package Microsoft.AspNetCore.Authentication.OpenIdConnect
```
`appsettings.json`
```json
"FaceId": { "Url": "https://faceid.myorg.ac.ke", "ClientId": "fid_...", "ClientSecret": "fsec_...", "SecretKey": "sk_..." }
```
Register **`https://YOUR-APP/signin-faceid`** in AuraScan → Developers / API → Single sign-on.

- `/login` → AuraScan → back signed in. Claims: `name`, `email`, `external_id`, `role`, `group`, `amr`.
- `.RequireAuthorization("FaceVerified")` → page needs a live face scan. Password sessions are sent to `/verify-face` (AuraScan with `acr_values=face`).
- Cancel and expired sign-ins return to `/?faceid_error=...` instead of an error page.
- Map the person to your own user in `OnTokenValidated` (e.g. by `external_id`).

## API client: `FaceId/FaceIdClient.cs`
```csharp
var faceid = new FaceIdClient(httpClient, "https://faceid.myorg.ac.ke", config["FaceId:SecretKey"]);
var r = await faceid.VerifyTokenAsync(tokenFromBrowser);     // faceauth.js face button
var person = await faceid.LookupAsync("EMP-0042");           // null when not found
await faceid.DeletePersonAsync(personId);                    // off-boarding
```
Works the same for Blazor Server, MVC, Razor Pages and Web API. Legacy ASP.NET (Framework 4.x) can use OWIN `Microsoft.Owin.Security.OpenIdConnect` with the same settings.
