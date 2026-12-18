# AuraScan for Java

## Spring Boot 3 (Spring Security 6): Sign in with AuraScan
1. Add `spring-boot-starter-oauth2-client`.
2. Copy `spring-boot/application.yml` (fill in issuer, client ID and secret) and `spring-boot/SecurityConfig.java`.
3. Register `https://YOUR-APP/login/oauth2/code/faceid` in AuraScan → Developers / API → Single sign-on.

- Login link: `/oauth2/authorization/faceid`.
- Face-only pages: `.hasAuthority("FACE_VERIFIED")`. People signed in with a password are sent back for a live face scan (`acr_values=face`).
- In controllers: `@AuthenticationPrincipal OidcUser user` → `user.getClaim("external_id")`, `user.getEmail()`.

Jakarta EE, Quarkus and Micronaut all have built-in OIDC clients. Point them at `https://faceid.your-org` (discovery) with the same client ID and secret.

## Any Java 11+ app: `FaceIdClient.java` (no dependencies)
```java
FaceIdClient faceid = new FaceIdClient("https://faceid.myorg.ac.ke", System.getenv("FACEID_SECRET_KEY"));
Map<String, Object> r = faceid.verifyToken(tokenFromBrowser);   // {valid, payload:{external_id, name, method...}}
Map<String, Object> p = faceid.lookup("EMP-0042");              // null when not found
faceid.searchImage(dataUrl, "Visitor check");
faceid.deletePerson(personId);                                  // off-boarding
```
