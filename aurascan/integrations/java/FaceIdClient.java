import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;

/**
 * AuraScan client for Java 11+ (Spring, Jakarta EE, Android backends, school/HR systems). No dependencies.
 *
 *   FaceIdClient faceid = new FaceIdClient("https://faceid.myorg.ac.ke", System.getenv("FACEID_SECRET_KEY"));
 *   Map<String, Object> r = faceid.verifyToken(tokenFromBrowser);
 *   if (Boolean.TRUE.equals(r.get("valid"))) {
 *       Map<String, Object> p = (Map<String, Object>) r.get("payload");   // sub, name, email, external_id, method
 *   }
 *
 * For single sign-on in Spring Boot, use spring-boot-starter-oauth2-client (see spring-boot/application.yml).
 */
public class FaceIdClient {
    private final String url;
    private final String secretKey;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();

    public FaceIdClient(String url, String secretKey) {
        this.url = url.replaceAll("/+$", "");
        this.secretKey = secretKey;
    }

    public static class FaceIdException extends RuntimeException {
        public final int status;
        public FaceIdException(String msg, int status) { super(msg); this.status = status; }
    }

    /* ----------------------------- API ----------------------------- */
    public Map<String, Object> verifyToken(String token) {
        return api("POST", "/token/verify", Map.of("token", token, "consume", true));
    }

    /** Link a passed LIVE face scan (challenge_id from the browser's fa.scan()) to one of your users. */
    public Map<String, Object> linkFace(String challengeId, Map<String, Object> person) {
        Map<String, Object> body = new LinkedHashMap<>(person);
        body.put("challenge_id", challengeId);
        return api("POST", "/signup", body);
    }

    @SuppressWarnings("unchecked")
    public Map<String, Object> lookup(String identifier) {
        try {
            return (Map<String, Object>) api("GET", "/persons/lookup?identifier=" + URLEncoder.encode(identifier, StandardCharsets.UTF_8), null).get("person");
        } catch (FaceIdException e) {
            if (e.status == 404) return null;
            throw e;
        }
    }

    /** Identify people in a picture (data URL "data:image/jpeg;base64,..."). The reason is logged in AuraScan. */
    public Map<String, Object> searchImage(String imageDataUrl, String reason) {
        return api("POST", "/search", Map.of("image", imageDataUrl, "reason", reason, "top_k", 5));
    }

    public Map<String, Object> deletePerson(Object personId) { return api("DELETE", "/persons/" + personId, null); }

    public Map<String, Object> setPassword(Object personId, String password) {
        return api("PUT", "/persons/" + personId + "/password", Map.of("password", password));
    }

    public Map<String, Object> health() { return request("GET", url + "/api/v1/health", null, false); }

    /* --------------------------- internals --------------------------- */
    private Map<String, Object> api(String method, String path, Map<String, Object> body) {
        return request(method, url + "/api/v1" + path, body == null ? null : Json.write(body), true);
    }

    @SuppressWarnings("unchecked")
    private Map<String, Object> request(String method, String target, String body, boolean auth) {
        HttpRequest.Builder b = HttpRequest.newBuilder(URI.create(target)).timeout(Duration.ofSeconds(15))
                .header("Accept", "application/json")
                .method(method, body == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofString(body));
        if (body != null) b.header("Content-Type", "application/json");
        if (auth) b.header("X-API-Key", secretKey);
        try {
            HttpResponse<String> r = http.send(b.build(), HttpResponse.BodyHandlers.ofString());
            Object parsed = r.body().isEmpty() ? new LinkedHashMap<>() : Json.parse(r.body());
            Map<String, Object> data = parsed instanceof Map ? (Map<String, Object>) parsed : Map.of("data", parsed);
            if (r.statusCode() >= 400) {
                Object d = data.getOrDefault("detail", r.body());
                if (d instanceof Map) d = ((Map<String, Object>) d).getOrDefault("message", d);
                throw new FaceIdException(String.valueOf(d), r.statusCode());
            }
            return data;
        } catch (java.io.IOException | InterruptedException e) {
            throw new FaceIdException("Cannot reach AuraScan server: " + e.getMessage(), 0);
        }
    }

    /** Tiny JSON reader/writer so the client has no dependencies. Use Jackson/Gson in real apps if you prefer. */
    static final class Json {
        private final String s; private int i;
        private Json(String s) { this.s = s; }
        static Object parse(String s) { Json j = new Json(s); j.ws(); Object v = j.val(); return v; }
        private void ws() { while (i < s.length() && Character.isWhitespace(s.charAt(i))) i++; }
        private Object val() {
            ws(); char c = s.charAt(i);
            if (c == '{') { i++; Map<String, Object> m = new LinkedHashMap<>(); ws();
                if (s.charAt(i) == '}') { i++; return m; }
                while (true) { ws(); String k = str(); ws(); i++; m.put(k, val()); ws(); if (s.charAt(i++) == '}') return m; } }
            if (c == '[') { i++; List<Object> l = new ArrayList<>(); ws();
                if (s.charAt(i) == ']') { i++; return l; }
                while (true) { l.add(val()); ws(); if (s.charAt(i++) == ']') return l; } }
            if (c == '"') return str();
            if (s.startsWith("true", i)) { i += 4; return Boolean.TRUE; }
            if (s.startsWith("false", i)) { i += 5; return Boolean.FALSE; }
            if (s.startsWith("null", i)) { i += 4; return null; }
            int st = i; while (i < s.length() && "+-0123456789.eE".indexOf(s.charAt(i)) >= 0) i++;
            String n = s.substring(st, i);
            return n.contains(".") || n.contains("e") || n.contains("E") ? (Object) Double.parseDouble(n) : (Object) Long.parseLong(n);
        }
        private String str() {
            StringBuilder b = new StringBuilder(); i++;
            while (true) { char c = s.charAt(i++);
                if (c == '"') return b.toString();
                if (c == '\\') { char e = s.charAt(i++);
                    switch (e) { case 'n': b.append('\n'); break; case 't': b.append('\t'); break; case 'r': b.append('\r'); break;
                        case 'b': b.append('\b'); break; case 'f': b.append('\f'); break;
                        case 'u': b.append((char) Integer.parseInt(s.substring(i, i + 4), 16)); i += 4; break; default: b.append(e); }
                } else b.append(c); }
        }
        static String write(Object o) {
            if (o == null) return "null";
            if (o instanceof String) { StringBuilder b = new StringBuilder("\"");
                for (char c : ((String) o).toCharArray()) { if (c == '"' || c == '\\') b.append('\\').append(c);
                    else if (c < 0x20) b.append(String.format("\\u%04x", (int) c)); else b.append(c); }
                return b.append('"').toString(); }
            if (o instanceof Map) { StringJoiner j = new StringJoiner(",", "{", "}");
                for (Map.Entry<?, ?> e : ((Map<?, ?>) o).entrySet()) j.add(write(String.valueOf(e.getKey())) + ":" + write(e.getValue()));
                return j.toString(); }
            if (o instanceof Collection) { StringJoiner j = new StringJoiner(",", "[", "]");
                for (Object x : (Collection<?>) o) j.add(write(x)); return j.toString(); }
            return String.valueOf(o);
        }
    }
}
